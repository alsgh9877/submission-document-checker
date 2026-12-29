"""원서 제출 전 점검 도구 (Personal Toolbox 1차).

사용: python presubmit_check.py <제출 폴더 또는 파일...> --rules rules/<규칙>.json [--date YYYY-MM-DD] [--json 결과.json]

- 입력 파일은 읽기만 한다. 어떤 파일도 수정·이동·삭제하지 않는다.
- 텍스트 추출 함수(extract_hwpx / extract_pdf)는 HWPX·PDF 문서에서 본문과 표 텍스트를 읽기 전용으로 추출한다.
- 점검 항목은 pre-submission-check 스킬의 A(요건)·B(내용)·C(형식·파일) 기준을 따른다.

종료 코드: 0 = 치명 문제 없음, 1 = 치명 문제 있음, 2 = 실행 오류
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import re
import sys
import unicodedata
import zipfile
from dataclasses import dataclass, field, asdict
from pathlib import Path
from xml.etree import ElementTree as ET

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

FATAL, WARN, INFO = "치명", "주의", "정보"
TEXT_EXTS = {".hwpx", ".pdf", ".txt", ".md"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}
OCR_SCRIPT = Path(__file__).resolve().parent / "ocr_win.ps1"
OCR_MAX_PAGES = 30


# ───────────────────────── OCR (Windows 내장, 설치 불필요) ─────────────────────────
def _ocr_image_file(img_path: Path) -> str:
    """흑백 변환·확대 후 Windows.Media.Ocr(한국어)로 읽는다."""
    import subprocess
    import tempfile
    from PIL import Image, ImageOps

    with tempfile.TemporaryDirectory() as td:
        with Image.open(img_path) as src:  # 파일 핸들을 바로 닫는다(교차검증 I-03)
            im = ImageOps.grayscale(src)
        scale = 2 if max(im.size) * 2 <= 9000 else 1  # 엔진 한계 10000px
        if scale > 1:
            im = im.resize((im.width * scale, im.height * scale), Image.LANCZOS)
        tmp = Path(td) / "page.png"
        im.save(tmp)
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-File", str(OCR_SCRIPT), str(tmp)],
                           capture_output=True, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[:200])
        return r.stdout.decode("utf-8", "replace")


def ocr_file(path: Path) -> str:
    """스캔 PDF(페이지마다 그림)나 이미지 파일을 OCR한다."""
    if path.suffix.lower() in IMAGE_EXTS:
        return _ocr_image_file(path)
    import tempfile
    from pypdf import PdfReader

    out = []
    with tempfile.TemporaryDirectory() as td:
        for i, page in enumerate(PdfReader(str(path)).pages[:OCR_MAX_PAGES]):
            for j, img in enumerate(page.images):
                p = Path(td) / f"p{i}_{j}{Path(img.name).suffix or '.png'}"
                p.write_bytes(img.data)
                out.append(_ocr_image_file(p))
    return "\n".join(out)


# ───────────────────────── 텍스트 추출 ─────────────────────────
class HwpxText(str):
    """기존 문자열 인터페이스에 (항목 시작 위치, 항목, (오른쪽 셀, 아래 셀)) 목록을 보존한다."""
    def __new__(cls, text, pairs=()):
        obj = super().__new__(cls, text)
        obj.pairs = tuple(pairs)
        return obj

    def exclude(self, pattern):
        spans = [m.span() for m in re.finditer(pattern, self, flags=re.S)]
        kept = []
        for pos, label, value in self.pairs:
            if not any(a <= pos < b for a, b in spans):
                kept.append((pos - sum(b-a for a,b in spans if b <= pos), label, value))
        return HwpxText(re.sub(pattern, "", self, flags=re.S), kept)


def field_label(value):
    return re.sub(r"[\s\u200b\ufeff]+", "", value).rstrip(":：")


def extract_hwpx(path: Path) -> str:
    """HWPX(zip+XML)의 본문 section XML에서 텍스트를 문단 단위로 뽑는다."""
    lines: list[str] = []
    pairs = []
    offset = 0
    with zipfile.ZipFile(path) as zf:
        names = sorted(n for n in zf.namelist()
                       if n.lower().endswith(".xml") and "section" in n.lower())
        for name in names:
            try:
                root = ET.fromstring(zf.read(name))
            except ET.ParseError:
                continue
            # 문단(<hp:p>) 단위로 <hp:t> 텍스트를 이어 붙여 한 줄로 만든다.
            # 표 안의 문단은 바깥 문단 안에 중첩되므로, 각 문단에는 '자기 소속' 텍스트만 넣는다.
            positions = {}
            def walk(elem):
                nonlocal offset
                if elem.tag.endswith("}p"):
                    parts: list[str] = []
                    nested: list = []

                    def collect(e):
                        for ch in e:
                            if ch.tag.endswith("}p"):
                                nested.append(ch)
                            elif ch.tag.endswith("}t"):
                                parts.append("".join(ch.itertext()))
                            else:
                                collect(ch)
                    collect(elem)
                    line = "".join(parts)
                    if line.strip():
                        positions[elem] = offset
                        offset += len(line) + 1
                        lines.append(line)
                    for n in nested:
                        walk(n)
                else:
                    for ch in elem:
                        walk(ch)
            walk(root)

            # 안쪽 표의 셀은 해당 표에서만 판정한다.
            def cell_parts(node):
                for child in node:
                    if child.tag.endswith("}tbl"):
                        continue
                    if child in positions:
                        yield positions[child]
                    if child.tag.endswith("}t"):
                        yield "".join(child.itertext())
                    else:
                        yield from cell_parts(child)

            # 병합이 없는 표에서만 행·열 순서로 이웃을 찾는다.
            for table in root.findall(".//{*}tbl") + ([root] if root.tag.endswith("}tbl") else []):
                grid = []
                for row in table.findall("./{*}tr"):
                    cells = []
                    for cell in row.findall("./{*}tc"):
                        parts = list(cell_parts(cell))
                        pos = next((x for x in parts if isinstance(x, int)), None)
                        cells.append((pos, "".join(x for x in parts if isinstance(x, str))))
                    grid.append(cells)
                # 병합이 있으면 열 번호가 어긋나므로 아래 칸은 쓰지 않는다.
                merged = any(s.get(k, "1") != "1" for s in table.findall("./{*}tr/{*}tc/{*}cellSpan")
                             for k in ("rowSpan", "colSpan"))
                for i, row in enumerate(grid):
                    below = grid[i+1] if i+1 < len(grid) else []
                    for j, (pos, label) in enumerate(row):
                        if pos is None or not field_label(label):
                            continue
                        right = row[j+1][1] if j+1 < len(row) else None
                        down = below[j][1] if j < len(below) and not merged else None
                        pairs.append((pos, field_label(label), (right, down)))
    return HwpxText("\n".join(lines), pairs)


def extract_pdf(path: Path, max_pages: int = 200) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    chunks = []
    for page in reader.pages[:max_pages]:
        try:
            chunks.append(page.extract_text() or "")
        except Exception:
            chunks.append("")
    return "\n".join(chunks)


def extract_text(path: Path) -> tuple[str, str | None]:
    ext = path.suffix.lower()
    try:
        if ext == ".hwpx":
            return extract_hwpx(path), None
        if ext == ".pdf":
            return extract_pdf(path), None
        if ext in {".txt", ".md"}:
            return path.read_text(encoding="utf-8", errors="replace"), None
        if ext == ".hwp":
            return "", "HWP(구형 바이너리)는 텍스트 추출 미지원 — HWPX 또는 PDF로 저장 후 점검하세요"
    except Exception as e:  # 손상 파일 등
        return "", f"텍스트 추출 실패: {type(e).__name__}: {e}"
    return "", None


# ───────────────────────── 결과 구조 ─────────────────────────
@dataclass
class Finding:
    level: str
    category: str
    file: str
    message: str


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)

    def add(self, level, category, file, message):
        self.findings.append(Finding(level, category, file, message))

    @property
    def fatal(self):
        return [f for f in self.findings if f.level == FATAL]


# ───────────────────────── 유틸 ─────────────────────────
DATE_RE = re.compile(
    r"((?:19|20)\d{2})\s*(?:[.\-/]|년)\s*(\d{1,2})\s*(?:[.\-/]|월)\s*(\d{1,2})\s*(?:일|\.)?")


def parse_dates(s: str) -> list[dt.date]:
    out = []
    for y, m, d in DATE_RE.findall(s):
        try:
            out.append(dt.date(int(y), int(m), int(d)))
        except ValueError:
            pass
    return out


def match_any(name: str, patterns: list[str]) -> bool:
    """name은 파일명 또는 하위 폴더 포함 상대경로(sub1/doc.txt). 패턴은 전체와 파일명 둘 다에 맞춰 본다."""
    # macOS가 만든 자모 분리(NFD) 이름도 규칙의 완성형(NFC) 패턴과 맞도록 양쪽을 같은 형태로 바꾼다.
    name = unicodedata.normalize("NFC", name)
    patterns = [unicodedata.normalize("NFC", p) for p in patterns]
    base = name.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(base, p) for p in patterns)


# 날짜가 맞지 않는 번호나 일부만 가린 번호까지 넓게 잡는다(표시용 가림이라 넓은 쪽이 안전하다).
RRN_ANY = re.compile(r"(?<![\d*])\d{6}(?:\s*[-‐-―−~]\s*\d[\d*]{0,6}|\s*\d[\d*]{6})(?![\d*])")


def redact_rrn(text: str) -> str:
    """주민번호 모양의 숫자를 모두 *로 바꾼다. 길이와 줄바꿈은 그대로라 원문 위치를 그대로 쓸 수 있다."""
    return RRN_ANY.sub(lambda m: re.sub(r"\d", "*", m.group(0)), text)


def mask_hit(s: str) -> str:
    """보고서에 민감값이 그대로 찍히지 않도록 가운데를 가린다. 주민번호 뒷자리는 한 자리도 남기지 않는다."""
    s = RRN_ANY.sub(lambda m: m.group(0)[:3] + "*" * (len(m.group(0)) - 3), s.strip())
    if len(s) <= 4:
        return "*" * len(s)
    keep = max(2, len(s) // 4)
    return s[:keep] + "*" * (len(s) - keep * 2) + s[-keep:]


def snippet(text: str, start: int, end: int, width: int = 12) -> str:
    """가린 뒤에 자른다. 먼저 자르면 잘린 번호 조각이 주민번호로 보이지 않아 그대로 남는다."""
    a, b = max(0, start - width), min(len(text), end + width)
    return redact_rrn(text)[a:b].replace("\n", " ")


# ───────────────────────── 개별 점검 ─────────────────────────
def check_files(files: list[Path], rules: dict, rep: Report):
    fr = rules.get("files", {})
    allowed = [e.lower() for e in fr.get("allowed_ext", [])]
    max_mb = fr.get("max_file_mb")
    max_total = fr.get("max_total_mb")
    name_re = re.compile(fr["name_regex"]) if fr.get("name_regex") else None
    bad_chars = fr.get("forbidden_chars", '\\/:*?"<>|')
    total = 0
    for f in files:
        size_mb = f.stat().st_size / 1024 / 1024
        total += size_mb
        if allowed and f.suffix.lower() not in allowed:
            rep.add(FATAL, "파일 형식", f.name, f"허용되지 않은 확장자 {f.suffix} (허용: {', '.join(allowed)})")
        if max_mb and size_mb > max_mb:
            rep.add(FATAL, "용량", f.name, f"{size_mb:.2f}MB > 파일당 한도 {max_mb}MB")
        if f.stat().st_size == 0:
            rep.add(FATAL, "용량", f.name, "빈 파일(0바이트)")
        if name_re and not name_re.search(f.stem):
            rep.add(WARN, "파일명", f.name, f"파일명 규칙 불일치: /{fr['name_regex']}/")
        if any(c in f.name for c in bad_chars) or "  " in f.name:
            rep.add(WARN, "파일명", f.name, "특수문자 또는 연속 공백 포함")
        if len(f.name) > fr.get("max_name_len", 100):
            rep.add(WARN, "파일명", f.name, "파일명이 너무 김")
    if max_total and total > max_total:
        rep.add(FATAL, "용량", "(전체)", f"합계 {total:.2f}MB > 전체 한도 {max_total}MB")
    rep.add(INFO, "용량", "(전체)", f"파일 {len(files)}개, 합계 {total:.2f}MB")


def check_attachments(files: list[Path], rules: dict, rep: Report):
    for att in rules.get("attachments", []):
        hits = [f for f in files if match_any(f.name, att["patterns"])]
        if not hits:
            lvl = FATAL if att.get("required", True) else WARN
            rep.add(lvl, "증빙 첨부", "(제출 폴더)", f"'{att['name']}' 파일 없음 (찾은 패턴: {', '.join(att['patterns'])})")


FORM_LABELS = set("""
성명 이름 한글 한자 영문 생년월일 생일 주소 현주소 거주지 연락처 전화 전화번호 휴대폰 휴대전화
휴대전화번호 핸드폰 이메일 전자우편 E-mail 성별 나이 연령 학력 경력 소속 직위 직급 직책
응시분야 응시직급 응시번호 지원분야 지원직무 지원직급 지원자 신청인 작성자 서명 날짜 비고
접수번호 주민등록번호 우편번호 자격증 학교명 전공 근무처 근무기간 사진
""".split())


def input_status(neighbors, labels):
    blank = False
    right = neighbors[0]
    blank_right = right is not None and not re.sub(r"[\s\u200b\ufeff_]+", "", right)
    for cell in neighbors:
        if cell is None:
            continue
        text = re.sub(r"[\s\u200b\ufeff_]+", "", cell)
        if not text or re.fullmatch(r"(?:\((?:인|서명|서명또는날인|날인)\))+", text):
            blank = True
        elif field_label(text).casefold() not in labels:
            # 오른쪽이 비었는데 아래에 글자가 있으면 값인지 다른 항목명인지 알 수 없다.
            return "unknown" if blank_right else "filled"
    return "blank" if blank else "unknown"


PHONE = re.compile(r"(?<!\d)(?:\+?82[-.\s]?|0)\d{1,2}[-.)\s]{0,2}\d{3,4}[-.\s]?\d{4}(?!\d)")
CONTACT_VALUE = re.compile(PHONE.pattern + r"|[\w.+-]+@[\w-]+\.\w+")
CONTACT_LABELS = {"연락처", "전화", "전화번호", "휴대폰", "휴대전화", "휴대전화번호", "핸드폰"}
# 줄 첫머리의 '항목명 :' 또는 항목명만 있는 줄. 번호·글머리표(1. ㅇ -)는 건너뛴다.
LABEL_LINE = re.compile(r"^[\s\d.)(ㅇ○●□■▪·*\-]*(?P<label>[가-힣A-Za-z][가-힣A-Za-z \t\-]{0,14}?)[ \t]*(?P<colon>[:：]|$)")


def starts_with_label(line, labels):
    """다음 내용이 값이 아니라 또 다른 항목명으로 시작하는지 본다."""
    m = LABEL_LINE.match(line)
    return bool(m and (field_label(m.group("label")).casefold() in labels))


def inline_status(text, keyword, labels):
    """표가 아닌 '연락처:' 줄마다 값이 있는지 본다. filled / blank / unknown 목록을 돌려준다."""
    contact = field_label(keyword) in CONTACT_LABELS
    cell_starts = {pos for pos, _, _ in getattr(text, "pairs", ())}  # 표의 항목 칸은 input_status가 판정한다
    states = []
    for m in re.finditer(r"(?<![가-힣A-Za-z])" + re.escape(keyword) + r"[ \t]*[:：](?P<rest>[^\n]*)", text):
        if text.rfind("\n", 0, m.start()) + 1 in cell_starts:
            continue
        rest = m.group("rest")
        if contact and CONTACT_VALUE.search(rest):
            states.append("filled")
            continue
        value = re.sub(r"[\s\u200b\ufeff_()\[\].\-–—·…]+", "", rest)
        if value and not starts_with_label(rest, labels):
            # '010-    -    '처럼 국번만 인쇄된 칸은 채웠는지 알 수 없다.
            states.append("unknown" if contact and value.isdigit() and len(value) < 7 else "filled")
            continue
        following = next((ln for ln in text[m.end():].splitlines() if ln.strip()), "") if not value else ""
        next_label = LABEL_LINE.match(following)
        next_is_contact = bool(next_label and field_label(next_label.group("label")) in CONTACT_LABELS)
        if contact and (CONTACT_VALUE.match(following.strip())
                        or next_is_contact and CONTACT_VALUE.search(following)):
            states.append("filled")
        elif following and not starts_with_label(following, labels) and not (
                SIGN_MARK.search(following) or BLANK_DATE.search(following) or parse_dates(following)):
            states.append("unknown")  # 다음 줄 글이 값인지 안내문인지 알 수 없다
        elif contact and CONTACT_VALUE.search(text):
            states.append("unknown")  # PDF 추출 순서가 바뀌어 값이 다른 줄에 있을 수 있다
        else:
            states.append("blank")
    return states


def check_required(texts: dict[str, str], rules: dict, rep: Report):
    items = rules.get("required_items", [])
    labels = {k.casefold() for k in FORM_LABELS}
    for rule in items:
        labels.update(field_label(k).casefold() for k in [rule["name"], *rule["keywords"]])
    for item in items:
        scope = item.get("files", ["*"])
        targets = {n: t for n, t in texts.items() if match_any(n, scope)}
        if not targets:
            continue
        for name, t in targets.items():
            keys = {field_label(k) for k in item["keywords"]}
            values = [v for _, label, v in getattr(t, "pairs", ()) if label in keys]
            states = [input_status(v, labels) for v in values]
            for k in item["keywords"]:
                if field_label(k) in FORM_LABELS:  # 자소서 문항 제목 등은 빈값 판정 대상이 아니다
                    states += inline_status(t, k, labels)
            if states:
                empty = states.count("blank")
                if "unknown" in states:
                    rep.add(WARN, "필수 항목", name, f"'{item['name']}' 입력 칸 위치 불명 — 직접 확인")
                if empty:
                    rep.add(item.get("level", FATAL), "필수 항목", name,
                            f"'{item['name']}' 입력 칸 공란 ({empty}곳)")
            elif not any(k in t for k in item["keywords"]):
                lvl = item.get("level", FATAL)
                rep.add(lvl, "필수 항목", name, f"'{item['name']}' 항목 누락 (키워드: {', '.join(item['keywords'])})")


def check_leftovers(texts: dict[str, str], rules: dict, rep: Report):
    """빈 동의란·체크란처럼 '남아 있으면 안 되는' 서식 흔적을 찾는다."""
    for lp in rules.get("leftover_patterns", []):
        rx = re.compile(lp["regex"])
        for name, t in texts.items():
            if not match_any(name, lp.get("files", ["*"])):
                continue
            n = len(rx.findall(t))
            if n:
                rep.add(lp.get("level", WARN), "미기재", name, f"{lp['message']} ({n}곳)")


def apply_ignore_regions(texts: dict[str, str], rules: dict) -> dict[str, str]:
    """접수증처럼 기관이 채우는 영역은 점검 전에 잘라낸다."""
    regions = rules.get("ignore_regions", [])
    if not regions:
        return texts
    out = {}
    for name, t in texts.items():
        for r in regions:
            pattern = r["start"] + r".*?(?=" + r["end"] + r")"
            t = t.exclude(pattern) if isinstance(t, HwpxText) else re.sub(pattern, "", t, flags=re.S)
        out[name] = t
    return out


SIGN_MARK = re.compile(r"\((?:서명|인)\)|\(서명\s*또는\s*(?:날인|인)\)|\[(?:서명|인)\]|서명\s*:|날인")
BLANK_DATE = re.compile(r"(?:20\s*\d{0,2}|\s)\s*년\s+월\s+일|20\d{2}\s*\.\s+\.\s+\.")


def check_signatures(texts: dict[str, str], rules: dict, rep: Report):
    sr = rules.get("signature", {})
    scope = sr.get("files", ["*"])
    name_hint = sr.get("name_label", r"(성\s*명|지\s*원\s*자|신\s*청\s*인|작\s*성\s*자)")
    for name, t in texts.items():
        if not match_any(name, scope):
            continue
        found = False
        for line in t.splitlines():
            if not SIGN_MARK.search(line):
                continue
            found = True
            # "지원자 : ______ (서명)" 처럼 이름 자리가 비어 있는지 확인
            m = re.search(name_hint + r"\s*[:：]?\s*(?P<val>.*?)\s*(?:" + SIGN_MARK.pattern + ")", line)
            if m and not re.search(r"[가-힣A-Za-z]{2,}", re.sub(r"[_\s]", "", m.group("val") or "")):
                rep.add(FATAL, "서명란", name, f"서명란 성명 미기재: “{redact_rrn(line).strip()[:40]}”")
        for m in BLANK_DATE.finditer(t):
            rep.add(FATAL, "서명란", name, f"작성일 미기재: “{snippet(t, m.start(), m.end()).strip()}”")
        if sr.get("required") and not found:
            rep.add(WARN, "서명란", name, "서명·날인 표시를 찾지 못함 — 서명 필요 서식인지 확인")


RRN = re.compile(r"(?<!\d)(\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\s*-?\s*([1-8])(\d{6})(?!\d)")
RRN_PARTIAL = re.compile(r"(?<!\d)\d{6}\s*-\s*[1-8]\d{0,5}\*{1,6}")
# 성별 자리 뒤 숫자까지 보이는 '덜 가린' 주민번호 (900101-1****** 은 정상, 950101-123**** 은 노출)
RRN_PARTIAL_LEAK = re.compile(r"(?<!\d)\d{6}\s*-\s*[1-8]\d{1,5}\*{1,5}(?![\d*])")


def check_masking(texts: dict[str, str], rules: dict, rep: Report):
    mr = rules.get("masking", {})
    exempt = mr.get("exempt_files", [])
    birth_labels = mr.get("birth_labels", ["생년월일", "생년", "출생"])
    for name, t in texts.items():
        if match_any(name, exempt):
            continue
        safe = redact_rrn(t)
        for m in RRN.finditer(t):
            rep.add(FATAL, "마스킹", name, f"주민등록번호 뒷자리 노출: {mask_hit(m.group(0))}")
        for m in RRN_PARTIAL_LEAK.finditer(t):
            rep.add(FATAL, "마스킹", name, f"주민등록번호 일부 노출(뒷자리 덜 가림): {mask_hit(m.group(0))}")
        if mr.get("birthdate", True):
            # 긴 라벨부터 한 번에 매칭해 '생년월일'과 '생년'이 같은 자리에서 중복 보고되지 않게 한다.
            lbl_re = "|".join(map(re.escape, sorted(birth_labels, key=len, reverse=True)))
            for m in re.finditer(r"(" + lbl_re + r")\s*[:：]?\s*", t):
                tail = (t[m.end(): m.end() + 20].splitlines() or [""])[0]  # 같은 줄만 본다
                if parse_dates(tail) or re.match(r"\d{6}(?!\d)", tail):
                    rep.add(FATAL if mr.get("birthdate_fatal", True) else WARN, "마스킹", name,
                            f"생년월일 노출: {m.group(1)} {mask_hit(safe[m.end(): m.end() + len(tail)])}")
        for word in mr.get("extra_patterns", []):
            for m in re.finditer(word, t):
                rep.add(WARN, "마스킹", name, f"민감 패턴 /{word}/: {mask_hit(safe[m.start(): m.end()])}")


SCHOOL_RE = re.compile(r"[가-힣A-Za-z]{2,}(?:대학교|대학원|대학|고등학교|여자고등학교|중학교|초등학교|고교|여고|여중)")


# 대학 약칭 검사용 이름. '고대·연대·중대'처럼 일반 낱말과 같은 한 글자 약칭은 넣지 않는다.
UNIV_STEMS = """
서울 서울시립 고려 연세 성균관 한양 중앙 경희 한국외 서울과기 서울과학기술 이화여 숙명여 성신여 동덕여 덕성여 서울여
광운 국민 단국 동국 명지 상명 서강 세종 숭실 홍익 건국 삼육 성공회 한성 서경 총신 추계예 한국체 한국항공 한국방송통신
가천 가톨릭 강남 경기 대진 루터 수원 신한 아주 안양 용인 을지 인천 인하 차의과학 평택 한경 한국공학 한국산업기술 한세 한신 협성
강릉원주 강원 가톨릭관동 경동 상지 한라 한림
건양 공주 극동 나사렛 남서울 대전 목원 배재 백석 서원 선문 세명 순천향 우송 유원 중부 중원 청운 청주 충남 충북
침례신학 한국교원 한국교통 한국기술교육 한국전통문화 한남 한밭 한서 호서
광주 광주여 군산 남부 동신 목포 목포해양 세한 송원 순천 예수 예원예술 우석 원광 전남 전북 전주 조선 초당 호남 호원
경남 경북 경상 경상국립 경성 경운 경일 경주 계명 고신 금오공과 금오공 김천 대구 대구가톨릭 대구한의 대신 동명 동서 동아 동양 동의
부경 부산 부산외국어 부산외 부산가톨릭 신경 안동 영남 영산 울산 인제 창원 창신 포항공과 포항공 한국해양 위덕 제주 제주국제
서울교 경인교 공주교 광주교 대구교 부산교 전주교 진주교 청주교 춘천교
""".split()
# 조사 뒤가 다시 한글이면 '서울대공원'처럼 다른 낱말이므로 제외한다. '세종대로' 같은 길 이름 때문에 조사 '로'는 뺀다.
_AFTER_ABBR = (r"(?=\s*(?:에서|에게|에|의|를|은|는|이|가|와|과|도|만|부터|까지|라는|이라는|및)(?:는|도|의|만)?(?![가-힣])"
               r"|\s*(?:학생|졸업|재학|입학|중퇴|출신|병원|박물관|캠퍼스|석사|박사|학사|사학과|고고학과)|(?![가-힣]))")
UNIV_ABBR = re.compile(r"(?<![가-힣])(?:국립|시립|도립|사립)?(?:"
                       + "|".join(sorted(UNIV_STEMS, key=len, reverse=True)) + r")대" + _AFTER_ABBR)
# 목록에 없는 이름은 바로 뒤에 학과·학적 표현이 있을 때만 의심한다.
SCHOOL_CONTEXT = re.compile(r"(?<![가-힣])[가-힣]{2,}대(?=\s*(?:[가-힣]{1,8}(?:학과|학부)|졸업|재학|입학|중퇴|석사|박사|학사))")
COMMON_DAE = re.compile(r"(?:시|세|현|근|고|확|연|지|무|토|증|군|부|병|유|감|일|전|학|환|봉수|첨성|전망)대$")


def school_abbreviations(text):
    """'서울시립대'처럼 '대'로 끝나는 학교 약칭을 (위치, 목록에 있는 이름인지)로 돌려준다."""
    hits = {m.start(): (m, True) for m in UNIV_ABBR.finditer(text)}
    for m in SCHOOL_CONTEXT.finditer(text):
        if m.start() not in hits and not COMMON_DAE.search(m.group(0)):
            hits[m.start()] = (m, False)
    return [hits[k] for k in sorted(hits)]


def is_non_school(word, names):
    """규칙 파일의 비학교 명칭(시민대학 등)으로 끝나고, 앞부분에 다른 학교명이 없는지 본다."""
    for n in names:
        if n and word.endswith(n):
            head = word[:-len(n)]
            return not (SCHOOL_RE.search(head) or UNIV_ABBR.search(head))
    return False


def check_blind(texts: dict[str, str], rules: dict, rep: Report):
    br = rules.get("blind", {})
    if not br.get("enabled", True):
        return
    scope = br.get("files", ["*"])
    allow = set(br.get("allow_words", []))
    words = br.get("words", [])
    non_school = br.get("non_school_names", [])
    region = br.get("region")  # 여러 서식이 한 파일에 있을 때 자소서 구간만 본다
    for name, t in texts.items():
        if region and re.search(region["start"], t):
            m = re.search(region["start"] + r"(.*?)(?:" + region["end"] + r"|\Z)", t, re.S)
            t = m.group(1) if m else t
        elif not match_any(name, scope):
            continue
        if br.get("detect_school_names", True):
            for m in SCHOOL_RE.finditer(t):
                if m.group(0) in allow:
                    continue
                context = f"문맥: …{snippet(t, m.start(), m.end())}…"
                if is_non_school(m.group(0), non_school):
                    rep.add(WARN, "블라인드", name, f"학교가 아닌 명칭일 수 있음 “{m.group(0)}” — 확인 필요 · {context}")
                else:
                    rep.add(FATAL, "블라인드", name, f"학교명 의심어 “{m.group(0)}” · {context}")
            for m, known in school_abbreviations(t):
                if m.group(0) in allow:
                    continue
                context = f"문맥: …{snippet(t, m.start(), m.end())}…"
                if known:
                    rep.add(FATAL, "블라인드", name, f"학교 약칭 의심어 “{m.group(0)}” · {context}")
                else:
                    rep.add(WARN, "블라인드", name, f"학교 약칭일 수 있음 “{m.group(0)}” — 확인 필요 · {context}")
        for w in words:
            for m in re.finditer(re.escape(w), t):
                rep.add(FATAL, "블라인드", name, f"위반어 “{w}” · 문맥: …{snippet(t, m.start(), m.end())}…")


def check_cert_dates(texts: dict[str, str], rules: dict, ref: dt.date, rep: Report):
    cr = rules.get("certificates", {})
    scope = cr.get("files", [])
    labels = cr.get("issue_labels", ["발급일", "발급일자", "발행일", "증명일", "교부일"])
    valid_days = cr.get("valid_days")
    for name, t in texts.items():
        if not match_any(name, scope):
            continue
        issued = None
        for lbl in labels:
            m = re.search(lbl + r"\s*[:：]?\s*(.{0,20})", t)
            if m and parse_dates(m.group(1)):
                issued = parse_dates(m.group(1))[0]
                break
        if issued is None:
            ds = parse_dates(t)
            if ds:
                issued = max(ds)
                rep.add(WARN, "발급일", name, f"발급일 표시를 못 찾아 문서 내 가장 최근 날짜 {issued} 로 추정")
        if issued is None:
            rep.add(WARN, "발급일", name, "발급일을 찾지 못함 — 직접 확인 필요")
            continue
        age = (ref - issued).days
        if age < 0:
            rep.add(WARN, "발급일", name, f"발급일 {issued} 이 기준일 {ref} 보다 뒤 — 날짜 확인")
        elif valid_days is not None and age > valid_days:
            rep.add(FATAL, "발급일", name, f"발급일 {issued}: 기준일 {ref} 기준 {age}일 경과 > 유효 {valid_days}일")
        else:
            limit = f"유효 {valid_days}일 이내" if valid_days is not None else "유효기간 규칙 미설정"
            rep.add(INFO, "발급일", name, f"발급일 {issued} ({age}일 경과, {limit})")


# ───────────────────────── 실행 ─────────────────────────
def display_names(files: list[Path], paths: list[str]) -> dict[Path, str]:
    """파일명이 겹치지 않으면 파일명, 겹치면 입력 폴더 기준 상대경로를 키로 쓴다(교차검증 I-03:
    하위 폴더의 동명 파일이 서로 덮어써져 점검에서 빠지던 문제)."""
    roots = [Path(p) for p in paths if Path(p).is_dir()]
    counts: dict[str, int] = {}
    for f in files:
        counts[f.name] = counts.get(f.name, 0) + 1
    out: dict[Path, str] = {}
    used: set[str] = set()
    for f in files:
        key = f.name
        if counts[f.name] > 1:
            rel = next((f.relative_to(r).as_posix() for r in roots if r in f.parents), f.as_posix())
            key = rel
        n = 2
        base = key
        while key in used:  # 서로 다른 입력 폴더의 같은 상대경로까지 구분
            key = f"{base} ({n})"
            n += 1
        used.add(key)
        out[f] = key
    return out


def collect(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            out += sorted(x for x in p.rglob("*") if x.is_file() and not x.name.startswith(("~$", ".")))
        elif p.is_file():
            out.append(p)
        else:
            raise FileNotFoundError(p)
    return out


def run(paths: list[str], rules: dict, ref: dt.date, use_ocr: bool = True) -> Report:
    rep = Report()
    files = collect(paths)
    names = display_names(files, paths)
    texts: dict[str, str] = {}
    ocr_files: set[str] = set()
    use_ocr = use_ocr and rules.get("ocr", True) and OCR_SCRIPT.exists()
    for f in files:
        txt, err = extract_text(f)
        if err:
            rep.add(WARN, "텍스트 추출", names[f], err)
        ext = f.suffix.lower()
        needs_ocr = not err and not txt.strip() and (ext == ".pdf" or ext in IMAGE_EXTS)
        if needs_ocr and use_ocr:
            try:
                txt = ocr_file(f)
                ocr_files.add(names[f])
                rep.add(INFO, "OCR", names[f], "스캔본이라 OCR로 읽음 — 인식 오류가 있을 수 있어 결과는 참고용")
                if not txt.strip():
                    rep.add(WARN, "OCR", names[f], "OCR 결과 글자 없음 — 육안 확인 필요")
            except Exception as e:
                rep.add(WARN, "OCR", names[f], f"OCR 실패: {e} — 육안 확인 필요")
        elif needs_ocr and ext == ".pdf":
            rep.add(WARN, "텍스트 추출", names[f], "텍스트 없음 — 스캔 이미지 PDF일 수 있어 내용 점검 불가(육안 확인 필요)")
        if txt.strip():
            texts[names[f]] = txt
    texts = apply_ignore_regions(texts, rules)
    check_files(files, rules, rep)
    check_attachments(files, rules, rep)
    check_required(texts, rules, rep)
    check_leftovers(texts, rules, rep)
    check_signatures(texts, rules, rep)
    check_masking(texts, rules, rep)
    check_blind(texts, rules, rep)
    check_cert_dates(texts, rules, ref, rep)
    for f in rep.findings:  # OCR로 읽은 파일의 결과는 표시해 둔다
        if f.file in ocr_files and f.category not in {"OCR", "파일명", "파일 형식", "용량"}:
            f.file += " (OCR)"
    for f in rep.findings:  # 파일 이름에 든 주민번호도 화면과 JSON에 남기지 않는다
        f.file, f.message = (RRN.sub(lambda m: mask_hit(m.group(0)), s) for s in (f.file, f.message))
    return rep


def print_report(rep: Report, rules: dict, ref: dt.date):
    print(f"■ 원서 제출 전 점검 — {rules.get('title', '(규칙 제목 없음)')} / 기준일 {ref}")
    verdict = "수정 후 제출" if rep.fatal else "치명 문제 없음 (육안 확인 항목은 별도)"
    order = {FATAL: 0, WARN: 1, INFO: 2}
    for f in sorted(rep.findings, key=lambda x: (order[x.level], x.category, x.file)):
        print(f"  [{f.level}] {f.category:<6} | {f.file} | {f.message}")
    print(f"■ 판정: {verdict}  (치명 {len(rep.fatal)} · 주의 {sum(f.level == WARN for f in rep.findings)})")
    if rules.get("manual_checks"):
        print("■ 사람이 직접 확인할 항목:")
        for m in rules["manual_checks"]:
            print(f"  - {m}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="원서 제출 전 점검 (읽기 전용)")
    ap.add_argument("paths", nargs="+", help="제출 폴더 또는 파일")
    ap.add_argument("--rules", required=True, help="규칙 JSON 경로")
    ap.add_argument("--date", help="기준일 YYYY-MM-DD (기본: 규칙의 reference_date 또는 오늘)")
    ap.add_argument("--json", help="결과를 JSON 파일로도 저장")
    ap.add_argument("--no-ocr", action="store_true", help="스캔본 OCR을 끔(빠르게 점검할 때)")
    a = ap.parse_args(argv)
    try:
        rules = json.loads(Path(a.rules).read_text(encoding="utf-8"))
        ref_s = a.date or rules.get("reference_date")
        ref = dt.date.fromisoformat(ref_s) if ref_s else dt.date.today()
        rep = run(a.paths, rules, ref, use_ocr=not a.no_ocr)
    except Exception as e:
        print(f"실행 오류: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print_report(rep, rules, ref)
    if a.json:
        Path(a.json).write_text(json.dumps([asdict(f) for f in rep.findings], ensure_ascii=False, indent=2),
                                encoding="utf-8")
    return 1 if rep.fatal else 0


if __name__ == "__main__":
    sys.exit(main())
