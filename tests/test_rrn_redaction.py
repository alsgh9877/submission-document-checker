"""보고서에 주민번호 조각이 남지 않는지 확인한다. 번호와 학교는 모두 가상이다."""
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import presubmit_check as pc  # noqa: E402
import submit_tools as st  # noqa: E402

FRONT, BACK = "900101", "1234567"
RULES = {"blind": {"files": ["*"], "words": ["고향"]}, "signature": {"files": ["*"]},
         "masking": {"birthdate": True, "extra_patterns": [r"\d{7}", r"주민번호.{0,30}"]}}


def leaks(out, back=BACK):
    """뒷자리에서 이어진 2자리 이상, 또는 가림표에 붙은 숫자가 남았는지 본다."""
    parts = {back[i:i + 2] for i in range(len(back) - 1)}
    return sorted(p for p in parts if p in out) + re.findall(r"\*\d", out)


def report(text, name="자기소개서.txt"):
    """명령줄로 실행해 화면 출력과 JSON 파일을 함께 돌려준다."""
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td) / "docs"
        folder.mkdir()
        (folder / name).write_text(text, encoding="utf-8")
        rules, result = Path(td) / "rules.json", Path(td) / "result.json"
        rules.write_text(json.dumps(RULES, ensure_ascii=False), encoding="utf-8")
        screen = io.StringIO()
        with contextlib.redirect_stdout(screen):
            pc.main([str(folder), "--rules", str(rules), "--date", "2026-01-01", "--json", str(result), "--no-ocr"])
        found = json.loads(result.read_text(encoding="utf-8"))
        return screen.getvalue().replace("2026-01-01", ""), " ".join(f["file"] + " " + f["message"] for f in found)


class RrnRedactionTest(unittest.TestCase):
    def assertClean(self, text, **kw):
        for where, out in zip(("화면", "JSON"), report(text, **kw)):
            self.assertEqual([], leaks(out), (where, text, out))
        return out

    def test_number_followed_by_school(self):
        out = self.assertClean(f"주민번호 {FRONT}-{BACK} 가상대학교")
        self.assertIn("가상대학교", out)
        self.assertIn("주민등록번호 뒷자리 노출", out)

    def test_every_cut_position(self):
        """문맥 폭 12자가 번호의 어느 자리에서 잘려도 조각이 남지 않는다."""
        for gap in range(0, 16):
            for text in (f"{FRONT}-{BACK}{' ' * gap} 가상대학교", f"가상대학교 {' ' * gap}{FRONT}-{BACK}",
                         f"{FRONT}-{BACK}{' ' * gap}고향", f"고향{' ' * gap}{FRONT}-{BACK}"):
                with self.subTest(text):
                    self.assertClean(text)

    def test_other_spellings(self):
        for number in (f"{FRONT}{BACK}", f"{FRONT} - {BACK}", f"{FRONT}–{BACK}", f"{FRONT}-\n{BACK}", f"{FRONT}-1234***"):
            with self.subTest(number):
                self.assertClean(f"주민번호 {number} 가상대학교 고향")

    def test_number_with_impossible_date(self):
        for where in report("주민번호 999999-1234567 가상대학교"):
            self.assertEqual([], leaks(where))

    def test_signature_birthdate_and_custom_patterns(self):
        self.assertClean(f"주민번호 {FRONT}-{BACK} 지원자 :      (서명)")
        self.assertClean(f"생년월일 : {FRONT}-{BACK}")
        self.assertClean(f"생년월일 : 1990. 1. 1. {FRONT}-{BACK}")

    def test_number_in_file_name(self):
        self.assertClean("고향", name=f"자기소개서_{FRONT}-{BACK}.txt")

    def test_mask_hit_keeps_no_back_digit(self):
        self.assertEqual("900***********", pc.mask_hit(f"{FRONT}-{BACK}"))
        self.assertEqual("950***********", pc.mask_hit("950101-123****"))
        self.assertEqual(["900***********"], st._hits(f"{FRONT}-{BACK}", st.TARGETS["rrn"]))

    def test_other_values_are_unchanged(self):
        self.assertEqual("010*******000", pc.mask_hit("010-0000-0000"))
        self.assertEqual("2026. 12. 01.", pc.redact_rrn("2026. 12. 01."))
        self.assertEqual("010-0000-0000", pc.redact_rrn("010-0000-0000"))


if __name__ == "__main__":
    unittest.main()
