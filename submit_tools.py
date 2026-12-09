"""제출 서류 도구 (Personal Toolbox 2차).

사용:
  python submit_tools.py merge   <출력.pdf> <입력.pdf...>
  python submit_tools.py split   <입력.pdf> --ranges "1-2,3,4-" --out-dir <폴더>
  python submit_tools.py compress <입력.pdf> <출력.pdf> [--image-quality 60] [--max-px 2000]
  python submit_tools.py mask-verify <파일 또는 폴더...> [--targets rrn,phone,email] [--pattern 정규식] [--ocr]
  python submit_tools.py rename-plan <제출 폴더> --rules rules/x.json [--name 홍길동] [--copy-to <새 폴더>]
  python submit_tools.py checklist <제출 폴더> --rules rules/x.json [--with-presubmit] [--md 보고서.md]

원칙
- 원본은 읽기만 한다. 출력은 **새 파일**에만 쓰고, 이미 있는 파일·입력 파일·입력 폴더에는 쓰지 않는다.
- 새 설치 없음: pypdf·Pillow(설치돼 있음) + 기존 presubmit_check(정규식·OCR·규칙 파일) 재사용.
- 보고서에는 개인정보를 가린 형태(presubmit_check.mask_hit)로만 표시한다.

종료 코드: 0 = 정상/치명 없음, 1 = 치명 문제(누락·마스킹 누출), 2 = 실행 오류
"""
from __future__ import annotations

import argparse
import fnmatch
import html
import json
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, asdict
from pathlib import Path

import presubmit_check as pc

FATAL, WARN, INFO = pc.FATAL, pc.WARN, pc.INFO


class ToolError(Exception):
    pass


# ───────────────────────── 출력 안전장치 ─────────────────────────
def safe_out(path: str | Path, inputs: list[Path]) -> Path:
    """새 파일 경로만 허용: 기존 파일·입력 파일 덮어쓰기 금지."""
    out = Path(path).resolve()
    if out.exists():
        raise ToolError(f"출력 파일이 이미 있습니다(덮어쓰지 않음): {out.name}")
    if any(out == Path(i).resolve() for i in inputs):
        raise ToolError("출력 경로가 입력 파일과 같습니다")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def safe_out_dir(path: str | Path, src_dirs: list[Path]) -> Path:
    """복사 대상 폴더는 원본 폴더(및 그 하위)와 달라야 한다."""
    d = Path(path).resolve()
    for s in src_dirs:
        s = Path(s).resolve()
        if d == s or s in d.parents:
            raise ToolError("출력 폴더가 원본(제출) 폴더 안에 있습니다 — 다른 폴더를 지정하세요")
    d.mkdir(parents=True, exist_ok=True)
    return d


def outside_input_dirs(out: Path, inputs: list[Path]) -> Path:
    """출력 위치가 입력 파일이 있는 폴더(및 그 하위)이면 거부 — 원본 폴더 오염 방지(PTB-03)."""
    out = Path(out).resolve()
    for i in inputs:
        d = Path(i).resolve().parent
        if out.parent == d or d in out.parents:
            raise ToolError(f"출력 위치가 입력 파일 폴더({d.name}) 안입니다 — 원본 폴더 밖의 새 폴더를 지정하세요")
    return out


def _pdf_inputs(paths: list[str]) -> list[Path]:
    out = []
    for p in map(Path, paths):
        if not p.is_file():
            raise ToolError(f"파일이 없습니다: {p}")
        if p.suffix.lower() != ".pdf":
            raise ToolError(f"PDF가 아닙니다: {p.name}")
        out.append(p)
    return out


def signature_info(r) -> list[str]:
    """전자서명 흔적: 값이 든 서명 필드(/FT /Sig + /V), AcroForm SigFlags, 문서 권한(/Perms DocMDP·UR3)."""
    found = []
    root = r.trailer["/Root"]
    try:
        perms = root.get("/Perms")
        if perms is not None:
            found += [f"권한서명 {k}" for k in perms.get_object().keys()]
        af = root.get("/AcroForm")
        af = af.get_object() if af is not None else None
        if af is not None and int(af.get("/SigFlags", 0)) & 1:
            found.append("SigFlags")
    except Exception:
        pass
    try:
        for name, f in (r.get_fields() or {}).items():
            if f.get("/FT") == "/Sig" and f.get("/V") is not None:
                found.append(f"서명 필드 {name}")
    except Exception:
        pass
    return found


def _reader(p: Path, allow_signed: bool = False):
    from pypdf import PdfReader
    r = PdfReader(str(p))
    if r.is_encrypted:
        raise ToolError(f"암호가 걸린 PDF는 처리하지 않습니다: {p.name}")
    if not allow_signed:
        sig = signature_info(r)
        if sig:
            raise ToolError(f"전자서명 PDF는 변환·병합·분할·압축하지 않습니다(서명 무효화): {p.name} — {', '.join(sig[:2])}")
    return r


# ───────────────────────── PDF 병합·분할·압축 ─────────────────────────
def merge(out: str, inputs: list[str]) -> dict:
    from pypdf import PdfWriter
    files = _pdf_inputs(inputs)
    counts = [len(_reader(f).pages) for f in files]   # 암호·전자서명 PDF는 출력 전에 거부
    dst = safe_out(outside_input_dirs(out, files), files)
    w = PdfWriter()
    pages = []
    for f, n in zip(files, counts):
        w.append(str(f))
        pages.append({"file": f.name, "pages": n})
    with open(dst, "wb") as fh:
        w.write(fh)
    return {"output": str(dst), "inputs": pages, "total_pages": sum(p["pages"] for p in pages)}


def parse_ranges(spec: str, n: int) -> list[tuple[int, int]]:
    """'1-2,3,4-' → [(1,2),(3,3),(4,n)] (1부터 셈). 범위 밖·역순은 오류."""
    out = []
    for part in [s.strip() for s in spec.split(",") if s.strip()]:
        m = re.fullmatch(r"(\d+)?\s*(-)?\s*(\d+)?", part)
        if not m or (not m.group(1) and not m.group(3)):
            raise ToolError(f"페이지 범위 형식 오류: {part}")
        a = int(m.group(1)) if m.group(1) else 1
        b = (int(m.group(3)) if m.group(3) else n) if m.group(2) else a
        if not (1 <= a <= b <= n):
            raise ToolError(f"페이지 범위가 문서({n}쪽)를 벗어납니다: {part}")
        out.append((a, b))
    if not out:
        raise ToolError("페이지 범위가 비었습니다")
    return out


def split(inp: str, ranges: str, out_dir: str) -> dict:
    from pypdf import PdfWriter
    [src] = _pdf_inputs([inp])
    r = _reader(src)
    spans = parse_ranges(ranges, len(r.pages))
    d = Path(out_dir)
    targets = [d / f"{src.stem}_p{a}-{b}.pdf" if a != b else d / f"{src.stem}_p{a}.pdf" for a, b in spans]
    for t in targets:
        outside_input_dirs(t, [src])
    outs = [safe_out(t, [src]) for t in targets]  # 하나라도 이미 있으면 아무것도 쓰지 않음
    if len({str(o) for o in outs}) != len(outs):
        raise ToolError("같은 범위가 두 번 들어 있습니다")
    result = []
    for (a, b), o in zip(spans, outs):
        w = PdfWriter()
        for i in range(a - 1, b):
            w.add_page(r.pages[i])
        with open(o, "wb") as fh:
            w.write(fh)
        result.append({"output": str(o), "pages": f"{a}-{b}"})
    return {"source_pages": len(r.pages), "outputs": result}


def compress(inp: str, out: str, image_quality: int | None = None, max_px: int | None = None) -> dict:
    """무손실(내용 스트림 deflate·동일 객체 병합) + 선택적 이미지 재압축(JPEG 품질·최대 변 길이)."""
    from pypdf import PdfWriter
    [src] = _pdf_inputs([inp])
    _reader(src)
    dst = safe_out(outside_input_dirs(out, [src]), [src])
    if image_quality is not None and not (10 <= image_quality <= 95):
        raise ToolError("--image-quality 는 10~95 사이")
    w = PdfWriter(clone_from=str(src))
    images = 0
    for page in w.pages:
        if image_quality or max_px:
            for img in page.images:
                im = img.image
                if im is None:
                    continue
                if max_px and max(im.size) > max_px:
                    im = im.copy()
                    im.thumbnail((max_px, max_px))
                if im.mode not in ("RGB", "L"):
                    im = im.convert("RGB")
                img.replace(im, quality=image_quality or 75)
                images += 1
        page.compress_content_streams(level=9)
    w.compress_identical_objects()  # 6.6.2: 기본값 = 중복 병합·미참조 제거
    with open(dst, "wb") as fh:
        w.write(fh)
    before, after = src.stat().st_size, dst.stat().st_size
    return {"output": str(dst), "before": before, "after": after,
            "ratio": round(after / before, 3) if before else None, "images_recompressed": images,
            "note": "" if after < before else "크기가 줄지 않았습니다 — 원본을 그대로 제출하세요"}


# ───────────────────────── 비가역 마스킹 검증 ─────────────────────────
@dataclass
class Finding:
    level: str
    file: str
    check: str
    message: str


TARGETS = {
    "rrn": [pc.RRN, pc.RRN_PARTIAL_LEAK],
    "phone": [re.compile(r"(?<!\d)01[016789]\s*-?\s*\d{3,4}\s*-?\s*\d{4}(?!\d)")],
    "email": [re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")],
}
FILL_RECT = re.compile(rb"\bre\s+(?:f\*?|F|B\*?|b\*?)\b")
COVER_ANNOTS = {"/Redact", "/Square", "/Highlight", "/Ink", "/FreeText", "/Stamp"}
META_SENSITIVE_EXIF = {0x013B: "Artist", 0x8298: "Copyright", 0x010E: "ImageDescription", 0x9C9F: "XPSubject",
                       0x9C9B: "XPTitle", 0x9C9D: "XPAuthor", 0x8825: "GPSInfo", 0xA430: "CameraOwnerName"}


def _hits(text: str, patterns: list[re.Pattern]) -> list[str]:
    out = []
    for rx in patterns:
        for m in rx.finditer(text):
            out.append(pc.mask_hit(m.group(0)))
    return out


XMP_PERSON = re.compile(r"<(dc:creator|pdf:Author|xmp:CreatorTool|photoshop:AuthorsPosition)\b", re.I)


def _verify_xmp(p: Path, r, patterns: list[re.Pattern]) -> list[Finding]:
    """XMP 메타데이터(문서 정보와 별도 저장, 편집기 이력이 남기도 함)의 원문 XML을 검사."""
    try:
        md = r.trailer["/Root"].get("/Metadata")
        if md is None:
            return []
        xml = md.get_object().get_data().decode("utf-8", "replace")
    except Exception as e:
        return [Finding(WARN, p.name, "XMP", f"XMP를 읽지 못함({type(e).__name__}) — 육안 확인 필요")]
    fs = []
    hits = _hits(xml, patterns)
    if hits:
        fs.append(Finding(FATAL, p.name, "XMP 속 원문", f"XMP 메타데이터에 개인정보 — {', '.join(hits[:3])}"))
    tags = sorted({m.group(1) for m in XMP_PERSON.finditer(xml)})
    if tags:
        fs.append(Finding(INFO, p.name, "XMP", f"XMP에 작성자·도구 항목({', '.join(tags)}) — 이름이 들어 있는지 확인"))
    if re.search(r"<xmpMM:History\b", xml, re.I):
        fs.append(Finding(WARN, p.name, "XMP 편집 이력", "XMP에 편집 이력(xmpMM:History)이 있음 — 원본 파일명·경로가 남을 수 있음"))
    return fs


def _field_text(v) -> str:
    try:
        v = v.get_object()
    except Exception:
        pass
    if isinstance(v, (list, tuple)):
        return " ".join(_field_text(x) for x in v)
    return str(v)


def _verify_fields(p: Path, r, patterns: list[re.Pattern]) -> list[Finding]:
    """양식 필드 값(/V·/DV)은 화면 표시(appearance)와 별개로 남는다 — 화면을 가려도 값이 그대로일 수 있음."""
    try:
        fields = r.get_fields() or {}
    except Exception as e:
        return [Finding(WARN, p.name, "양식 필드", f"양식 필드를 읽지 못함({type(e).__name__})")]
    fs, editable = [], 0
    for name, f in fields.items():
        if f.get("/FT") == "/Sig":
            continue
        editable += 1
        vals = " ".join(_field_text(f[k]) for k in ("/V", "/DV") if f.get(k) is not None)
        hits = _hits(vals, patterns) + _hits(str(name), patterns)
        if hits:
            fs.append(Finding(FATAL, p.name, "양식 필드 속 원문",
                              f"양식 필드 '{pc.mask_hit(str(name))[:30]}' 값에 개인정보 — {', '.join(hits[:3])}"))
    if editable:
        fs.append(Finding(INFO, p.name, "양식 필드", f"편집 가능한 양식 필드 {editable}개 — 가림본은 인쇄(PDF)로 평면화해 제출 권장"))
    return fs


ANNOT_TEXT_KEYS = ("/Contents", "/T", "/RC", "/Subj")


def _annot_texts(a) -> str:
    """주석의 글 내용(/Contents·작성자 /T·서식 글 /RC·제목 /Subj) + 팝업 — 화면에 안 보여도 파일에 남는다(PTB-01)."""
    out = []
    for k in ANNOT_TEXT_KEYS:
        v = a.get(k)
        if v is not None:
            out.append(_field_text(v))
    try:
        pop = a.get("/Popup")
        if pop is not None:
            pop = pop.get_object()
            out += [_field_text(pop[k]) for k in ANNOT_TEXT_KEYS if pop.get(k) is not None]
    except Exception:
        pass
    joined = "\n".join(out)
    # /RC는 XHTML: 엔티티(&#57; 등)와 태그로 숫자를 쪼개 숨길 수 있으므로 해석본도 함께 검사
    return joined + "\n" + html.unescape(re.sub(r"<[^>]+>", "", joined))


def _bytes_text(b: bytes) -> str:
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace")
    return b.decode("utf-8", "replace")


def _pdf_text(r) -> str:
    parts = []
    for page in r.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            pass
        for a in page.get("/Annots") or []:
            try:
                parts.append(_annot_texts(a.get_object()))
            except Exception:
                pass
    return "\n".join(parts)


def _verify_attachments(p: Path, r, patterns: list[re.Pattern]) -> list[Finding]:
    """첨부 파일: r.attachments 로 /Names 트리의 간접 참조까지 풀어 이름·내용 바이트를 검사(PTB-02)."""
    from io import BytesIO
    from pypdf import PdfReader
    try:
        att = dict(r.attachments)
    except Exception as e:
        return [Finding(WARN, p.name, "첨부 파일", f"첨부 목록을 읽지 못함({type(e).__name__}) — 육안 확인 필요")]
    if not att:
        return []
    fs = [Finding(WARN, p.name, "첨부 파일", f"PDF 안에 첨부 파일 {len(att)}개 — 원본이 들어 있을 수 있음")]
    for name, datas in att.items():
        for data in datas if isinstance(datas, list) else [datas]:
            text = _bytes_text(data)
            if data[:5] == b"%PDF-":
                try:
                    text += "\n" + _pdf_text(PdfReader(BytesIO(data)))
                except Exception:
                    pass
            hits = _hits(text, patterns) + _hits(str(name), patterns)
            if hits:
                fs.append(Finding(FATAL, p.name, "첨부 속 원문",
                                  f"첨부 '{pc.mask_hit(str(name))[:30]}'에 개인정보 — {', '.join(hits[:3])}"))
    return fs


def _verify_revisions(p: Path, raw: bytes, patterns: list[re.Pattern]) -> list[Finding]:
    """증분 저장된 이전 판을 %%EOF 위치마다 잘라 다시 열어 본문·주석을 검사(PTB-02)."""
    from io import BytesIO
    from pypdf import PdfReader
    fs, pos = [], []
    i = raw.find(b"%%EOF")
    while i != -1:
        pos.append(i + 5)
        i = raw.find(b"%%EOF", i + 5)
    for n, end in enumerate(pos[:-1], 1):  # 마지막 = 현재 판(본 검사에서 다룸)
        try:
            old = PdfReader(BytesIO(raw[:end]))
            hits = _hits(_pdf_text(old), patterns)
        except Exception:
            continue
        if hits:
            fs.append(Finding(FATAL, p.name, "이전 판 원문",
                              f"이전 저장본 {n}번째 판에 개인정보가 남아 있음(파일 안에서 복원 가능) — {', '.join(hits[:3])}"))
    return fs


def verify_pdf(p: Path, patterns: list[re.Pattern]) -> list[Finding]:
    from pypdf import PdfReader
    fs: list[Finding] = []
    raw = p.read_bytes()
    eof = raw.count(b"%%EOF")
    if eof > 1:
        fs.append(Finding(WARN, p.name, "수정 이력", f"PDF 저장 이력이 {eof}개 — 이전 판에 가리기 전 원문이 남아 있을 수 있음. "
                                                   "'다른 이름으로 인쇄(PDF)'로 새로 만들 것"))
        fs += _verify_revisions(p, raw, patterns)
    r = PdfReader(str(p))
    if r.is_encrypted:
        return fs + [Finding(WARN, p.name, "암호", "암호 PDF라 검증 불가")]
    sig = signature_info(r)
    if sig:
        fs.append(Finding(INFO, p.name, "전자서명", f"전자서명 PDF({', '.join(sig[:2])}) — 병합·분할·압축 대상에서 제외됨. 원본 그대로 제출"))
    fs += _verify_xmp(p, r, patterns)
    fs += _verify_fields(p, r, patterns)
    fs += _verify_attachments(p, r, patterns)
    meta = r.metadata or {}
    keys = [k for k in ("/Author", "/Title", "/Subject", "/Keywords") if meta.get(k)]
    if keys:
        fs.append(Finding(INFO, p.name, "문서 정보", f"문서 속성에 값이 있음({', '.join(k[1:] for k in keys)}) — 이름 등이 들어 있는지 확인"))
    for i, page in enumerate(r.pages, 1):
        try:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        hits = _hits(txt, patterns)
        content = b""
        try:
            c = page.get_contents()
            content = c.get_data() if c is not None else b""
        except Exception:
            pass
        annots, ann_hits = [], []
        for a in page.get("/Annots") or []:
            try:
                ao = a.get_object()
                annots.append(str(ao.get("/Subtype")))
                ann_hits += _hits(_annot_texts(ao), patterns)
            except Exception:
                pass
        if ann_hits:
            fs.append(Finding(FATAL, p.name, "주석 속 원문", f"{i}쪽: 주석(메모·글상자 등) 내용에 개인정보 — {', '.join(ann_hits[:3])}"))
        if "/Redact" in annots:
            fs.append(Finding(FATAL, p.name, "가림 미적용", f"{i}쪽: 가림(Redact) 표시만 있고 '적용'되지 않음 — 원문이 그대로 있음"))
        if hits:
            covered = bool(FILL_RECT.search(content)) or any(a in COVER_ANNOTS for a in annots)
            how = ("검은 상자·주석으로 덮었지만 아래 글자가 남아 있음(겉보기만 가림)" if covered
                   else "가려지지 않은 개인정보")
            fs.append(Finding(FATAL, p.name, "원문 잔존", f"{i}쪽: {how} — {', '.join(hits[:3])}"
                                                         + (f" 외 {len(hits) - 3}건" if len(hits) > 3 else "")))
        elif not txt.strip() and page.images:
            fs.append(Finding(INFO, p.name, "이미지 쪽", f"{i}쪽: 글자 없는 이미지 쪽 — 이미지로 굳힌 가림은 복원 불가(--ocr로 재확인 가능)"))
    return fs


def verify_image(p: Path, patterns: list[re.Pattern]) -> list[Finding]:
    from PIL import Image
    fs: list[Finding] = []
    with Image.open(p) as im:
        exif = im.getexif()
        found = [name for tag, name in META_SENSITIVE_EXIF.items() if exif.get(tag)]
        if found:
            fs.append(Finding(WARN, p.name, "사진 속성(EXIF)", f"속성에 {', '.join(found)} 값이 있음 — 위치·이름이 남을 수 있음"))
        texts = [str(v) for v in (im.info or {}).values() if isinstance(v, (str, bytes))]
        texts += [str(v) for v in exif.values() if isinstance(v, (str, bytes))]
        hits = _hits("\n".join(texts), patterns)
        if hits:
            fs.append(Finding(FATAL, p.name, "속성 속 원문", f"파일 속성(메타데이터)에 개인정보 — {', '.join(hits[:3])}"))
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            fs.append(Finding(INFO, p.name, "투명도", "투명 채널이 있음 — 가림을 반투명으로 칠하지 않았는지 육안 확인"))
    return fs


def mask_verify(paths: list[str], targets: list[str], extra: list[str] | None = None,
                use_ocr: bool = False) -> list[Finding]:
    patterns: list[re.Pattern] = []
    for t in targets:
        if t not in TARGETS:
            raise ToolError(f"알 수 없는 대상: {t} (rrn, phone, email)")
        patterns += TARGETS[t]
    patterns += [re.compile(x) for x in (extra or [])]
    files = pc.collect(paths)
    fs: list[Finding] = []
    for f in files:
        ext = f.suffix.lower()
        if ext == ".pdf" or ext in pc.IMAGE_EXTS:
            try:
                fs += verify_pdf(f, patterns) if ext == ".pdf" else verify_image(f, patterns)
            except Exception as e:  # 손상·비표준 파일은 건너뛰지 말고 육안 확인 대상으로 남긴다
                fs.append(Finding(WARN, f.name, "열 수 없음", f"파일을 읽지 못함({type(e).__name__}) — 육안 확인 필요"))
                continue
        elif ext in {".hwpx", ".txt", ".md"}:
            txt, err = pc.extract_text(f)
            hits = _hits(txt, patterns)
            if hits:
                fs.append(Finding(FATAL, f.name, "원문 잔존", f"본문에 가려지지 않은 개인정보 — {', '.join(hits[:3])}"))
            if ext == ".hwpx":
                fs.append(Finding(INFO, f.name, "편집 가능 형식", "HWPX는 편집 가능한 원본 형식 — 가림본은 PDF로 굳혀 제출 권장"))
        else:
            continue
        if use_ocr and (ext in pc.IMAGE_EXTS or ext == ".pdf"):
            try:
                hits = _hits(pc.ocr_file(f), patterns)
                if hits:
                    fs.append(Finding(FATAL, f.name, "화면상 노출(OCR)", f"보이는 글자에 개인정보 — {', '.join(hits[:3])}"))
            except Exception as e:
                fs.append(Finding(WARN, f.name, "OCR", f"OCR 실패: {e}"))
    return fs


# ───────────────────────── 제출용 파일명 정규화 ─────────────────────────
FORBIDDEN = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
try:  # 파일 검색기(personal-file-index)의 버전 접미 규칙 재사용
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "personal-file-index"))
    from fileindex import version_key as _version_key  # type: ignore
except Exception:  # 단독 배포 시 최소 규칙
    _VK = re.compile(r"(?:[\s_\-]*(?:\(\d+\)|_?v\d+|최종|수정|복사본|초안|\d{6,8}))+$", re.I)

    def _version_key(name: str):
        base = _VK.sub("", name)
        return base, name[len(base):].strip(" _-")
finally:
    sys.path.pop(0)


def clean_part(s: str) -> str:
    s = unicodedata.normalize("NFC", s)               # macOS 자모 분리(NFD) 이름 정리
    s = FORBIDDEN.sub("", s)
    s = re.sub(r"[\s_]+", "_", s).strip("._ ")
    return s


def doc_list(rules: dict) -> list[dict]:
    """규칙의 documents(없으면 attachments)를 제출 서류 목록으로 쓴다."""
    docs = rules.get("documents") or rules.get("attachments") or []
    if not docs:
        raise ToolError("규칙 파일에 documents 또는 attachments 목록이 없습니다")
    return [{"no": i, "name": d["name"], "patterns": d.get("patterns", [f"*{d['name']}*"]),
             "required": d.get("required", True), "ext": [e.lower() for e in d.get("ext", [])]}
            for i, d in enumerate(docs, 1)]


def _match(f: Path, d: dict) -> bool:
    name = unicodedata.normalize("NFC", f.name)
    return pc.match_any(name, d["patterns"])


def match_docs(files: list[Path], docs: list[dict]) -> tuple[dict[int, list[Path]], list[Path]]:
    """파일마다 처음 맞는 서류 하나에만 배정한다(이중 집계 방지)."""
    by_doc: dict[int, list[Path]] = {d["no"]: [] for d in docs}
    extra: list[Path] = []
    for f in files:
        d = next((d for d in docs if _match(f, d)), None)
        (by_doc[d["no"]] if d else extra).append(f)
    return by_doc, extra


def short_name(doc_name: str) -> str:
    return clean_part(re.sub(r"\(.*?\)", "", doc_name)) or clean_part(doc_name)


def rename_plan(folder: str, rules: dict, person: str | None = None, template: str | None = None) -> list[dict]:
    src = Path(folder)
    if not src.is_dir():
        raise ToolError(f"폴더가 아닙니다: {folder}")
    files = pc.collect([folder])
    docs = doc_list(rules)
    by_doc, extra = match_docs(files, docs)
    tpl = template or rules.get("files", {}).get("name_template") or ("{no:02d}_{doc}_{name}" if person else "{no:02d}_{doc}")
    plan, used = [], set()
    for d in docs:
        group = by_doc[d["no"]]
        for k, f in enumerate(group, 1):
            stem = tpl.format(no=d["no"], doc=short_name(d["name"]), name=clean_part(person or ""))
            stem = clean_part(stem)
            if len(group) > 1:
                stem += f"_{k}"
            new = stem + f.suffix.lower()
            while new.lower() in used:
                new = f"{Path(new).stem}_dup{f.suffix.lower()}"
            used.add(new.lower())
            base, label = _version_key(unicodedata.normalize("NFC", f.stem))
            plan.append({"from": f.relative_to(src).as_posix(), "to": new, "doc": d["name"],
                         "version_label": label or "", "changed": f.name != new})
    for f in extra:
        plan.append({"from": f.relative_to(src).as_posix(), "to": None, "doc": None,
                     "version_label": "", "changed": False, "note": "규칙 목록에 없는 파일 — 제출 대상인지 확인"})
    return plan


def apply_copy(folder: str, plan: list[dict], dest: str) -> list[str]:
    src = Path(folder)
    d = safe_out_dir(dest, [src])
    outs = [safe_out(d / p["to"], [src / p["from"]]) for p in plan if p["to"]]  # 미리 전부 검사
    for p, o in zip([p for p in plan if p["to"]], outs):
        shutil.copy2(src / p["from"], o)  # 복사만 — 원본 이름·내용 그대로
    return [str(o) for o in outs]


# ───────────────────────── 제출 서류 목록·누락 보고서 ─────────────────────────
def checklist(folder: str, rules: dict, with_presubmit: bool = False, ref=None) -> dict:
    files = pc.collect([folder])
    docs = doc_list(rules)
    by_doc, extra = match_docs(files, docs)
    allowed = {e.lower() for e in rules.get("files", {}).get("allowed_ext", [])}
    rows, missing = [], []
    for d in docs:
        group = by_doc[d["no"]]
        exts = set(d["ext"]) or allowed
        bad_ext = [f.name for f in group if exts and f.suffix.lower() not in exts]
        if not group:
            status = "누락" if d["required"] else "해당 시 제출"
            if d["required"]:
                missing.append(d["name"])
        elif bad_ext:
            status = "형식 확인"
        elif len(group) > 1:
            versions = {_version_key(unicodedata.normalize("NFC", f.stem))[0] for f in group}
            status = "버전 중복 의심" if len(versions) < len(group) else "여러 파일"
        else:
            status = "있음"
        rows.append({"no": d["no"], "doc": d["name"], "required": d["required"], "status": status,
                     "files": [f.name for f in group], "bad_ext": bad_ext})
    out = {"title": rules.get("title", ""), "rows": rows, "missing": missing,
           "extra": [f.name for f in extra], "presubmit": None}
    if with_presubmit:
        import datetime as dt
        ref = ref or dt.date.fromisoformat(rules.get("reference_date") or dt.date.today().isoformat())
        rep = pc.run([folder], rules, ref, use_ocr=False)
        out["presubmit"] = {"fatal": len(rep.fatal), "warn": sum(f.level == WARN for f in rep.findings),
                            "fatal_items": [f"{f.category} | {f.file} | {f.message}" for f in rep.fatal]}
    return out


def checklist_md(c: dict) -> str:
    L = [f"# 제출 서류 점검 — {c['title']}", "", "| 순번 | 서류 | 필수 | 상태 | 파일 |", "|---|---|---|---|---|"]
    for r in c["rows"]:
        mark = "**누락**" if r["status"] == "누락" else r["status"]
        L.append(f"| {r['no']} | {r['doc']} | {'필수' if r['required'] else '선택'} | {mark} | "
                 f"{', '.join(r['files']) or '-'} |")
    L += ["", f"- 누락 필수 서류: {', '.join(c['missing']) or '없음'}",
          f"- 목록에 없는 파일: {', '.join(c['extra']) or '없음'}"]
    if c["presubmit"]:
        p = c["presubmit"]
        L.append(f"- 내용 점검(presubmit_check): 치명 {p['fatal']} · 주의 {p['warn']}")
        L += [f"  - {x}" for x in p["fatal_items"]]
    if c.get("manual"):
        L += ["", "## 사람이 직접 확인"] + [f"- {m}" for m in c["manual"]]
    return "\n".join(L) + "\n"


# ───────────────────────── CLI ─────────────────────────
def _load_rules(p: str) -> dict:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="제출 서류 도구 (원본 읽기 전용, 새 파일에만 출력)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("merge"); s.add_argument("out"); s.add_argument("inputs", nargs="+")
    s = sub.add_parser("split"); s.add_argument("input"); s.add_argument("--ranges", required=True); s.add_argument("--out-dir", required=True)
    s = sub.add_parser("compress"); s.add_argument("input"); s.add_argument("out")
    s.add_argument("--image-quality", type=int); s.add_argument("--max-px", type=int)
    s = sub.add_parser("mask-verify"); s.add_argument("paths", nargs="+")
    s.add_argument("--targets", default="rrn"); s.add_argument("--pattern", action="append"); s.add_argument("--ocr", action="store_true")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("rename-plan"); s.add_argument("folder"); s.add_argument("--rules", required=True)
    s.add_argument("--name"); s.add_argument("--template"); s.add_argument("--copy-to"); s.add_argument("--json", action="store_true")
    s = sub.add_parser("checklist"); s.add_argument("folder"); s.add_argument("--rules", required=True)
    s.add_argument("--with-presubmit", action="store_true"); s.add_argument("--md"); s.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "merge":
            print(json.dumps(merge(a.out, a.inputs), ensure_ascii=False, indent=2)); return 0
        if a.cmd == "split":
            print(json.dumps(split(a.input, a.ranges, a.out_dir), ensure_ascii=False, indent=2)); return 0
        if a.cmd == "compress":
            print(json.dumps(compress(a.input, a.out, a.image_quality, a.max_px), ensure_ascii=False, indent=2)); return 0
        if a.cmd == "mask-verify":
            fs = mask_verify(a.paths, [t.strip() for t in a.targets.split(",") if t.strip()], a.pattern, a.ocr)
            if a.json:
                print(json.dumps([asdict(f) for f in fs], ensure_ascii=False, indent=2))
            else:
                for f in sorted(fs, key=lambda x: ({FATAL: 0, WARN: 1, INFO: 2}[x.level], x.file)):
                    print(f"  [{f.level}] {f.check} | {f.file} | {f.message}")
                fatal = sum(f.level == FATAL for f in fs)
                print(f"■ 마스킹 검증: {'원문 누출 있음 — 다시 가린 뒤 PDF로 새로 만들 것' if fatal else '치명 문제 없음'} (치명 {fatal})")
            return 1 if any(f.level == FATAL for f in fs) else 0
        if a.cmd == "rename-plan":
            plan = rename_plan(a.folder, _load_rules(a.rules), a.name, a.template)
            if a.json:
                print(json.dumps(plan, ensure_ascii=False, indent=2))
            else:
                for p in plan:
                    tag = f" [{p['version_label']}]" if p["version_label"] else ""
                    print(f"  {p['from']}{tag}  →  {p['to'] or '(제외) ' + p.get('note', '')}")
            if a.copy_to:
                outs = apply_copy(a.folder, plan, a.copy_to)
                print(f"■ 새 폴더에 {len(outs)}개 복사(원본 그대로 둠): {a.copy_to}")
            return 0
        if a.cmd == "checklist":
            rules = _load_rules(a.rules)
            c = checklist(a.folder, rules, a.with_presubmit)
            c["manual"] = rules.get("manual_checks", [])
            md = checklist_md(c)
            print(json.dumps(c, ensure_ascii=False, indent=2) if a.json else md)
            if a.md:
                if Path(a.folder).resolve() in Path(a.md).resolve().parents:
                    raise ToolError("보고서를 제출 폴더 안에 만들지 않습니다 — 다른 경로를 지정하세요")
                safe_out(a.md, []).write_text(md, encoding="utf-8")
            fatal = bool(c["missing"]) or bool(c["presubmit"] and c["presubmit"]["fatal"])
            return 1 if fatal else 0
    except (ToolError, FileNotFoundError, ValueError) as e:
        print(f"실행 오류: {e}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
