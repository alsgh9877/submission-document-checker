"""Indirect blind-hiring hint detector (FORGE-1222, new work).

Rule-first, offline by default. The optional AI adapter is disabled unless
explicitly enabled with consent, and only ever receives redacted text.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import asdict, dataclass

REGIONS = [
    "서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원",
    "충북", "충남", "전북", "전남", "경북", "경남", "제주", "수원", "성남", "고양",
    "용인", "창원", "청주", "전주", "천안", "포항", "제주특별자치도",
]
ORIGIN_CUES = [
    "고향", "출신", "태어나", "자랐", "자라온", "어린 시절", "어릴 때", "학창 시절",
    "통학", "사투리", "방언", "우리 동네", "동네에서", "집 앞", "학교 앞",
]
SCHOOL_CUES = [
    "교복", "교문", "운동장", "급식", "수학여행", "졸업식", "입학식", "동아리방",
    "학교 축제", "담임", "반 친구", "학교 도서관", "강의실", "캠퍼스", "학과방",
    "연구실", "지도교수", "선배들과", "후배들과",
]
PERSONAL_CONTEXT = [
    "저는", "제가", "나는", "내가", "어릴", "자랐", "다녔", "졸업", "통학", "기억",
    "추억", "살았", "지냈", "보냈",
]
WORK_CONTEXT = [
    "업무", "조사", "연구 대상", "현장", "기관", "프로젝트", "봉사", "인턴", "근무",
    "담당", "수행", "분석", "발굴", "전시", "교육 프로그램",
]

PHONE = re.compile(r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
RRN = re.compile(r"\b\d{6}[-\s]?[1-4]\d{6}\b")
LONG_NUMBER = re.compile(r"\b\d{8,}\b")
NAME_LABEL = re.compile(r"(성명|이름|지원자)\s*[:：]?\s*[가-힣]{2,4}")


@dataclass
class Finding:
    sentence: str
    category: str  # origin | school | both
    score: int
    reasons: list[str]
    rewrite: str


def redact(text: str) -> str:
    """Mask direct identifiers before any optional AI call."""
    text = EMAIL.sub("[이메일 가림]", text)
    text = PHONE.sub("[전화번호 가림]", text)
    text = RRN.sub("[주민번호 가림]", text)
    text = NAME_LABEL.sub(r"\1 [이름 가림]", text)
    text = LONG_NUMBER.sub("[번호 가림]", text)
    return text


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _rewrite(sentence: str, category: str) -> str:
    if category == "school":
        return "학교를 특정할 수 있는 장면은 빼고, 그 경험에서 익힌 역량과 행동만 남겨 다시 써보세요."
    if category == "origin":
        return "지역·성장 배경을 특정할 수 있는 표현은 빼고, 경험의 내용과 배운 점만 남겨 다시 써보세요."
    return "출신지와 학교를 함께 추정할 수 있는 표현은 빼고, 역량과 행동 중심으로 다시 써보세요."


def check_sentence(sentence: str) -> Finding | None:
    s = sentence
    reasons: list[str] = []
    score = 0
    origin = False
    school = False

    regions = [r for r in REGIONS if r in s]
    origin_cues = [c for c in ORIGIN_CUES if c in s]
    school_cues = [c for c in SCHOOL_CUES if c in s]
    personal = any(c in s for c in PERSONAL_CONTEXT)
    work = any(c in s for c in WORK_CONTEXT)

    if origin_cues:
        origin = True
        score += 2
        reasons.append(f"성장·출신 단서 표현: {', '.join(origin_cues)}")
    if regions and personal:
        origin = True
        score += 2
        reasons.append(f"지역명과 개인적 맥락이 함께 등장: {', '.join(regions)}")
    if school_cues and personal:
        school = True
        score += 2
        reasons.append(f"학교 생활을 특정할 수 있는 장면: {', '.join(school_cues)}")
    if re.search(r"(초등학교|중학교|고등학교|대학교|대학원).{0,12}(졸업|다녔|입학|재학)", s):
        school = True
        score += 2
        reasons.append("학교 단계와 재학·졸업 맥락이 함께 등장")
    if regions and school_cues:
        school = True
        origin = True
        score += 1
        reasons.append("지역명과 학교 장면이 함께 있어 학교를 좁혀 추정할 수 있음")

    # Work/research context lowers, but does not erase, a personal hint.
    if work and not origin_cues and not school_cues:
        score -= 2
    elif work:
        score -= 1
        if score > 0:
            reasons.append("업무 맥락이 있어도 개인 단서가 남아 있어 확인 필요")

    if score < 2 or not (origin or school):
        return None
    category = "both" if origin and school else ("origin" if origin else "school")
    return Finding(s, category, score, reasons, _rewrite(s, category))


def check_text(text: str) -> list[dict]:
    out = []
    for sentence in split_sentences(text):
        finding = check_sentence(sentence)
        if finding:
            out.append(asdict(finding))
    return out


AI_QUERY = ("A Korean blind-hiring cover-letter sentence that indirectly reveals the writer's "
            "hometown, region, or school without naming it directly")


class AIAdapter:
    """Optional AI second pass. Default OFF; consent + env config required."""

    def __init__(self) -> None:
        self.enabled = os.environ.get("BLIND_HINT_AI_ENABLED") == "1"
        self.endpoint = os.environ.get("BLIND_HINT_AI_ENDPOINT", "")
        self.model = os.environ.get("BLIND_HINT_AI_MODEL", "")
        self.api_key = os.environ.get("BLIND_HINT_AI_API_KEY", "")

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "model": self.model or "미설정",
            "endpoint_host": re.sub(r"^https?://([^/]+).*$", r"\1", self.endpoint) if self.endpoint else "미설정",
            "sends": "이름·전화·이메일·번호를 가린 문장만 전송" if self.enabled else "전송 없음 (기본 꺼짐)",
        }

    def review(self, text: str, *, consent: bool) -> dict:
        if not self.enabled:
            return {"ran": False, "reason": "AI 기능이 꺼져 있음"}
        if not consent:
            return {"ran": False, "reason": "사용자 동의 없음"}
        if not (self.endpoint and self.model and self.api_key):
            return {"ran": False, "reason": "무료 API 설정이 없음"}
        sentences = split_sentences(redact(text))
        if not sentences:
            return {"ran": False, "reason": "점검할 문장이 없음"}
        # Rerank API: score each redacted sentence against the hint description.
        body = json.dumps({"model": self.model, "query": AI_QUERY, "documents": sentences}).encode()
        req = urllib.request.Request(
            self.endpoint, data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - user-configured endpoint
                rows = json.loads(resp.read().decode())["data"]
            ranked = [{"sentence": sentences[r["index"]], "score": round(r["relevance_score"], 4)} for r in rows]
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            return {"ran": False, "reason": f"AI 호출 실패 ({type(exc).__name__})"}
        ranked.sort(key=lambda r: -r["score"])
        return {"ran": True, "model": self.model, "ranked": ranked}
