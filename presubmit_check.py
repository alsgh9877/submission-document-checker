"""원서 제출 전 점검 도구 (Personal Toolbox 1차).

사용: python presubmit_check.py <제출 폴더 또는 파일...> --rules rules/<규칙>.json [--date YYYY-MM-DD] [--json 결과.json]

- 입력 파일은 읽기만 한다. 어떤 파일도 수정·이동·삭제하지 않는다.
- 텍스트 추출 함수는 30_공부_학교/공부/writing_project/extract_records.py 의
  extract_hwpx / extract_pdf 를 재사용·보강한 것이다.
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
def extract_hwpx(path: Path) -> str:
    """HWPX(zip+XML)의 본문 section XML에서 텍스트를 문단 단위로 뽑는다."""
    lines: list[str] = []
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
            def walk(elem):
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
                        lines.append(line)
                    for n in nested:
                        walk(n)
                else:
                    for ch in elem:
                        walk(ch)
            walk(root)
    return "\n".join(lines)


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
    base = name.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(base, p) for p in patterns)


def mask_hit(s: str) -> str:
    """보고서에 민감값이 그대로 찍히지 않도록 가운데를 가린다."""
    s = s.strip()
    if len(s) <= 4:
        return "*" * len(s)
    keep = max(2, len(s) // 4)
    return s[:keep] + "*" * (len(s) - keep * 2) + s[-keep:]


def snippet(text: str, start: int, end: int, width: int = 12) -> str:
    a, b = max(0, start - width), min(len(text), end + width)
    return text[a:b].replace("\n", " ")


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


def check_required(texts: dict[str, str], rules: dict, rep: Report):
    for item in rules.get("required_items", []):
        scope = item.get("files", ["*"])
        targets = {n: t for n, t in texts.items() if match_any(n, scope)}
        if not targets:
            continue
        for name, t in targets.items():
            if not any(k in t for k in item["keywords"]):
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
            t = re.sub(r["start"] + r".*?(?=" + r["end"] + r")", "", t, flags=re.S)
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
                rep.add(FATAL, "서명란", name, f"서명란 성명 미기재: “{line.strip()[:40]}”")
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
                            f"생년월일 노출: {m.group(1)} {mask_hit(tail)}")
        for word in mr.get("extra_patterns", []):
            for m in re.finditer(word, t):
                rep.add(WARN, "마스킹", name, f"민감 패턴 /{word}/: {mask_hit(m.group(0))}")


SCHOOL_RE = re.compile(r"[가-힣A-Za-z]{2,}(?:대학교|대학원|대학|고등학교|여자고등학교|중학교|초등학교|고교|여고|여중)")


def check_blind(texts: dict[str, str], rules: dict, rep: Report):
    br = rules.get("blind", {})
    if not br.get("enabled", True):
        return
    scope = br.get("files", ["*"])
    allow = set(br.get("allow_words", []))
    words = br.get("words", [])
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
                rep.add(FATAL, "블라인드", name, f"학교명 의심어 “{m.group(0)}” · 문맥: …{snippet(t, m.start(), m.end())}…")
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
