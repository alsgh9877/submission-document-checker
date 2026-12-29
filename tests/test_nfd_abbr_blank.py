"""파일명 자모 분리(NFD), 학교 약칭, 빈 연락처 회귀 테스트. 모든 자료는 가상이다."""
import io
import sys
import tempfile
import unicodedata
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import datetime as dt  # noqa: E402
import presubmit_check as pc  # noqa: E402

NFD = unicodedata.normalize("NFD", "01_응시원서.pdf")
CONTACT = {"required_items": [
    {"name": "성명", "keywords": ["성명"]},
    {"name": "연락처", "keywords": ["연락처", "휴대전화"]},
]}


def table(rows):
    """셀마다 문단 하나인 가상 HWPX 표를 만들어 추출한다."""
    xml = '<tbl xmlns="urn:test">' + "".join(
        "<tr>" + "".join(f"<tc><p><run><t>{v}</t></run></p></tc>" for v in row) + "</tr>" for row in rows) + "</tbl>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Contents/section0.xml", xml)
    return pc.extract_hwpx(buf)


def required(text, rules=CONTACT, item="연락처"):
    rep = pc.Report()
    pc.check_required({"01_응시원서.hwpx": text}, rules, rep)
    return [(f.level, f.message) for f in rep.findings if f"'{item}'" in f.message]


def blind(text, **extra):
    rep = pc.Report()
    pc.check_blind({"자기소개서.txt": text}, {"blind": {"words": [], **extra}}, rep)
    return [(f.level, f.message) for f in rep.findings]


class NfdNameTest(unittest.TestCase):
    def test_nfd_name_matches_nfc_pattern(self):
        self.assertNotEqual("01_응시원서.pdf", NFD)
        self.assertTrue(pc.match_any(NFD, ["*응시원서*"]))
        self.assertTrue(pc.match_any("하위/" + NFD, ["*응시원서*"]))

    def test_nfc_name_matches_nfd_pattern(self):
        self.assertTrue(pc.match_any("01_응시원서.pdf", [unicodedata.normalize("NFD", "*응시원서*")]))

    def test_other_names_still_do_not_match(self):
        self.assertFalse(pc.match_any(NFD, ["*자기소개서*"]))

    def test_nfd_attachment_on_disk_is_found(self):
        rules = {"attachments": [{"name": "응시원서", "patterns": ["*응시원서*"]}],
                 "required_items": [{"name": "연락처", "files": ["*응시원서*"], "keywords": ["연락처"]}]}
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / unicodedata.normalize("NFD", "01_응시원서.txt")).write_text("성명 : 홍길동", encoding="utf-8")
            rep = pc.run([td], rules, dt.date(2026, 12, 15), use_ocr=False)
        self.assertEqual([], [f for f in rep.findings if f.category == "증빙 첨부"])
        self.assertEqual(1, sum(f.category == "필수 항목" for f in rep.findings))  # 파일별 규칙도 적용된다


class SchoolAbbreviationTest(unittest.TestCase):
    def test_known_abbreviations_are_fatal(self):
        for text in ["서울시립대에서 공부했습니다.", "서울시립대 사학과", "저는 부산대를 졸업했습니다.", "서울대, 경기대",
                     "이화여대 박물관", "명지대", "상지대의 수업"]:
            with self.subTest(text):
                hits = blind(text)
                self.assertTrue(hits)
                self.assertTrue(all(lv == pc.FATAL and "학교 약칭" in m for lv, m in hits), hits)

    def test_unlisted_abbreviations_need_a_person(self):
        for text in ["가상대 사학과를 졸업", "없는이름대 고고학과 졸업"]:
            with self.subTest(text):
                self.assertEqual([pc.WARN], [lv for lv, _ in blind(text)])

    def test_non_school_names_from_rules_need_a_person(self):
        import json
        for rule_file in ("virtual_test.json", "example_forms.json"):
            names = json.loads((ROOT / "rules" / rule_file).read_text(encoding="utf-8"))["blind"]["non_school_names"]
            for text in ["시민대학 강사", "노인대학에서 강의", "평생대학 수료", "가상시민대학 강사"]:
                with self.subTest((rule_file, text)):
                    hits = blind(text, non_school_names=names)
                    self.assertEqual([pc.WARN], [lv for lv, _ in hits])
                    self.assertIn("확인 필요", hits[0][1])
            for text in ["가상대학교", "서울시립대", "가상대학교시민대학", "서울대시민대학", "시민대학교", "가상평생대학원", "가상대학"]:
                with self.subTest((rule_file, text)):
                    self.assertEqual([pc.FATAL], [lv for lv, _ in blind(text, non_school_names=names)])

    def test_non_school_names_are_fatal_without_the_rule(self):
        self.assertEqual([pc.FATAL], [lv for lv, _ in blind("시민대학 강사")])

    def test_each_abbreviation_is_reported_once(self):
        self.assertEqual(2, len(blind("서울대, 경기대")))
        self.assertEqual(1, len(blind("서울시립대 사학과 졸업")))

    def test_common_words_are_not_warned(self):
        for word in ["기대", "시대", "세대", "현대", "확대", "청동기시대", "조선시대", "신라시대", "고대", "근대", "연대", "절대 연대",
                     "방사성탄소연대", "상대", "반대", "무대", "토대", "최대", "증대", "우대", "후대", "당대", "일대", "부산 일대",
                     "구릉지대", "해안지대", "봉수대", "첨성대", "전망대", "공감대", "유대", "군부대", "해병대", "신라대", "가야대",
                     "젊은세대", "규모확대", "서울대공원", "서울대교구", "한강대교", "부산대교", "세종대로", "영남대로", "이십대", "근무 교대"]:
            for text in (word, f"{word}의 유적", f"{word}에 관한 연구", f"{word}를", f"{word} 전공", f"{word} 졸업 논문"):
                if word in {"신라대", "가야대", "이십대"} and "졸업" in text:
                    continue  # 학적 표현이 바로 붙으면 학교일 수 있어 알린다
                with self.subTest(text):
                    self.assertEqual([], blind(text))

    def test_full_school_name_stays_fatal_and_is_not_doubled(self):
        self.assertEqual([pc.FATAL], [lv for lv, _ in blind("서울시립대학교 사학과")])

    def test_allow_words_and_switch(self):
        self.assertEqual([], blind("서울시립대 박물관", allow_words=["서울시립대"]))
        self.assertEqual([], blind("서울시립대 박물관", detect_school_names=False))


class BlankContactTest(unittest.TestCase):
    def assertStatus(self, expected, text):
        hits = required(text)
        want = {"blank": [(pc.FATAL, "공란")], "unknown": [(pc.WARN, "직접 확인")], "filled": []}[expected]
        self.assertEqual([lv for lv, _ in want], [lv for lv, _ in hits], (text, hits))
        for (_, needle), (_, msg) in zip(want, hits):
            self.assertIn(needle, msg)

    def test_blank_after_colon(self):
        for text in ["성명 : 홍길동\n연락처:", "연락처 :   \n주소 : 가상시", "연락처：____\n2026년 12월 10일",
                     "연락처 : (      )\n지원자 : 홍길동 (서명)", "연락처:    이메일:", "1. 연락처 :\n2. 주소 : 가상시"]:
            self.assertStatus("blank", text)

    def test_filled(self):
        for text in ["연락처 : 010-0000-0000", "연락처: 010 0000 0000", "연락처:\n010-0000-0000\n주소 : 가상시",
                     "연락처:\n\n  test@example.com", "연락처 : 휴대전화 010-0000-0000", "연락처:\n휴대전화: 010-0000-0000",
                     "연락처: 가상 담당자"]:
            with self.subTest(text):
                self.assertStatus("filled", text)

    def test_ambiguous_is_left_to_a_person(self):
        for text in ["연락처:\n평일 낮에 받을 수 있는 번호", "연락처 : 010-    -    ", "010-0000-0000\n연락처:\n주소 : 가상시"]:
            with self.subTest(text):
                self.assertStatus("unknown", text)

    def test_table_cells(self):
        self.assertStatus("blank", table([["연락처:", ""], ["주소", "가상시"]]))
        self.assertStatus("filled", table([["연락처:", "010-0000-0000"], ["주소", "가상시"]]))
        self.assertStatus("filled", table([["성명", "연락처:"], ["홍길동", "010-0000-0000"]]))
        self.assertStatus("unknown", table([["연락처:", ""], ["010-0000-0000", ""]]))

    def test_table_rules_from_pc_version(self):
        """기존 PC 개선판의 표 판정 사례를 그대로 유지한다."""
        w, f = pc.WARN, pc.FATAL
        cases = [([["성명", "생년월일"]], w), ([["성명", "(인)"]], f), ([["성명", "생년월일"], ["", ""]], f),
                 ([["성명", "생년월일"], ["홍길동", ""]], None), ([["성명", ""], ["홍길동", ""]], w),
                 ([["성명"], [""], ["생년월일"]], f), ([["성명", ""], ["주소", ""]], f), ([["성명", "(서명)"]], f),
                 ([["성명", "( 인 )"], ["홍길동", ""]], None), ([["성명"], ["주소"]], w), ([["성명"]], w),
                 ([["성명", "홍길동 (인)"], ["주소", ""]], None), ([["성명", "생년월일"], ["주소", ""]], w),
                 ([["성명", ""], ["(서명)", ""]], f)]
        rules = {"required_items": [{"name": "성명", "keywords": ["성명"]}]}
        for rows, level in cases:
            with self.subTest(rows):
                self.assertEqual([level] if level else [], [lv for lv, _ in required(table(rows), rules, "성명")])

    def test_question_titles_are_not_treated_as_fields(self):
        rules = {"required_items": [{"name": "문항1", "keywords": ["지원동기"]}]}
        self.assertEqual([], required("지원동기:\n가상의 답변입니다.", rules, "문항1"))


if __name__ == "__main__":
    unittest.main()
