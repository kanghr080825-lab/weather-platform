"""전문 에이전트 (설계서 6.1).

원칙: 숫자는 도구(정형 DB 조회)로만 가져오고, 맥락(문서·영상 분석)은 검색으로 가져온다.
각 에이전트는 AgentResult(요약·상세·근거·표·결측)를 돌려준다.
"""
from dataclasses import dataclass, field
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from core.models import Branch, Station
from core.utils import bearing_deg, dir8, distance_km, load_plugin, platform_setting


def kst(dt, fmt="%m/%d %H:%M"):
    return timezone.localtime(dt).strftime(fmt) if dt else "-"


def v(value, unit="", fmt="g"):
    return "결측" if value is None else f"{value:{fmt}}{unit}"


@dataclass
class AgentResult:
    agent: str
    headline: list = field(default_factory=list)
    details: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    stale: bool = False
    links: dict = field(default_factory=dict)

    def context_text(self):
        parts = self.headline + self.details + [e.get("detail", "") for e in self.evidence]
        for t in self.tables:
            parts += [" ".join(map(str, r)) for r in t["rows"]]
        return "\n".join(parts)


def evidence(kind, title, time=None, source="", url="", detail="", data_type=""):
    return {"kind": kind, "title": title, "time": kst(time) if time else "", "source": source, "url": url,
            "detail": detail, "data_type": data_type}


def default_bases(pq, limit=6):
    return pq.stations or list(Station.objects.filter(branch=Branch.AF, is_airbase=True)[:limit])


class ObservationAgent:
    """관측 조회 — 시계열 DB API (지점 최신값)."""

    name = "관측 조회"

    def run(self, pq, ctx):
        from observations.models import latest_observations

        res = AgentResult(self.name)
        stations = default_bases(pq)
        latest = latest_observations(stations)
        fresh = timedelta(minutes=platform_setting("OBS_FRESH_MINUTES"))
        rows = []
        for s in stations:
            ob = latest.get(s.id)
            if not ob:
                res.missing.append(f"{s.name} 관측 없음")
                continue
            age = timezone.now() - ob.obs_time
            if age > fresh:
                res.stale = True
                res.missing.append(f"{s.name} 관측 지연({int(age.total_seconds() // 60)}분 전)")
            if ob.qc_flag != "pass":
                res.missing.append(f"{s.name} QC {ob.get_qc_flag_display()}: {ob.qc_notes}")
            wind = "무풍" if not ob.wind_speed_kt else f"{v(ob.wind_dir, '°', '03d')}/{v(ob.wind_speed_kt, 'kt')}"
            gust = f" G{v(ob.gust_kt, 'kt')}" if ob.gust_kt else ""
            line = (f"{s.name} 실황({kst(ob.obs_time, '%H:%M')}): {wind}{gust}, 시정 {v(ob.visibility_m, 'm')}, "
                    f"운고 {v(ob.ceiling_ft, 'ft')}, 기온 {v(ob.temperature_c, '℃')} {ob.weather}").strip()
            res.headline.append(line)
            rows.append([s.name, kst(ob.obs_time, "%H:%M"), wind + gust, v(ob.visibility_m), v(ob.ceiling_ft),
                         v(ob.temperature_c), ob.weather or "-", ob.get_qc_flag_display()])
            res.evidence.append(evidence("관측", f"{s.name} {ob.source}", ob.obs_time, ob.source,
                                         reverse("observations:station", args=[s.code]), line, "obs"))
        if rows:
            res.tables.append({"title": "지점 실황", "headers": ["지점", "시각", "바람", "시정(m)", "운고(ft)",
                                                              "기온(℃)", "현천", "QC"], "rows": rows})
        return res


class ForecastAgent:
    """예보 조회 — 수치예보 지점값 추출 API + TAF."""

    name = "예보 조회"

    def run(self, pq, ctx):
        from forecasts.models import ForecastKind, forecast_series, visible_forecasts

        res = AgentResult(self.name)
        if not pq.stations:
            res.missing.append("지점이 지정되지 않아 지점 예보를 조회하지 않음")
            return res
        for s in pq.stations[:6]:
            pts = forecast_series(s, pq.start - timedelta(minutes=59), pq.end)
            if not pts:
                res.missing.append(f"{s.name} 수치예보 없음")
                continue
            vis = min((p for p in pts if p.visibility_m is not None), key=lambda p: p.visibility_m, default=None)
            cig = min((p for p in pts if p.ceiling_ft is not None), key=lambda p: p.ceiling_ft, default=None)
            wind = max((p for p in pts if p.wind_speed_kt is not None), key=lambda p: p.gust_kt or p.wind_speed_kt,
                       default=None)
            rain = round(sum(p.precip_mm or 0 for p in pts), 1)
            pop = max((p.pop or 0 for p in pts), default=0)
            line = (f"{s.name} {pq.time_label} 예보({pts[0].model} {kst(pts[0].issue_time, '%d일 %H시')} 기준): "
                    f"최저시정 {v(vis.visibility_m if vis else None, 'm')}({kst(vis.valid_time, '%H시') if vis else '-'}), "
                    f"최저운고 {v(cig.ceiling_ft if cig else None, 'ft')}, "
                    f"최대풍 {v(wind.wind_speed_kt if wind else None, 'kt')}"
                    f"{(' G' + v(wind.gust_kt, 'kt')) if wind and wind.gust_kt else ''}, "
                    f"강수량 합계 {rain}mm, 강수확률 최대 {pop}%")
            res.headline.append(line)
            res.tables.append({
                "title": f"{s.name} 시간별 예보",
                "headers": ["시각(KST)", "바람", "시정(m)", "운고(ft)", "강수(mm)", "기온(℃)", "하늘"],
                "rows": [[kst(p.valid_time, "%d일 %H시"), f"{v(p.wind_dir, '', '03d')}/{v(p.wind_speed_kt)}"
                          + (f" G{v(p.gust_kt)}" if p.gust_kt else ""), v(p.visibility_m), v(p.ceiling_ft),
                          v(p.precip_mm), v(p.temperature_c), p.sky or "-"] for p in pts],
            })
            res.evidence.append(evidence("수치예보", f"{s.name} {pts[0].model} 지점값", pts[0].issue_time,
                                         pts[0].model, reverse("forecasts:nwp") + f"?station={s.code}", line, "nwp"))
            taf = visible_forecasts(ctx["user"]).filter(kind=ForecastKind.TAF, station=s).first()
            if taf:
                res.details.append(f"{s.name} TAF: {taf.text}")
                res.evidence.append(evidence("TAF", taf.title, taf.issue_time, taf.issued_by,
                                             reverse("forecasts:taf"), taf.text, "forecast"))
        return res


class ImageryAgent:
    """영상 분석 — 레이더·위성 탐지 결과와 캡션 (VLM·객체탐지 모델 자리)."""

    name = "영상 분석"
    max_age = timedelta(minutes=30)

    def run(self, pq, ctx):
        from imagery.models import ImageKind
        from imagery.services import latest_frames

        res = AgentResult(self.name)
        for kind in (ImageKind.RADAR, ImageKind.SATELLITE):
            frames = latest_frames(kind, count=1, clearance=ctx["clearance"])
            if not frames:
                res.missing.append(f"{kind.label} 영상 없음")
                continue
            f = frames[-1]
            if timezone.now() - f.valid_time > self.max_age:
                res.stale = True
                res.missing.append(f"{kind.label} 영상 지연({kst(f.valid_time, '%H:%M')})")
            url = reverse("imagery:radar" if kind == ImageKind.RADAR else "imagery:satellite")
            if kind == ImageKind.RADAR:
                dets = list(f.detections.all())
                if pq.stations:
                    near = []
                    for d in dets:
                        s, dist = min(((s, distance_km(s.lat, s.lon, d.lat, d.lon)) for s in pq.stations),
                                      key=lambda x: x[1])
                        if dist <= 200:
                            approach = ""
                            if d.motion_dir is not None:
                                to_station = bearing_deg(d.lat, d.lon, s.lat, s.lon)
                                diff = abs((d.motion_dir - to_station + 180) % 360 - 180)
                                approach = " — 기지 방향으로 접근 중" if diff < 45 else ""
                            near.append(f"{s.name} {dir8(bearing_deg(s.lat, s.lon, d.lat, d.lon))}쪽 {dist:.0f}km "
                                        f"{d.label}(최대 {d.max_value:g}dBZ"
                                        + (f", {dir8(d.motion_dir)}쪽 {d.motion_kt:g}kt 이동" if d.motion_dir is not None else "")
                                        + f"){approach}")
                    line = (f"레이더({kst(f.valid_time, '%H:%M')}): " + ("; ".join(near) if near
                            else "지정 기지 200km 이내 탐지된 강수역 없음"))
                else:
                    line = f"레이더({kst(f.valid_time, '%H:%M')}): {f.caption}"
            else:
                line = f"위성({kst(f.valid_time, '%H:%M')}): {f.caption}"
            res.headline.append(line)
            res.evidence.append(evidence(kind.label, f.product, f.valid_time, f.source, url, f.caption, kind.value))
            res.links["map_overlay"] = kind.value
        return res


class DocumentAgent:
    """문서 검색 — 규정·교범·기상기술자료·과거 사례 (Vector DB 자리)."""

    name = "문서 검색"

    def run(self, pq, ctx):
        res = AgentResult(self.name)
        store = load_plugin(platform_setting("SEARCH_BACKEND"))
        query = pq.text + (f" {pq.mission}" if pq.mission else "")
        hits = store.search(query, clearance=ctx["clearance"], data_types=["doc", "case"], k=3)
        if not hits:
            res.missing.append("관련 문서 없음")
            return res
        res.headline.append("관련 자료: " + ", ".join(f"「{h.entry.title}」" for h in hits))
        for h in hits:
            snip = h.snippet(pq.text, 140)
            res.details.append(f"「{h.entry.title}」 {snip}")
            res.evidence.append(evidence(h.entry.get_data_type_display(), h.entry.title, h.entry.valid_time,
                                         h.entry.source, h.entry.url, snip, h.entry.data_type))
        return res


class ImpactAgent:
    """작전영향 평가 — 임계값 규칙 엔진 (가/제한/불가)."""

    name = "작전영향 평가"

    def run(self, pq, ctx):
        from operations import impact
        from operations.models import MissionProfile

        res = AgentResult(self.name)
        mission = pq.mission or MissionProfile.objects.filter(name="훈련비행").first()
        if not mission:
            res.missing.append("임무 유형 미등록")
            return res
        if not pq.stations:
            res.missing.append("평가할 기지를 지정해 주세요 (예: 청주기지)")
            return res
        for s in pq.stations[:6]:
            rows = impact.assess_period(s, mission, pq.start, pq.end)
            if not rows:
                res.missing.append(f"{s.name} 평가 자료 없음")
                continue
            worst = impact.summarize(rows)
            if worst == impact.UNKNOWN:
                res.missing.append(f"{s.name} 일부 요소 결측으로 판단 불가 구간 있음")
            counts = {}
            for r in rows:
                counts[r["result"].grade_label] = counts.get(r["result"].grade_label, 0) + 1
            reasons = impact.sorted_reasons(rows)
            res.headline.append(f"{s.name} {pq.time_label} {mission}: 【{impact.LABEL[worst]}】 "
                                + ", ".join(f"{k} {n}개 시간대" for k, n in counts.items()))
            if reasons:
                res.details.append(f"{s.name} 제한·불가 사유: " + "; ".join(reasons[:6]))
            res.tables.append({
                "title": f"{s.name} {mission} 시간대별 판정",
                "headers": ["시각(KST)", "자료", "판정", "사유"],
                "rows": [[kst(r["time"], "%d일 %H:%M"), r["source"], r["result"].grade_label,
                          "; ".join(r["result"].reasons) or "-"] for r in rows],
                "grades": [r["result"].grade for r in rows],
            })
            ths = impact.thresholds_for(mission, s)
            refs = sorted({t.reference for t in ths if t.reference})
            res.evidence.append(evidence("임계값", f"{mission} 기준({s.name})", None, ", ".join(refs),
                                         reverse("operations:impact") + f"?station={s.code}&mission={mission.pk}",
                                         "; ".join(f"{t.get_variable_display()} 제한 {t.limited_value:g}/불가 {t.nogo_value:g}"
                                                   for t in ths), "threshold"))
        return res


class ReportAgent:
    """보고서 작성 — 브리핑 양식 초안 생성 후 예보관 검토 대기."""

    name = "보고서 작성"

    def run(self, pq, ctx):
        from review.services import build_briefing

        res = AgentResult(self.name)
        draft = build_briefing(user=ctx.get("user"), mission=pq.mission)
        url = reverse("review:detail", args=[draft.pk])
        res.headline.append(f"정시 브리핑 초안을 만들었습니다: 「{draft.title}」 (예보관 검토 대기)")
        res.details.append(draft.body)
        res.evidence.append(evidence("보고서 초안", draft.title, draft.created_at, "AI 초안", url,
                                     "예보관 승인 전 배포 금지", "draft"))
        res.links["draft"] = url
        return res


AGENTS = {
    "observation": ObservationAgent, "forecast": ForecastAgent, "imagery": ImageryAgent,
    "document": DocumentAgent, "impact": ImpactAgent, "report": ReportAgent,
}
