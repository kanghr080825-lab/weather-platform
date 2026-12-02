"""작전영향 평가 규칙 엔진 (FR-04, 설계서 6.1 작전영향 평가 에이전트).

수치는 정형 DB(관측·수치예보)에서 '조회'한 값만 사용하고, 임계값 테이블과 비교해
가능(GO) / 제한(LIMITED) / 불가(NOGO) 를 판정한다. LLM 은 판정에 관여하지 않는다.
"""
import math
from dataclasses import dataclass, field
from datetime import timedelta

from django.utils import timezone

from .models import Direction, Threshold, Variable

GO, LIMITED, NOGO, UNKNOWN = "GO", "LIMITED", "NOGO", "UNKNOWN"
LABEL = {GO: "가능", LIMITED: "제한", NOGO: "불가", UNKNOWN: "판단불가"}
RANK = {GO: 0, UNKNOWN: 1, LIMITED: 2, NOGO: 3}


def crosswind(wind_dir, wind_speed, runway_headings):
    """활주로 중 측풍이 가장 작은 값(kt). 활주로 정보가 없으면 None."""
    if wind_dir is None or wind_speed is None or not runway_headings:
        return None
    return round(min(abs(wind_speed * math.sin(math.radians(wind_dir - h))) for h in runway_headings), 1)


@dataclass
class Item:
    variable: str
    label: str
    value: float | None
    grade: str
    limited_value: float
    nogo_value: float
    direction: str
    reference: str = ""

    @property
    def grade_label(self):
        return LABEL[self.grade]

    def reason(self):
        if self.value is None:
            return f"{self.label} 자료 없음"
        op = "<" if self.direction == Direction.BELOW else ">"
        limit = self.nogo_value if self.grade == NOGO else self.limited_value
        return f"{self.label} {self.value:g} ({op}{limit:g} {LABEL[self.grade]})"


@dataclass
class Result:
    grade: str
    items: list = field(default_factory=list)

    @property
    def grade_label(self):
        return LABEL[self.grade]

    @property
    def reasons(self):
        bad = [i for i in self.items if i.grade in (LIMITED, NOGO, UNKNOWN)]
        return [i.reason() for i in sorted(bad, key=lambda i: -RANK[i.grade])]


def sorted_reasons(rows):
    """여러 시간대 사유를 중복 제거 후 '불가' 사유부터 정렬."""
    seen = {}
    for row in rows:
        for item in row["result"].items:
            if item.grade in (LIMITED, NOGO, UNKNOWN):
                seen.setdefault(item.reason(), RANK[item.grade])
    return [r for r, _ in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))]


def thresholds_for(mission, station):
    """공통 기준에 기지별 기준을 덮어쓴다."""
    merged = {t.variable: t for t in Threshold.objects.filter(mission=mission, station__isnull=True)}
    if station is not None:
        merged.update({t.variable: t for t in Threshold.objects.filter(mission=mission, station=station)})
    return list(merged.values())


def grade_value(value, t):
    if value is None:
        return UNKNOWN
    if t.direction == Direction.BELOW:
        return NOGO if value < t.nogo_value else LIMITED if value < t.limited_value else GO
    return NOGO if value > t.nogo_value else LIMITED if value > t.limited_value else GO


def evaluate(values, thresholds, runway_headings=()):
    values = dict(values)
    if "crosswind_kt" not in values:
        values["crosswind_kt"] = crosswind(values.get("wind_dir"), values.get("wind_speed_kt"), runway_headings)
    labels = dict(Variable.choices)
    items = []
    for t in thresholds:
        v = values.get(t.variable)
        if t.variable == "gust_kt" and v is None:
            v = values.get("wind_speed_kt")  # 돌풍 미보고 시 평균풍속으로 대체
        items.append(Item(t.variable, labels[t.variable].split("(")[0], v, grade_value(v, t),
                          t.limited_value, t.nogo_value, t.direction, t.reference))
    known = [i.grade for i in items if i.grade != UNKNOWN]
    if not items:
        grade = UNKNOWN
    elif known:
        grade = max(known, key=RANK.get)
        if grade == GO and len(known) < len(items):
            grade = UNKNOWN  # 일부 자료 결측이면 '가능'으로 단정하지 않는다
    else:
        grade = UNKNOWN
    return Result(grade, items)


def assess_period(station, mission, start, end):
    """기간 내 시간대별 판정. 현재 시각이 포함되면 최신 관측을 첫 행으로 쓴다."""
    from forecasts.models import forecast_series
    from observations.models import latest_observations

    thresholds = thresholds_for(mission, station)
    rows = []
    now = timezone.now()
    if start <= now + timedelta(minutes=30):
        ob = latest_observations([station]).get(station.id)
        if ob:
            rows.append({"time": ob.obs_time, "source": f"관측({ob.source})", "values": ob.as_values(),
                         "result": evaluate(ob.as_values(), thresholds, station.runway_headings),
                         "qc_flag": ob.qc_flag})
    for p in forecast_series(station, max(start, now), end):
        rows.append({"time": p.valid_time, "source": f"예보({p.model} {timezone.localtime(p.issue_time):%d일 %H시})",
                     "values": p.as_values(), "result": evaluate(p.as_values(), thresholds, station.runway_headings),
                     "qc_flag": "pass"})
    return rows


def summarize(rows):
    if not rows:
        return UNKNOWN
    return max((r["result"].grade for r in rows), key=RANK.get)
