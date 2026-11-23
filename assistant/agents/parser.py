"""질의 이해 (설계서 5.1 ①): 의도 분류 + 시공간 개체 추출.

예) "내일 06~09시 청주기지 훈련비행 가능한가?"
  → 의도 {impact}, 지점 [청주], 시각 내일 06:00~09:00 KST, 임무 훈련비행
초안은 규칙 기반. 운영 시 LLM 의 구조화 출력(도구 호출)으로 교체하되 결과 형식(ParsedQuery)은 유지한다.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from django.utils import timezone

from core.models import Branch, Station

INTENT_KEYWORDS = {
    "impact": ["가능", "영향", "판정", "통제", "할 수 있", "괜찮", "제한", "불가"],
    "report": ["브리핑", "보고서", "초안", "보고 자료"],
    "document": ["규정", "교범", "지침", "사례", "절차", "근거 자료", "찾아", "기준이 뭐", "기준은"],
    "imagery": ["레이더", "레이다", "위성", "강수역", "뇌우", "구름", "에코"],
    "forecast": ["예보", "내일", "모레", "전망", "예상", "될까", "올까", "오후", "저녁", "밤"],
    "observation": ["현재", "지금", "실황", "관측", "어때", "몇"],
}
DAY_WORDS = {"모레": 2, "내일": 1, "오늘": 0}
PART_OF_DAY = {"새벽": (3, 6), "아침": (6, 9), "오전": (6, 12), "낮": (11, 15), "오후": (12, 18),
               "저녁": (18, 21), "밤": (21, 24), "야간": (18, 30)}
ALL_BASES = ["전 기지", "전체 기지", "모든 기지", "전 비행단", "전국 기지"]


@dataclass
class ParsedQuery:
    text: str
    intents: list = field(default_factory=list)
    stations: list = field(default_factory=list)
    start: datetime = None
    end: datetime = None
    time_label: str = ""
    mission: object = None
    explicit_time: bool = False

    def describe(self):
        return {
            "intents": self.intents, "stations": [s.name for s in self.stations],
            "time": self.time_label, "mission": str(self.mission) if self.mission else None,
        }


def match_stations(text):
    if any(w in text for w in ALL_BASES):
        return list(Station.objects.filter(branch=Branch.AF, is_airbase=True))
    found = []
    upper = text.upper()
    for s in Station.objects.all():
        for name in s.names:
            if (name.isascii() and re.search(rf"\b{re.escape(name.upper())}\b", upper)) or (not name.isascii() and name in text):
                found.append((text.find(name) if name in text else upper.find(name.upper()), s))
                break
    return [s for _, s in sorted(found, key=lambda x: x[0])]


def match_mission(text):
    from operations.models import MissionProfile

    for m in MissionProfile.objects.all():
        if any(k and k in text for k in m.keyword_list):
            return m
    return None


def parse_time(text, now=None):
    """(start, end, label, explicit) — 모두 aware datetime(KST 기준 계산)."""
    now = timezone.localtime(now or timezone.now())
    offset = next((v for k, v in DAY_WORDS.items() if k in text), None)
    day = (now + timedelta(days=offset or 0)).date()
    tz = now.tzinfo

    def at(d, h):
        return datetime.combine(d, time(0), tzinfo=tz) + timedelta(hours=h)

    m = re.search(r"(\d{1,2})\s*시?\s*[~\-–]\s*(\d{1,2})\s*시", text)
    if m:
        h1, h2 = int(m.group(1)), int(m.group(2))
        if h2 <= h1:
            h2 += 24
        return at(day, h1), at(day, h2), f"{day:%m/%d} {h1:02d}~{h2 % 24:02d}시", True
    for word, (h1, h2) in PART_OF_DAY.items():
        if word in text:
            return at(day, h1), at(day, h2), f"{day:%m/%d} {word}({h1:02d}~{h2 % 24:02d}시)", True
    m = re.search(r"(\d{1,2})\s*시", text)
    if m:
        h = int(m.group(1))
        return at(day, h), at(day, h + 1), f"{day:%m/%d} {h:02d}시", True
    if offset:
        return at(day, 0), at(day, 24), f"{day:%m/%d} 하루", True
    return now, now + timedelta(hours=6), "현재~6시간 후", False


def parse(text):
    pq = ParsedQuery(text=text.strip())
    for intent, words in INTENT_KEYWORDS.items():
        if any(w in pq.text for w in words):
            pq.intents.append(intent)
    pq.mission = match_mission(pq.text)
    if pq.mission and "impact" not in pq.intents:
        pq.intents.insert(0, "impact")
    pq.stations = match_stations(pq.text)
    pq.start, pq.end, pq.time_label, pq.explicit_time = parse_time(pq.text)
    if pq.explicit_time and pq.start > timezone.now() + timedelta(hours=1) and "forecast" not in pq.intents \
            and "impact" not in pq.intents and "report" not in pq.intents:
        pq.intents.append("forecast")
    return pq
