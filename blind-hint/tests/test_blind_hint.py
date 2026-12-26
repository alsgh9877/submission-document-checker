import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
from blind_hint import AIAdapter, check_sentence, redact  # noqa: E402


class BlindHintTest(unittest.TestCase):
    def test_origin_hint(self):
        self.assertIsNotNone(check_sentence("저는 부산에서 자라며 바다를 보며 컸습니다."))

    def test_school_hint(self):
        self.assertIsNotNone(check_sentence("저는 교복을 입고 학교 축제 준비를 맡았던 기억이 있습니다."))

    def test_work_context_is_not_flagged(self):
        self.assertIsNone(check_sentence("부산 지역 유적 조사 업무를 담당하며 자료를 분석했습니다."))

    def test_redaction(self):
        out = redact("성명: 홍길동 전화 010-1234-5678 메일 a@example.com")
        self.assertNotIn("홍길동", out)
        self.assertNotIn("010-1234-5678", out)
        self.assertNotIn("a@example.com", out)

    def test_ai_default_off(self):
        self.assertFalse(AIAdapter().review("테스트", consent=True)["ran"])


if __name__ == "__main__":
    unittest.main()
