"""일일 기상 브리핑 (5쪽): 칸 자동값(DB 즉시 조회) · 예보관 수정값 병합 · 쪽 배치 · 제출 시 스냅샷.

칸 값 = 예보관이 고친 값(overrides)이 있으면 그 값, 없으면 DB 에서 지금 계산한 자동값.
검토 요청(제출) 때는 칸 값을 snapshot 에 굳혀 두고, 검토 중·승인·배포 후에는 snapshot 을 보여준다.
"""
import html
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.templatetags.static import static
from django.utils import timezone

from climate.models import DailyClimate
from core.dashboard import sky_of
from core.models import Station
from core.opsviz import G_COLOR
from core.viz import MAP_H, MAP_W, base_map_symbol, mx, my
from forecasts.models import forecast_series
from imagery.models import ImageKind
from imagery.services import latest_frames
from observations.detail import astro, dir_name
from operations import impact
from operations.models import MissionProfile

from .models import AirQuality, Airspace, Schedule, WeeklyOutlook

KST = ZoneInfo("Asia/Seoul")
WEEK = "월화수목금토일"
REF_CODE = "K-59"          # 대표 기지 (청주)
DEFAULT_MISSION = "훈련비행"
PAGE_W, PAGE_H = 960, 600  # 쪽 한 장의 논리 크기 (화면에서는 비율에 맞춰 줄인다)
CLS_BY_LABEL = {"가능": "imp-go", "가": "imp-go", "제한": "imp-lim", "불가": "imp-nogo"}  # "가"는 예전 스냅샷용


def fmt_date(d):
    return f"{d:%m. %d.} ({WEEK[d.weekday()]})"


def impact_cls(label):
    return CLS_BY_LABEL.get(label, "imp-unk")


def ref_station():
    return (Station.objects.filter(code=REF_CODE).first()
            or Station.objects.filter(is_airbase=True).order_by("code").first())


def _hm(dt):
    return dt.astimezone(KST).strftime("%H:%M") if dt else "-"


def _windows(now):
    """오늘 = 지금부터 24시간, 내일 = 그 다음 24시간 (수치예보 48시간 범위 안)."""
    t0 = now.replace(minute=0, second=0, microsecond=0)
    return [("오늘", "today", t0, t0 + timedelta(hours=24)),
            ("내일", "tomorrow", t0 + timedelta(hours=24), t0 + timedelta(hours=48))]


def _wind_text(pts):
    if not pts:
        return "자료 없음"
    dirs = [p.wind_dir for p in pts if p.wind_dir is not None]
    spds = [p.wind_speed_kt for p in pts if p.wind_speed_kt is not None]
    gusts = [p.gust_kt for p in pts if p.gust_kt]
    parts = []
    if dirs and spds:
        parts.append(f"{min(dirs):03d}~{max(dirs):03d}° {min(spds):g}~{max(spds):g}kt")
    elif spds:
        parts.append(f"{min(spds):g}~{max(spds):g}kt")
    if gusts:
        parts.append(f"돌풍 {max(gusts):g}kt")
    return " · ".join(parts) or "자료 없음"


def _sky_text(pts):
    codes = sorted({p.sky for p in pts if p.sky})
    return sky_of(*codes)[0] if codes else "자료 없음"


def _precip_text(pts):
    pops = [p.pop for p in pts if p.pop is not None]
    mm = [p.precip_mm for p in pts if p.precip_mm]
    parts = []
    if pops:
        parts.append(f"강수확률 {max(pops)}%")
    if mm:
        parts.append(f"최대 {max(mm):g}mm/h")
    return " · ".join(parts) or "강수 없음"


def _temp_text(pts, normal):
    temps = [p.temperature_c for p in pts if p.temperature_c is not None]
    if not temps:
        return "자료 없음"
    text = f"{max(temps):.0f}/{min(temps):.0f}℃"
    if normal:
        text += f" (평년 {normal[0]:.0f}/{normal[1]:.0f}℃)"
    return text


def normal_range(station, day):
    """평년(1991~2020) 같은 달 ±3일의 평균 최고·최저기온. 자료가 없으면 None."""
    if station is None:
        return None
    rows = DailyClimate.objects.filter(station=station, date__year__lte=2020, date__month=day.month) \
        .values_list("date", "ta_max", "ta_min")
    picks = [(a, b) for d, a, b in rows if abs(d.day - day.day) <= 3 and a is not None and b is not None]
    if not picks:
        return None
    return (sum(a for a, _ in picks) / len(picks), sum(b for _, b in picks) / len(picks))


def _astro_row(station, day):
    if station is None:
        return {k: "-" for k in ("sunrise", "sunset", "moonrise", "moonset", "moonlight")}
    a = astro(station, day)
    m = a["moon"]
    return {"sunrise": _hm(a["sunrise"]), "sunset": _hm(a["sunset"]),
            "moonrise": m.get("rise_t", "-"), "moonset": m.get("set_t", "-"),
            "moonlight": f"{m['illum']}%"}


def _aq_text(rows, field):
    if not rows:
        return "자료 없음"
    return " · ".join(f"{r.region} {getattr(r, field)}" for r in rows)


def _row_weather(rows):
    vals = [r["values"] for r in rows]
    spd = [(v["wind_speed_kt"], v.get("wind_dir")) for v in vals if v.get("wind_speed_kt") is not None]
    vis = [v["visibility_m"] for v in vals if v.get("visibility_m") is not None]
    cig = [v["ceiling_ft"] for v in vals if v.get("ceiling_ft") is not None]
    parts = []
    if spd:
        s, d = max(spd, key=lambda t: t[0])
        parts.append(f"{dir_name(d)} {s:g}kt")
    if vis:
        parts.append(f"시정 {min(vis) / 1000:g}km")
    if cig:
        parts.append(f"운고 {min(cig):,.0f}ft")
    return " · ".join(parts) or "자료 없음"


def schedule_rows(day):
    """그날 임무 일정과 기지별 기상 영향 판정 (operations.impact 규칙 엔진)."""
    default_mission = MissionProfile.objects.filter(name=DEFAULT_MISSION).first() or MissionProfile.objects.first()
    out = []
    for s in Schedule.objects.filter(date=day).select_related("base", "mission").order_by("sort", "start"):
        mission = s.mission or default_mission
        rows = []
        if s.base and mission:
            # 예보는 정시 값이라서, 임무 시간을 감싸는 정시 구간으로 넓혀 조회한다 (예: 18:06~18:30 → 18:00~19:00)
            start = datetime.combine(s.date, s.start, tzinfo=KST).replace(minute=0, second=0, microsecond=0)
            end = datetime.combine(s.date, s.end, tzinfo=KST)
            if end.minute or end.second:
                end = end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            rows = impact.assess_period(s.base, mission, start, end)
        grade = impact.summarize(rows)
        out.append({"time": f"{s.start:%H%M}~{s.end:%H%M}", "unit": s.unit, "subject": s.subject,
                    "grade": grade, "impact": impact.LABEL[grade], "weather": _row_weather(rows),
                    "airspace": s.airspace})
    return out


def airspace_worst(rows):
    """공역 이름 → 그 공역을 쓰는 일정 중 가장 나쁜 판정."""
    worst = {}
    for a in Airspace.objects.all():
        for r in rows:
            if a.name and a.name in r["airspace"]:
                g = r["grade"]
                if a.name not in worst or impact.RANK[g] > impact.RANK[worst[a.name]]:
                    worst[a.name] = g
    return worst


def airspace_map_svg(rows):
    """4쪽 공역 지도: 시도 경계 위에 공역을 판정 색으로 칠한다."""
    worst = airspace_worst(rows)
    parts = [f'<rect class="vm-sea" width="{MAP_W}" height="{MAP_H}" rx="6"/>',
             f'<use href="#kr-base" width="{MAP_W}" height="{MAP_H}"/>']
    for a in Airspace.objects.all():
        pts = [(mx(lon), my(lat)) for lon, lat in a.points]
        if not pts:
            continue
        color = G_COLOR.get(worst.get(a.name), "#9aa5b1")
        cx = sum(x for x, _ in pts) / len(pts)
        cy = sum(y for _, y in pts) / len(pts)
        parts.append(f'<polygon points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in pts)}" fill="{color}" '
                     f'fill-opacity=".35" stroke="{color}" stroke-width="1.5"/>')
        parts.append(f'<text x="{cx:.1f}" y="{cy:.1f}" text-anchor="middle" class="vm-in dark">{html.escape(a.name)}</text>')
    return (f'<svg class="bf-map" viewBox="0 0 {MAP_W} {MAP_H}" role="img" aria-label="공역 지도">'
            + "".join(parts) + "</svg>")


def _cut(text, limit):
    """칸에 맞게 자른다 (칸 높이를 넘지 않도록 글자 수를 제한)."""
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _source_label(f):
    """출처 표기. 실제 자료는 기관·위성명을 적고, 시연용 합성 영상은 '시연용 합성'으로 적는다(출처를 꾸며 붙이지 않는다)."""
    source = (f.source or "").strip()
    if not source or "샘플" in source or "합성" in source:
        return "시연용 합성"
    if source.startswith("천리안"):  # 천리안2A(GK-2A)는 기상청 위성
        return "기상청 " + source.split("(")[0].strip()
    return source.split("(")[0].strip()


# 실제 영상이 없거나 시연 설정(BRIEFING_VIRTUAL_IMAGERY)일 때 2쪽에 넣는 시연용 영상 (기상청 공개 영상 캡처)
VIRTUAL_SAT = "briefing/demo_sat.jpg"
VIRTUAL_RAD = "briefing/demo_rad.jpg"
VIRTUAL_SAT_CAPTION = "천리안2A 천연색 RGB · 11/25 16:32 KST · 출처 기상청"
VIRTUAL_RAD_CAPTION = "레이더 강수량(mm/h) · 11/25 · 출처 기상청"
VIRTUAL_SUMMARY = "충남~전남 서해안 약한 비(0.5~5mm/h, 국지 7mm/h), 제주 남쪽·동해 중부 해상 산발 에코"


def virtual_imagery():
    return getattr(settings, "BRIEFING_VIRTUAL_IMAGERY", True)


def _frame_caption(f):
    if f is None:
        return "영상 없음"
    product = f.product.split("(")[0].strip()
    return _cut(f"{product} · {timezone.localtime(f.valid_time):%m/%d %H:%M} KST · 출처 {_source_label(f)}", 52)


def collect(day):
    """DB 를 즉시 조회해 칸 키 → {label, value, cls} 와 쪽 그림에 쓸 자료(ctx)를 돌려준다."""
    now = timezone.now()
    today = timezone.localdate(now)
    tomorrow = today + timedelta(days=1)
    st = ref_station()
    if virtual_imagery():
        sat = rad = None  # 시연용: 브리핑 2쪽은 가상 위성·레이더 영상을 쓴다
    else:
        sat = (latest_frames(ImageKind.SATELLITE, count=1) or [None])[-1]
        rad = (latest_frames(ImageKind.RADAR, count=1) or [None])[-1]
    vals = {}

    def put(key, label, value, cls=""):
        vals[key] = {"label": label, "value": value, "cls": cls}

    put("p1.title", "표지 제목", "기상")
    put("p1.date", "표지 날짜", fmt_date(day))
    put("p2.sat.cap", "위성 영상 설명", _frame_caption(sat) if sat else VIRTUAL_SAT_CAPTION)
    put("p2.rad.cap", "레이더 영상 설명", _frame_caption(rad) if rad else VIRTUAL_RAD_CAPTION)
    put("p2.summary", "실황 요약", (_cut(rad.caption, 80) if rad and rad.caption else VIRTUAL_SUMMARY))

    for (lab, key, start, end), date_ in zip(_windows(now), (today, tomorrow)):
        pts = forecast_series(st, start, end) if st else []
        normal = normal_range(st, date_)
        put(f"p3.{key}.hdr", f"{lab} 날짜", f"{lab} · {fmt_date(date_)}")
        put(f"p3.{key}.wind", f"{lab} 바람", _wind_text(pts))
        put(f"p3.{key}.sky", f"{lab} 하늘", _sky_text(pts))
        put(f"p3.{key}.precip", f"{lab} 강수", _precip_text(pts))
        put(f"p3.{key}.temp", f"{lab} 기온", _temp_text(pts, normal))

    for key, date_, lab in (("today", today, "오늘"), ("tomorrow", tomorrow, "내일")):
        a = _astro_row(st, date_)
        for k, name in (("sunrise", "일출"), ("sunset", "일몰"), ("moonrise", "월출"),
                        ("moonset", "월몰"), ("moonlight", "월광")):
            put(f"p3.astro.{key}.{k}", f"{lab} {name}", a[k])
        rows = list(AirQuality.objects.filter(date=date_))
        put(f"p3.pm.{key}", f"{lab} 미세먼지", _aq_text(rows, "pm10"))
        put(f"p3.pmf.{key}", f"{lab} 초미세먼지", _aq_text(rows, "pm25"))

    srows = schedule_rows(tomorrow)
    put("p4.hdr", "임무 표 제목", f"주요 임무 기상 영향 평가 · {fmt_date(tomorrow)}")
    for i, r in enumerate(srows):
        put(f"p4.r{i}.time", f"임무{i + 1} 시간", r["time"])
        put(f"p4.r{i}.unit", f"임무{i + 1} 대대", r["unit"])
        put(f"p4.r{i}.subject", f"임무{i + 1} 과목", r["subject"])
        put(f"p4.r{i}.impact", f"임무{i + 1} 영향", r["impact"], impact_cls(r["impact"]))
        put(f"p4.r{i}.weather", f"임무{i + 1} 기상", r["weather"])
        put(f"p4.r{i}.airspace", f"임무{i + 1} 공역", r["airspace"])
    put("p4.note", "임무 표 비고", "※ 판정은 임무별 최저기상 기준(샘플) 적용 결과입니다.")

    weeks = list(WeeklyOutlook.objects.filter(date__gt=today).order_by("date")[:6])
    for i in range(6):
        w = weeks[i] if i < len(weeks) else None
        put(f"p5.d{i}.date", f"주간 {i + 1}일차 날짜",
            f"{w.date.day}({WEEK[w.date.weekday()]})" if w else "-")
        put(f"p5.d{i}.sky", f"주간 {i + 1}일차 날씨", w.sky if w else "-")
        put(f"p5.d{i}.wind", f"주간 {i + 1}일차 바람", w.wind if w else "-")
        put(f"p5.d{i}.high", f"주간 {i + 1}일차 최고", str(w.high) if w else "-")
        put(f"p5.d{i}.low", f"주간 {i + 1}일차 최저", str(w.low) if w else "-")
        put(f"p5.d{i}.precip", f"주간 {i + 1}일차 강수", w.precip if w else "-")
    put("p5.note", "주간 예보 비고", "")

    ctx = {"sat": sat, "rad": rad, "srows": srows, "station": st}
    return vals, ctx


def auto_values(day):
    return collect(day)[0]


def _value(doc, key, vals, frozen):
    if frozen:
        return doc.snapshot.get(key, vals.get(key, {}).get("value", ""))
    return doc.overrides.get(key, vals.get(key, {}).get("value", ""))


def build_view(doc, *, frozen, editable):
    """5쪽 배치. 각 칸은 {key, label, value, auto, ovr, cls, edit} 이다."""
    vals, ctx = collect(doc.date)

    def F(key):
        meta = vals.get(key, {"label": key, "value": "", "cls": ""})
        value = _value(doc, key, vals, frozen)
        ovr = (not frozen) and key in doc.overrides
        cls = impact_cls(value) if key.endswith(".impact") else meta.get("cls", "")
        return {"key": key, "label": meta["label"], "value": value, "auto": meta["value"],
                "ovr": ovr, "cls": cls, "edit": editable}

    def S(text, cls=""):
        return {"static": text, "cls": cls}

    def img(frame, fallback):
        if frame is not None and frame.image:
            return frame.image.url
        return static(fallback)

    cover = doc.cover_transform or {"x": 0, "y": 0, "scale": 1}
    pages = []

    pages.append({"no": 1, "title": "표지", "items": [
        {"t": "bg", "src": doc.cover_url or static("briefing/cover_default.svg"),
         "custom": bool(doc.cover_image), "transform": cover},
        {"t": "text", "x": 0, "y": 150, "w": PAGE_W, "h": 140, "cls": "p1-title", "f": F("p1.title")},
        {"t": "text", "x": 0, "y": 380, "w": PAGE_W, "h": 60, "cls": "p1-date", "f": F("p1.date")},
        {"t": "text", "x": 0, "y": 520, "w": PAGE_W, "h": 40, "cls": "p1-org",
         "f": S("공군작전기상단 · 일일 기상 브리핑")},
    ]})

    pages.append({"no": 2, "title": "일기 실황", "items": [
        {"t": "text", "x": 0, "y": 0, "w": PAGE_W, "h": 70, "cls": "hdr", "f": S("일기 실황")},
        {"t": "img", "x": 20, "y": 86, "w": 468, "h": 420, "src": img(ctx["sat"], VIRTUAL_SAT), "alt": "위성 영상"},
        {"t": "text", "x": 20, "y": 510, "w": 468, "h": 24, "cls": "cap", "f": F("p2.sat.cap")},
        {"t": "img", "x": 508, "y": 86, "w": 432, "h": 420, "src": img(ctx["rad"], VIRTUAL_RAD), "alt": "레이더 영상"},
        {"t": "text", "x": 508, "y": 510, "w": 432, "h": 24, "cls": "cap", "f": F("p2.rad.cap")},
        {"t": "text", "x": 20, "y": 542, "w": 920, "h": 48, "cls": "box", "f": F("p2.summary")},
    ]})

    def day_block(x, key, lab):
        return {"t": "table", "x": x, "y": 86, "w": 440, "h": 170, "cols": [130, 310],
                "head": [F(f"p3.{key}.hdr"), S("")],
                "rows": [[S(f"{lab} 바람"), F(f"p3.{key}.wind")],
                         [S(f"{lab} 하늘"), F(f"p3.{key}.sky")],
                         [S(f"{lab} 강수"), F(f"p3.{key}.precip")],
                         [S(f"{lab} 기온"), F(f"p3.{key}.temp")]]}

    astro_rows = []
    for key, name in (("today", "오늘"), ("tomorrow", "내일")):
        astro_rows.append([S(name)] + [F(f"p3.astro.{key}.{k}") for k in
                                       ("sunrise", "sunset", "moonrise", "moonset", "moonlight")])
    air_rows = []
    for key, name in (("today", "오늘"), ("tomorrow", "내일")):
        air_rows.append([S(name), F(f"p3.pm.{key}"), F(f"p3.pmf.{key}")])
    pages.append({"no": 3, "title": "기상 예보", "items": [
        {"t": "text", "x": 0, "y": 0, "w": PAGE_W, "h": 70, "cls": "hdr", "f": S("기상 예보")},
        day_block(20, "today", "오늘"),
        day_block(500, "tomorrow", "내일"),
        {"t": "table", "x": 20, "y": 270, "w": 920, "h": 120,
         "cols": [100, 164, 164, 164, 164, 164],
         "head": [S("구분"), S("일출"), S("일몰"), S("월출"), S("월몰"), S("월광")], "rows": astro_rows},
        {"t": "table", "x": 20, "y": 410, "w": 920, "h": 110,
         "cols": [100, 410, 410], "head": [S("구분"), S("미세먼지(PM10)"), S("초미세먼지(PM2.5)")],
         "rows": air_rows},
        {"t": "text", "x": 20, "y": 532, "w": 920, "h": 30, "cls": "note",
         "f": S("평년은 1991~2020 같은 달 ±3일 평균 기준입니다 (합성 자료).")},
    ]})

    sched = []
    for i, r in enumerate(ctx["srows"]):
        sched.append([F(f"p4.r{i}.time"), F(f"p4.r{i}.unit"), F(f"p4.r{i}.subject"),
                      F(f"p4.r{i}.impact"), F(f"p4.r{i}.weather"), F(f"p4.r{i}.airspace")])
    pages.append({"no": 4, "title": "주요 임무 영향 평가", "items": [
        {"t": "text", "x": 0, "y": 0, "w": PAGE_W, "h": 70, "cls": "hdr", "f": F("p4.hdr")},
        {"t": "table", "x": 20, "y": 86, "w": 600, "h": 380,
         "cols": [104, 52, 96, 76, 184, 88],
         "head": [S("시간"), S("대대"), S("과목"), S("영향"), S("기상"), S("공역")], "rows": sched},
        {"t": "raw", "x": 640, "y": 86, "w": 300, "h": 460, "html": airspace_map_svg(ctx["srows"])},
        {"t": "text", "x": 20, "y": 520, "w": 920, "h": 60, "cls": "box", "f": F("p4.note")},
    ]})

    head = [S("구분")] + [F(f"p5.d{i}.date") for i in range(6)]
    weekly = []
    for label, field in (("날씨", "sky"), ("바람", "wind"), ("최고(℃)", "high"), ("최저(℃)", "low"), ("강수", "precip")):
        weekly.append([S(label)] + [F(f"p5.d{i}.{field}") for i in range(6)])
    pages.append({"no": 5, "title": "주간 예보", "items": [
        {"t": "text", "x": 0, "y": 0, "w": PAGE_W, "h": 70, "cls": "hdr", "f": S("주간 예보")},
        {"t": "table", "x": 20, "y": 86, "w": 920, "h": 330, "cols": [120] + [133.3] * 6,
         "head": head, "rows": weekly},
        {"t": "text", "x": 20, "y": 440, "w": 920, "h": 110, "cls": "box", "f": F("p5.note")},
    ]})

    return {"pages": pages, "frozen": frozen, "editable": editable, "base_map": base_map_symbol(),
            "page_w": PAGE_W, "page_h": PAGE_H}


def drawings_for(doc):
    return {str(k): v for k, v in (doc.drawings or {}).items()}


def body_text(doc, frozen=False):
    vals = auto_values(doc.date)
    lines = [f"[{doc.date:%Y-%m-%d}] 일일 기상 브리핑 (AI 초안 · 예보관 검토·승인 전 배포 금지)", ""]
    for key, meta in vals.items():
        lines.append(f"- {meta['label']}: {_value(doc, key, vals, frozen)}")
    return "\n".join(lines)


def freeze(doc):
    """검토 요청 시점의 칸 값을 스냅샷으로 굳힌다. 본문(요약 텍스트)도 함께 돌려준다."""
    vals = auto_values(doc.date)
    doc.snapshot = {key: doc.overrides.get(key, meta["value"]) for key, meta in vals.items()}
    doc.save(update_fields=["snapshot", "updated_at"])
    return body_text(doc, frozen=True)


def valid_keys(day):
    return set(auto_values(day).keys())


def clean_text(value, limit=300):
    text = " ".join(str(value or "").split())
    return text[:limit]


__all__ = ["build_view", "collect", "freeze", "body_text", "valid_keys", "clean_text", "drawings_for", "PAGE_W", "PAGE_H",
           "KST", "fmt_date", "schedule_rows", "ref_station", "Schedule", "WeeklyOutlook", "AirQuality", "Airspace"]
