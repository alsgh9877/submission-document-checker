"""submit_tools 가상 문서 테스트. 실행: python -m unittest discover -s tests -v

모든 문서는 임시 폴더에 새로 만든 가상 문서(홍길동·900101-1234567 등 가상 값)다. 실제 원서는 쓰지 않는다.
"""
import hashlib
import io
import json
import random
import sys
import tempfile
import unicodedata
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import submit_tools as st  # noqa: E402
import make_virtual_docs as mk  # noqa: E402
from pypdf import PdfReader, PdfWriter  # noqa: E402
from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject,  # noqa: E402
                           IndirectObject, NameObject)
from PIL import Image  # noqa: E402

RULES = json.loads((ROOT / "rules" / "virtual_test.json").read_text(encoding="utf-8"))
FAKE_RRN = "900101-1234567"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def tree_digest(d: Path) -> dict:
    return {p.relative_to(d).as_posix(): (sha(p), p.stat().st_mtime_ns) for p in sorted(d.rglob("*")) if p.is_file()}


def overlay_black_box(src: Path, dst: Path):
    """글자 위에 검은 상자만 덧그린 '겉보기 가림' PDF(텍스트는 그대로)."""
    w = PdfWriter(clone_from=str(src))
    page = w.pages[0]
    s = DecodedStreamObject()
    s.set_data(page.get_contents().get_data() + b"\nq 0 0 0 rg 0 0 1000 1000 re f Q")
    page.replace_contents(s)
    with open(dst, "wb") as fh:
        w.write(fh)


def add_redact_annot(src: Path, dst: Path):
    w = PdfWriter(clone_from=str(src))
    annot = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Redact"),
                              NameObject("/Rect"): ArrayObject([FloatObject(v) for v in (10, 10, 200, 40)])})
    w.add_annotation(0, annot)
    with open(dst, "wb") as fh:
        w.write(fh)


def with_xmp(src: Path, dst: Path, keywords: str, history: bool = False):
    from pypdf.xmp import XmpInformation
    w = PdfWriter(clone_from=str(src))
    x = XmpInformation.create()
    x.dc_creator = ["가상 작성자"]
    x.pdf_keywords = keywords
    w.xmp_metadata = x
    if history:  # 편집기가 남기는 이력 노드를 흉내(원문 XML에 직접 삽입)
        md = w._root_object["/Metadata"].get_object()
        xml = md.get_data().replace(b"</rdf:Description>",
                                    b"<xmpMM:History xmlns:xmpMM='http://ns.adobe.com/xap/1.0/mm/'/></rdf:Description>", 1)
        md.set_data(xml)
    with open(dst, "wb") as fh:
        w.write(fh)


def with_fields(src: Path, dst: Path, value: str, signed: bool = False):
    """텍스트 양식 필드(값=value) 1개, signed면 값이 든 서명 필드와 SigFlags=3 추가."""
    from pypdf.generic import NumberObject, TextStringObject
    w = PdfWriter(clone_from=str(src))
    page = w.pages[0]
    rect = ArrayObject([FloatObject(v) for v in (50, 50, 250, 80)])
    tx = DictionaryObject({NameObject("/FT"): NameObject("/Tx"), NameObject("/T"): TextStringObject("rrn_field"),
                           NameObject("/V"): TextStringObject(value), NameObject("/Type"): NameObject("/Annot"),
                           NameObject("/Subtype"): NameObject("/Widget"), NameObject("/Rect"): rect})
    fields = [w._add_object(tx)]
    af = {NameObject("/Fields"): ArrayObject(fields)}
    if signed:
        sigv = w._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Sig"),
                                               NameObject("/Filter"): NameObject("/Adobe.PPKLite")}))
        sg = DictionaryObject({NameObject("/FT"): NameObject("/Sig"), NameObject("/T"): TextStringObject("sig1"),
                               NameObject("/V"): sigv, NameObject("/Type"): NameObject("/Annot"),
                               NameObject("/Subtype"): NameObject("/Widget"),
                               NameObject("/Rect"): ArrayObject([FloatObject(0)] * 4)})
        fields.append(w._add_object(sg))
        af[NameObject("/SigFlags")] = NumberObject(3)
    page[NameObject("/Annots")] = ArrayObject(fields)
    w._root_object[NameObject("/AcroForm")] = w._add_object(DictionaryObject(af))
    with open(dst, "wb") as fh:
        w.write(fh)


def with_annot(src: Path, dst: Path, subtype: str, contents: str):
    from pypdf.generic import TextStringObject
    w = PdfWriter(clone_from=str(src))
    w.add_annotation(0, DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject(subtype),
        NameObject("/Rect"): ArrayObject([FloatObject(v) for v in (10, 10, 30, 30)]),
        NameObject("/Contents"): TextStringObject(contents)}))
    with open(dst, "wb") as fh:
        w.write(fh)


def noisy_image_pdf(path: Path, size=(1600, 1600)):
    rnd = random.Random(7)
    im = Image.new("RGB", size)
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(size[0] * size[1])])
    im.save(path, "PDF", quality=95)


class SubmitToolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="submit_tools_"))
        cls.src = cls.tmp / "src"
        cls.src.mkdir()
        cls.pdf_a = cls.src / "a.pdf"
        cls.pdf_rrn = cls.src / "rrn.pdf"
        cls.pdf_masked = cls.src / "masked_ok.pdf"
        mk.write_pdf(cls.pdf_a, ["첫째 쪽 가상 문서"])
        mk.write_pdf(cls.pdf_rrn, ["가상 신청서", f"주민등록번호 {FAKE_RRN}"])
        mk.write_pdf(cls.pdf_masked, ["가상 신청서", "주민등록번호 900101-1******"])
        cls.pdf_img = cls.src / "scan_big.pdf"
        noisy_image_pdf(cls.pdf_img)
        # 3쪽짜리 문서
        cls.pdf3 = cls.src / "three.pdf"
        w = PdfWriter()   # 입력 폴더 안 출력은 merge가 거부하므로(PTB-03) 직접 만든다
        for f in (cls.pdf_a, cls.pdf_rrn, cls.pdf_masked):
            w.append(str(f))
        with open(cls.pdf3, "wb") as fh:
            w.write(fh)
        cls.before = tree_digest(cls.src)

    def out(self, name: str) -> Path:
        d = self.tmp / "out" / self._testMethodName
        d.mkdir(parents=True, exist_ok=True)
        return d / name

    def tearDown(self):
        self.assertEqual(tree_digest(self.src), self.before, "원본 폴더가 바뀌었습니다")

    # ── 병합·분할·압축 ──
    def test_merge_page_count_and_order(self):
        r = st.merge(str(self.out("m.pdf")), [str(self.pdf_a), str(self.pdf3)])
        self.assertEqual(r["total_pages"], 4)
        self.assertIn("첫째", PdfReader(r["output"]).pages[0].extract_text())

    def test_merge_refuses_overwrite(self):
        with self.assertRaises(st.ToolError):
            st.merge(str(self.pdf_a), [str(self.pdf_rrn)])           # 기존 파일
        with self.assertRaises(st.ToolError):
            st.merge(str(self.out("x.txt").with_suffix(".pdf")), [str(self.src / "nope.pdf")])

    def test_split_ranges(self):
        r = st.split(str(self.pdf3), "1,2-", str(self.out("").parent))
        self.assertEqual([len(PdfReader(o["output"]).pages) for o in r["outputs"]], [1, 2])
        with self.assertRaises(st.ToolError):   # 같은 출력이 이미 있으면 아무것도 쓰지 않음
            st.split(str(self.pdf3), "1", str(self.out("").parent))
        for bad in ("0-1", "3-2", "5", "a"):
            with self.assertRaises(st.ToolError):
                st.parse_ranges(bad, 3)

    def test_compress_reduces_image_pdf(self):
        r = st.compress(str(self.pdf_img), str(self.out("c.pdf")), image_quality=40, max_px=800)
        self.assertLess(r["after"], r["before"] * 0.5)
        self.assertEqual(r["images_recompressed"], 1)
        self.assertEqual(len(PdfReader(r["output"]).pages), 1)

    def test_compress_lossless_keeps_text(self):
        r = st.compress(str(self.pdf_rrn), str(self.out("c.pdf")))
        self.assertIn("가상 신청서", PdfReader(r["output"]).pages[0].extract_text())

    # ── 비가역 마스킹 검증 ──
    def checks(self, fs, level=None):
        return [(f.check, f.level) for f in fs if level is None or f.level == level]

    def test_overlay_box_is_detected_as_leak(self):
        p = self.out("overlay.pdf")
        overlay_black_box(self.pdf_rrn, p)
        fs = st.mask_verify([str(p)], ["rrn"])
        fatal = [f for f in fs if f.level == st.FATAL]
        self.assertTrue(fatal and "겉보기만" in fatal[0].message)
        self.assertNotIn(FAKE_RRN, json.dumps([f.message for f in fs], ensure_ascii=False))  # 보고서도 가림

    def test_plain_leak_and_proper_mask(self):
        self.assertIn(("원문 잔존", st.FATAL), self.checks(st.mask_verify([str(self.pdf_rrn)], ["rrn"])))
        self.assertEqual(self.checks(st.mask_verify([str(self.pdf_masked)], ["rrn"]), st.FATAL), [])

    def test_unapplied_redaction_annotation(self):
        p = self.out("redact.pdf")
        add_redact_annot(self.pdf_masked, p)
        self.assertIn(("가림 미적용", st.FATAL), self.checks(st.mask_verify([str(p)], ["rrn"])))

    def test_incremental_revision_warning(self):
        p = self.out("rev.pdf")
        p.write_bytes(self.pdf_masked.read_bytes())
        w = PdfWriter(str(p), incremental=True)
        w.add_metadata({"/Title": "가상"})
        with open(p, "ab") as fh:
            w.write(fh)
        self.assertIn(("수정 이력", st.WARN), self.checks(st.mask_verify([str(p)], ["rrn"])))

    def test_ptb01_annotation_contents(self):
        for sub in ("/Text", "/FreeText"):
            leak, ok = self.out(f"ann_leak{sub[1:]}.pdf"), self.out(f"ann_ok{sub[1:]}.pdf")
            with_annot(self.pdf_masked, leak, sub, f"메모: 주민 {FAKE_RRN}")
            with_annot(self.pdf_masked, ok, sub, "메모: 확인 완료")
            fs = st.mask_verify([str(leak)], ["rrn"])
            self.assertIn(("주석 속 원문", st.FATAL), self.checks(fs), sub)
            self.assertNotIn(FAKE_RRN, json.dumps([f.message for f in fs], ensure_ascii=False))
            self.assertEqual(self.checks(st.mask_verify([str(ok)], ["rrn"]), st.FATAL), [], sub)
        # /RC(XHTML)에 엔티티·태그로 쪼갠 번호도 잡아야 함(Antigravity 12/7 잔존 경미)
        from pypdf.generic import TextStringObject
        rc = self.out("ann_rc.pdf")
        w = PdfWriter(clone_from=str(self.pdf_masked))
        w.add_annotation(0, DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/FreeText"),
            NameObject("/Rect"): ArrayObject([FloatObject(v) for v in (10, 10, 30, 30)]),
            NameObject("/RC"): TextStringObject("<body><p>&#57;00101-<span>1234567</span></p></body>")}))
        with open(rc, "wb") as fh:
            w.write(fh)
        self.assertIn(("주석 속 원문", st.FATAL), self.checks(st.mask_verify([str(rc)], ["rrn"])))

    def test_ptb02_attachment_indirect_and_bytes(self):
        leak, ok = self.out("att_leak.pdf"), self.out("att_ok.pdf")
        for dst, body in ((leak, f"이름 홍길동 주민 {FAKE_RRN}"), (ok, "가상 첨부 메모")):
            w = PdfWriter(clone_from=str(self.pdf_masked))
            w.add_attachment("memo.txt", body.encode("utf-8"))
            names = w._root_object["/Names"]                     # /Names 자체를 간접 객체로(Antigravity 지적 형태)
            if not isinstance(w._root_object.raw_get("/Names"), IndirectObject):
                w._root_object[NameObject("/Names")] = w._add_object(names)
            with open(dst, "wb") as fh:
                w.write(fh)
        root = PdfReader(str(leak)).trailer["/Root"]
        self.assertIsInstance(root.raw_get("/Names"), IndirectObject)
        fs = st.mask_verify([str(leak)], ["rrn"])
        self.assertIn(("첨부 파일", st.WARN), self.checks(fs))
        self.assertIn(("첨부 속 원문", st.FATAL), self.checks(fs))
        fs = st.mask_verify([str(ok)], ["rrn"])
        self.assertIn(("첨부 파일", st.WARN), self.checks(fs))
        self.assertEqual(self.checks(fs, st.FATAL), [])

    def test_ptb02_previous_revision_text(self):
        p = self.out("rev_leak.pdf")
        p.write_bytes(self.pdf_rrn.read_bytes())             # 1판: 원문
        w = PdfWriter(str(p), incremental=True)               # 2판: 본문을 가린 내용으로 교체(증분 저장)
        masked = PdfReader(str(self.pdf_masked))
        for i, page in enumerate(w.pages):
            page.replace_contents(masked.pages[i].get_contents()) if i < len(masked.pages) else None
        with open(p, "ab") as fh:
            w.write(fh)
        self.assertNotIn("1234567", PdfReader(str(p)).pages[-1].extract_text())   # 현재 판은 가려짐
        fs = st.mask_verify([str(p)], ["rrn"])
        self.assertIn(("수정 이력", st.WARN), self.checks(fs))
        self.assertIn(("이전 판 원문", st.FATAL), self.checks(fs))

    def test_ptb03_output_inside_input_folder_refused(self):
        inside = self.src / "sub"
        for call in (lambda: st.compress(str(self.pdf_rrn), str(self.src / "c_new.pdf")),
                     lambda: st.compress(str(self.pdf_rrn), str(inside / "c_new.pdf")),
                     lambda: st.merge(str(self.src / "m_new.pdf"), [str(self.pdf_a)]),
                     lambda: st.split(str(self.pdf3), "1", str(self.src)),
                     lambda: st.split(str(self.pdf3), "1", str(inside))):
            with self.assertRaises(st.ToolError) as cm:
                call()
            self.assertIn("입력 파일 폴더", str(cm.exception))
        self.assertFalse(inside.exists())   # 하위 폴더도 만들지 않음 (tearDown이 원본 폴더 무변경 확인)

    def test_image_metadata(self):
        p = self.out("photo.png")
        from PIL import PngImagePlugin
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", f"주민 {FAKE_RRN}")
        Image.new("RGB", (40, 40), "white").save(p, pnginfo=info)
        j = self.out("photo.jpg")
        im = Image.new("RGB", (40, 40), "white")
        ex = im.getexif()
        ex[0x013B] = "Hong"
        im.save(j, exif=ex)
        fs = st.mask_verify([str(p), str(j)], ["rrn"])
        self.assertIn(("속성 속 원문", st.FATAL), self.checks(fs))
        self.assertIn(("사진 속성(EXIF)", st.WARN), self.checks(fs))

    def test_xmp_metadata(self):
        leak, clean = self.out("xmp_leak.pdf"), self.out("xmp_clean.pdf")
        with_xmp(self.pdf_masked, leak, f"주민 {FAKE_RRN}", history=True)
        with_xmp(self.pdf_masked, clean, "가상 키워드")
        fs = st.mask_verify([str(leak)], ["rrn"])
        self.assertIn(("XMP 속 원문", st.FATAL), self.checks(fs))
        self.assertIn(("XMP 편집 이력", st.WARN), self.checks(fs))
        self.assertNotIn(FAKE_RRN, json.dumps([f.message for f in fs], ensure_ascii=False))
        fs = st.mask_verify([str(clean)], ["rrn"])
        self.assertEqual(self.checks(fs, st.FATAL), [])
        self.assertIn(("XMP", st.INFO), self.checks(fs))          # 작성자 항목 안내

    def test_form_field_values(self):
        leak, ok = self.out("form_leak.pdf"), self.out("form_ok.pdf")
        with_fields(self.pdf_masked, leak, FAKE_RRN)
        with_fields(self.pdf_masked, ok, "900101-1******")
        self.assertIn(("양식 필드 속 원문", st.FATAL), self.checks(st.mask_verify([str(leak)], ["rrn"])))
        fs = st.mask_verify([str(ok)], ["rrn"])
        self.assertEqual(self.checks(fs, st.FATAL), [])
        self.assertIn(("양식 필드", st.INFO), self.checks(fs))

    def test_signed_pdf_excluded_from_conversion(self):
        signed = self.out("signed.pdf")
        with_fields(self.pdf_masked, signed, "가상", signed=True)
        self.assertTrue(st.signature_info(PdfReader(str(signed))))
        self.assertEqual(st.signature_info(PdfReader(str(self.pdf_masked))), [])
        for call in (lambda: st.merge(str(self.out("m.pdf")), [str(self.pdf_a), str(signed)]),
                     lambda: st.split(str(signed), "1", str(self.out("").parent)),
                     lambda: st.compress(str(signed), str(self.out("c.pdf")))):
            with self.assertRaises(st.ToolError) as cm:
                call()
            self.assertIn("전자서명", str(cm.exception))
        self.assertFalse(self.out("m.pdf").exists() or self.out("c.pdf").exists())
        self.assertIn(("전자서명", st.INFO), self.checks(st.mask_verify([str(signed)], ["rrn"])))  # 검증은 가능

    def test_broken_files_do_not_stop_run(self):
        b = self.out("broken.bmp")
        b.write_bytes(b"BM" + b"\0" * 60)
        p = self.out("broken.pdf")
        p.write_bytes(b"%PDF-1.4 garbage")
        fs = st.mask_verify([str(b), str(p), str(self.pdf_rrn)], ["rrn"])
        self.assertEqual(sum(f.check == "열 수 없음" for f in fs), 2)
        self.assertIn(("원문 잔존", st.FATAL), self.checks(fs))       # 뒤 파일도 끝까지 검사

    def test_phone_target_and_custom_pattern(self):
        p = self.out("t.txt")
        p.write_text("연락처 010-1234-5678 / 사번 A-9999", encoding="utf-8")
        self.assertEqual(self.checks(st.mask_verify([str(p)], ["rrn"]), st.FATAL), [])
        self.assertTrue(self.checks(st.mask_verify([str(p)], ["phone"]), st.FATAL))
        self.assertTrue(self.checks(st.mask_verify([str(p)], ["rrn"], [r"A-\d{4}"]), st.FATAL))
        with self.assertRaises(st.ToolError):
            st.mask_verify([str(p)], ["passport"])

    # ── 파일명 정규화 ──
    def make_submission(self) -> Path:
        d = self.out("").parent / "제출"
        d.mkdir()
        nfd = unicodedata.normalize("NFD", "자기소개서_최종(1).pdf")
        (d / nfd).write_bytes(self.pdf_a.read_bytes())
        (d / "응시원서 수정본.hwpx").write_bytes(b"PK")
        (d / "졸업증명서.pdf").write_bytes(self.pdf_a.read_bytes())
        (d / "메모.txt").write_text("개인 메모", encoding="utf-8")
        return d

    def test_rename_plan_and_copy(self):
        d = self.make_submission()
        before = tree_digest(d)
        plan = st.rename_plan(str(d), RULES, person="홍길동")
        to = {p["to"] for p in plan if p["to"]}
        self.assertEqual(to, {"01_응시원서_홍길동.hwpx", "02_자기소개서_홍길동.pdf", "03_졸업증명서_홍길동.pdf"})
        self.assertTrue(any(p["to"] is None and p["from"] == "메모.txt" for p in plan))
        label = next(p["version_label"] for p in plan if p["doc"] == "자기소개서")
        self.assertIn("최종", label)
        dest = self.out("").parent / "정리본"
        outs = st.apply_copy(str(d), plan, str(dest))
        self.assertEqual(len(outs), 3)
        self.assertEqual(tree_digest(d), before)                       # 원본 이름·내용·시각 그대로
        with self.assertRaises(st.ToolError):
            st.apply_copy(str(d), plan, str(dest))                     # 두 번째는 덮어쓰기 거부
        with self.assertRaises(st.ToolError):
            st.apply_copy(str(d), plan, str(d / "sub"))                 # 원본 폴더 안 금지

    def test_clean_part(self):
        self.assertEqual(st.clean_part(' 자기 소개서:*?"<>| '), "자기_소개서")
        self.assertEqual(st.clean_part(unicodedata.normalize("NFD", "홍길동")), "홍길동")

    # ── 제출 서류 목록·누락 ──
    def test_checklist_missing_and_presubmit(self):
        good = mk.build("good", mk.GOOD)
        c = st.checklist(str(good), RULES, with_presubmit=True)
        self.assertEqual(c["missing"], [])
        self.assertEqual(c["presubmit"]["fatal"], 0)
        bad = mk.build("bad", mk.BAD)
        c = st.checklist(str(bad), RULES)
        self.assertIn("경력증명서", c["missing"])
        status = {r["doc"]: r["status"] for r in c["rows"]}
        self.assertEqual(status["가산점 증빙"], "해당 시 제출")
        md = st.checklist_md(c)
        self.assertIn("**누락**", md)

    def test_checklist_version_duplicates(self):
        d = self.out("").parent / "dup"
        d.mkdir()
        for n in ("02_자기소개서.pdf", "02_자기소개서_v2.pdf"):
            (d / n).write_bytes(self.pdf_a.read_bytes())
        c = st.checklist(str(d), RULES)
        row = next(r for r in c["rows"] if r["doc"] == "자기소개서")
        self.assertEqual(row["status"], "버전 중복 의심")

    def test_cli_exit_codes_and_md_guard(self):
        bad = mk.build("bad", mk.BAD)
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            self.assertEqual(st.main(["checklist", str(bad), "--rules", str(ROOT / "rules/virtual_test.json")]), 1)
            self.assertEqual(st.main(["checklist", str(bad), "--rules", str(ROOT / "rules/virtual_test.json"),
                                      "--md", str(bad / "report.md")]), 2)
            self.assertEqual(st.main(["mask-verify", str(self.pdf_masked)]), 0)
            self.assertEqual(st.main(["mask-verify", str(self.pdf_rrn)]), 1)
        self.assertFalse((bad / "report.md").exists())

    def test_no_destructive_calls_in_source(self):
        src = (ROOT / "submit_tools.py").read_text(encoding="utf-8")
        for bad in ("os.remove", "unlink(", "rmtree", "os.rename", ".rename(", "replace(src", "shutil.move"):
            self.assertNotIn(bad, src)


if __name__ == "__main__":
    unittest.main()
