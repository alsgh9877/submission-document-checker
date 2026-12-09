"""가상 문서 회귀 테스트. 실행: python -m unittest discover -s tests -v"""
import datetime as dt
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import presubmit_check as pc  # noqa: E402
import make_virtual_docs as mk  # noqa: E402

RULES = json.loads((ROOT / "rules" / "virtual_test.json").read_text(encoding="utf-8"))
REF = dt.date(2026, 12, 15)


def digest(d: Path):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.iterdir())}


class PresubmitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.good = mk.build("good", mk.GOOD)
        cls.bad = mk.build("bad", mk.BAD)

    def test_good_has_no_fatal(self):
        rep = pc.run([str(self.good)], RULES, REF)
        self.assertEqual([], [(f.category, f.message) for f in rep.fatal])

    def test_bad_detects_every_planted_problem(self):
        before = digest(self.bad)
        rep = pc.run([str(self.bad)], RULES, REF)
        msgs = [(f.category, f.message) for f in rep.fatal]
        cats = {c for c, _ in msgs}
        expected = {"마스킹", "발급일", "블라인드", "서명란", "증빙 첨부", "파일 형식", "필수 항목"}
        self.assertTrue(expected <= cats, f"누락 범주: {expected - cats}")
        joined = " ".join(m for _, m in msgs)
        for needle in ["주민등록번호", "생년월일", "가상대학교", "고향", "아버지", "성명 미기재",
                       "작성일 미기재", "경력증명서", "연락처", "직무역량", "197일"]:
            self.assertIn(needle, joined)
        # 보고서에 주민번호 원문이 찍히지 않아야 한다
        self.assertNotIn("1234567", joined)
        # 입력 파일은 읽기 전용으로 다뤄져야 한다
        self.assertEqual(before, digest(self.bad))

    def test_masked_values_are_not_flagged(self):
        t = {"01_응시원서.txt": "주민등록번호 : 900101-1******\n생년월일 : 19**. **. **"}
        rep = pc.Report()
        pc.check_masking(t, RULES, rep)
        self.assertEqual([], rep.findings)

    def test_multi_form_in_single_file(self):
        """한 HWPX에 서식이 모인 경우: 표 중첩 문단 중복 제거, 자소서 구간만 블라인드, 접수증 제외."""
        hp = mk.HP
        P = lambda s: f'<hp:p><hp:run><hp:t>{s}</hp:t></hp:run></hp:p>'
        table = (f'<hp:p><hp:run><hp:tbl><hp:tr><hp:tc>{P("성명")}{P("홍길동")}</hp:tc>'
                 f'<hp:tc>{P("대 학 교 가상대학교 사학과")}</hp:tc></hp:tr></hp:tbl></hp:run></hp:p>')
        body = "".join([
            P("[서식 1]"), table, P("2026년 12월 11일 응시자 : 홍길동 (서명)"),
            P("접     수     증"), P("2026년    월    일"),
            P("[서식 2]"), P("2026년 12월 11일"), P("응시자   홍길동   (서명 또는 날인)"),
            P("[서식 3]"), P("- 작성 시 학교명, 출생지, 부모직업 등 개인 신상을 파악할 수 있도록 작성하지 말 것"),
            P("고향 공주에서 자라며 유산에 관심을 가졌습니다."),
            P("위의 기재사항은 사실과 다름이 없음을 확인합니다."),
            P("[서식 4]"), P("동의함( O ),  동의하지 않음(   )"),
            P("[서식 7]"), P("해당 □"), P("비해당 ■"),
        ])
        d = mk.OUT / "forms"
        d.mkdir(parents=True, exist_ok=True)
        f = d / "서식_통합.hwpx"
        import zipfile, html  # noqa: E401
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("Contents/section0.xml",
                       f'<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="{hp}">{body}</hs:sec>')
        text = pc.extract_hwpx(f)
        self.assertEqual(1, text.splitlines().count("홍길동"))  # 표 셀 텍스트가 한 번만 나와야 함
        rules = json.loads((ROOT / "rules" / "example_forms.json").read_text(encoding="utf-8"))
        rep = pc.run([str(f)], rules, REF)
        fatal = " | ".join(x.message for x in rep.fatal)
        self.assertIn("고향", fatal)                 # 자소서 본문 위반어는 잡고
        self.assertNotIn("출생지", fatal)            # 작성요령 안내문은 무시
        self.assertNotIn("가상대학교", fatal)        # 응시원서 학력란은 블라인드 대상 아님
        self.assertNotIn("작성일", fatal)            # 접수증 빈 날짜는 제외
        self.assertNotIn("동의 여부", fatal)
        self.assertNotIn("체크리스트", fatal)

    def test_scanned_documents_are_ocred(self):
        """스캔 PDF·이미지: Windows 내장 OCR로 읽어 주민번호·발급일 경과를 잡는다."""
        d = mk.build("scan", mk.SCAN)
        self.assertEqual("", pc.extract_pdf(d / "03_졸업증명서_스캔.pdf").strip())  # 진짜 '글자 없는' PDF
        rep = pc.run([str(d)], RULES, REF)
        fatal = [(f.file, f.message) for f in rep.fatal]
        joined = " | ".join(m for _, m in fatal)
        self.assertIn("주민등록번호", joined)
        self.assertIn("197일", joined)
        self.assertTrue(all("(OCR)" in fn for fn, _ in fatal if fn.endswith(("pdf", "png", "(OCR)"))))
        self.assertTrue(any(f.category == "OCR" and "04_경력증명서_사진.png" == f.file for f in rep.findings))
        # OCR을 끄면 스캔 PDF는 '육안 확인 필요'로만 남는다
        rep2 = pc.run([str(d)], RULES, REF, use_ocr=False)
        self.assertNotIn("주민등록번호", " ".join(f.message for f in rep2.fatal))

    def test_same_name_in_subfolders_and_partial_rrn(self):
        """교차검증 I-03: 하위 폴더 동명 파일이 덮어써지지 않고, 덜 가린 주민번호를 치명으로 잡는다."""
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "sub1").mkdir()
            (base / "sub2").mkdir()
            (base / "sub1" / "doc.txt").write_text("주민번호 900101-1234567 가상대학교", encoding="utf-8")
            (base / "sub2" / "doc.txt").write_text("정상 문서입니다.", encoding="utf-8")
            (base / "partial.txt").write_text("부분 노출 950101-123**** 확인", encoding="utf-8")
            (base / "ok.txt").write_text("정상 마스킹 900101-1****** 확인", encoding="utf-8")
            rules = {"masking": {"birthdate": False}, "blind": {"enabled": True, "files": ["doc.txt"]}}
            rep = pc.run([str(base)], rules, REF, use_ocr=False)
            fatal = [(f.file, f.message) for f in rep.fatal]
            self.assertTrue(any(fn == "sub1/doc.txt" and "주민등록번호" in m for fn, m in fatal), fatal)
            self.assertTrue(any(fn == "sub1/doc.txt" and "가상대학교" in m for fn, m in fatal), fatal)  # basename 패턴도 매칭
            self.assertFalse(any(fn == "sub2/doc.txt" for fn, _ in fatal))
            self.assertTrue(any(fn == "partial.txt" and "일부 노출" in m for fn, m in fatal), fatal)
            self.assertFalse(any(fn == "ok.txt" for fn, _ in fatal))
            msgs = " ".join(m for _, m in fatal)
            self.assertNotIn("950101-123", msgs)    # 보고서에도 가린 형태로만 표시
            self.assertNotIn("900101-1234567", msgs)

    def test_requires_degree_or_career_certificate(self):
        """교차검증 M-02: 학위·경력증명서 누락은 치명."""
        import json
        import tempfile
        rules = json.loads((ROOT / "rules" / "example_forms.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "자기소개서.txt").write_text("정상 문서", encoding="utf-8")
            rep = pc.run([td], rules, REF, use_ocr=False)
            self.assertTrue(any(f.category == "증빙 첨부" for f in rep.fatal))
            (Path(td) / "경력증명서.pdf").write_bytes(b"%PDF-1.4\n%%EOF")
            rep2 = pc.run([td], rules, REF, use_ocr=False)
            self.assertFalse(any(f.category == "증빙 첨부" for f in rep2.fatal))

    def test_cli_exit_codes(self):
        rules = str(ROOT / "rules" / "virtual_test.json")
        self.assertEqual(0, pc.main([str(self.good), "--rules", rules]))
        self.assertEqual(1, pc.main([str(self.bad), "--rules", rules]))
        self.assertEqual(2, pc.main([str(ROOT / "없는폴더"), "--rules", rules]))


if __name__ == "__main__":
    unittest.main()
