"""AI기상모델(GraphCast) 예보 해석 보고서.

선택한 예보시각(lead)의 네 항목(2m 기온·해면기압·10m 풍속·6시간 강수)을 한꺼번에 읽어
지역별 값, 24시간 변화, 기압배치(고·저기압 위치), 강풍·강수·결빙 위험을 계산하고 문장을 조립한다.
문장은 계산값으로만 만든다(생성형 AI 를 쓰지 않으며 수치를 지어내지 않는다).
격자: 0.5°, 위도 북→남(run.grid["lat"]), 경도 서→동(run.grid["lon"]), values 는 [위도][경도] 순 1차원 목록.
"""
from datetime import timedelta

import numpy as np
from django.utils import timezone

from imagery.sat_report import REGIONS   # 위성·레이다 보고서와 같은 지역 이름을 쓴다

from . import source

WHOLE = (124.0, 33.0, 131.2, 43.0)
KOREA_LON = 127.5
VAR_ORDER = ("t2m_c", "msl_hpa", "wind_ms", "precip_mm")


def _grid(run, var, lead):
    row = run.fields.filter(var=var, lead_h=lead).first()
    if row is None:
        return None
    lat, lon = run.grid.get("lat", []), run.grid.get("lon", [])
    a = np.array([np.nan if v is None else v for v in row.values], dtype=float)
    if a.size != len(lat) * len(lon):
        return None
    return a.reshape(len(lat), len(lon))


def _mask(run, box):
    lat = np.asarray(run.grid["lat"])
    lon = np.asarray(run.grid["lon"])
    w, s, e, n = box
    return np.outer((lat >= s) & (lat <= n), (lon >= w) & (lon <= e))


def _region_stats(run, g, box):
    m = _mask(run, box)
    v = g[m]
    v = v[~np.isnan(v)]
    if v.size == 0:
        return None
    return {"mean": round(float(v.mean()), 1), "min": round(float(v.min()), 1), "max": round(float(v.max()), 1)}


def _extreme(run, g, fn, edge=3):
    """영역 가장자리(edge 칸)를 뺀 안쪽의 최댓값/최솟값 위치(위도, 경도, 값). 가장자리 값은 영역 밖 계의 일부라 뺀다."""
    inner = np.full_like(g, np.nan)
    inner[edge:-edge, edge:-edge] = g[edge:-edge, edge:-edge]
    idx = np.nanargmax(inner) if fn == "max" else np.nanargmin(inner)
    i, j = np.unravel_index(idx, g.shape)
    return float(run.grid["lat"][i]), float(run.grid["lon"][j]), round(float(g[i, j]), 1)


def _where(lat, lon):
    ns = "북" if lat >= 37.5 else "남"
    if lon < 124:
        side = "중국" if lat > 30 else "동중국해"
        return f"{side}({lat:.0f}°N, {lon:.0f}°E)"
    if lon > 131:
        side = "동해" if lat > 35 and lon < 138 else "일본·북태평양"
        return f"{side}({lat:.0f}°N, {lon:.0f}°E)"
    return f"한반도 {ns}부 부근({lat:.0f}°N, {lon:.0f}°E)"


def report(run, var, lead):
    init = run.init_time
    valid = timezone.localtime(init + timedelta(hours=lead))
    grids = {v: _grid(run, v, lead) for v in VAR_ORDER}
    if grids.get(var) is None:
        return {"available": False, "errors": ["이 예보시각의 자료가 없습니다."]}
    prev_lead = lead - 24 if lead >= 24 else None
    prev = _grid(run, var, prev_lead) if prev_lead is not None else None
    label, unit, _ = source.FIELDS[var]

    rows = []
    for kind, name, box in REGIONS:
        st = _region_stats(run, grids[var], box)
        if not st:
            continue
        row = {"kind": kind, "name": name, **st}
        if prev is not None:
            pst = _region_stats(run, prev, box)
            row["delta24"] = round(st["mean"] - pst["mean"], 1) if pst else None
        rows.append(row)
    whole = {v: _region_stats(run, g, WHOLE) for v, g in grids.items() if g is not None}

    lines, notes = [], []
    lines.append(f"{valid:%m월 %d일 %H시} KST(+{lead}시간) 예보입니다.")
    t, p, wnd, pr = (whole.get(k) for k in VAR_ORDER)
    if t:
        cold = min(rows, key=lambda r: r["min"]) if var == "t2m_c" else None
        lines.append(f"한반도 평균 기온은 {t['mean']:.0f}℃(최저 {t['min']:.0f}℃, 최고 {t['max']:.0f}℃)입니다.")
        if cold and cold["min"] <= 0:
            lines.append(f"가장 추운 곳은 {cold['name']}({cold['min']:.0f}℃)입니다.")
    gp = grids.get("msl_hpa")
    if gp is not None:
        hlat, hlon, hval = _extreme(run, gp, "max")
        llat, llon, lval = _extreme(run, gp, "min")
        lines.append(f"표출 영역에서 기압이 가장 높은 곳은 {_where(hlat, hlon)} {hval:.0f}hPa, "
                     f"가장 낮은 곳은 {_where(llat, llon)} {lval:.0f}hPa입니다.")
        if hlon < KOREA_LON - 3 and llon > KOREA_LON + 3:
            lines.append("서쪽 고기압·동쪽 저기압의 '서고동저' 배치로 북서풍이 강해지고 기온이 내려가기 쉽습니다.")
            notes.append("서고동저 기압배치: 서해안·동해안 강풍과 해상 눈구름(서해안 눈) 가능성을 확인하십시오.")
        elif hlon > KOREA_LON + 3 and llon < KOREA_LON - 3:
            lines.append("동쪽 고기압·서쪽 저기압 배치로 남서풍이 들어오며 기온이 오르고 강수가 생기기 쉽습니다.")
    if wnd:
        gw = grids.get("wind_ms")
        strong = []
        if gw is not None:
            for kind, name, box in REGIONS:
                st = _region_stats(run, gw, box)
                if st and st["max"] >= 13:
                    strong.append((name, st["max"]))
        if strong:
            top = ", ".join(f"{n}({v:.0f}m/s)" for n, v in sorted(strong, key=lambda x: -x[1])[:4])
            lines.append(f"강한 바람이 예상되는 곳은 {top}입니다.")
            notes.append(f"10m 풍속 13m/s(약 25kt) 이상: {', '.join(n for n, _ in strong[:4])} — 측풍·돌풍에 따른 이착륙 제한 가능성을 검토하십시오.")
        else:
            lines.append(f"바람은 한반도 평균 {wnd['mean']:.0f}m/s(최대 {wnd['max']:.0f}m/s)로 강하지 않습니다.")
    gpr, gt = grids.get("precip_mm"), grids.get("t2m_c")
    if gpr is not None:
        wet = []
        for kind, name, box in REGIONS:
            st = _region_stats(run, gpr, box)
            if st and st["max"] >= 1:
                tst = _region_stats(run, gt, box) if gt is not None else None
                wet.append((name, st["max"], tst["mean"] if tst else None))
        if wet:
            top = ", ".join(f"{n}({v:.0f}mm)" for n, v, _ in sorted(wet, key=lambda x: -x[1])[:4])
            lines.append(f"6시간 강수는 {top}에 예상됩니다.")
            snow = [n for n, v, tm in wet if tm is not None and tm <= 1]
            if snow:
                notes.append(f"{', '.join(snow[:4])}: 기온 1℃ 이하에서 강수 — 눈·어는비 가능성, 활주로 결빙·제설과 항공기 착빙에 대비하십시오.")
            heavy = [n for n, v, _ in wet if v >= 10]
            if heavy:
                notes.append(f"{', '.join(heavy[:4])}: 6시간 10mm 이상의 강한 강수 — 시정·운고 저하에 유의하십시오.")
        else:
            lines.append("한반도에 의미 있는 강수(6시간 1mm 이상)는 예상되지 않습니다.")
    if prev is not None and var in grids:
        wp = _region_stats(run, prev, WHOLE)
        d = whole[var]["mean"] - wp["mean"]
        word = {"t2m_c": ("올라갑니다", "내려갑니다"), "msl_hpa": ("높아집니다", "낮아집니다"),
                "wind_ms": ("강해집니다", "약해집니다"), "precip_mm": ("늘어납니다", "줄어듭니다")}[var]
        if abs(d) >= (1 if var != "precip_mm" else 0.5):
            lines.append(f"24시간 전보다 한반도 평균 {label} 값이 {abs(d):.1f}{unit} {word[0] if d > 0 else word[1]}.")
    if gt is not None and whole.get("t2m_c") and whole["t2m_c"]["min"] <= -10:
        notes.append("영하 10℃ 이하 한파 지역이 있습니다. 장비 동파·엔진 시동 등 한랭 대책을 점검하십시오.")
    notes.append("GraphCast(AI 모델, GFS 초기장) 단일 모델 결과입니다. 기상청·공군 예보와 비교해 판단하십시오.")
    return {
        "available": True, "var": var, "label": label, "unit": unit, "lead": lead,
        "valid": f"{valid:%m-%d %H시} KST", "init": f"{init:%m/%d %H}Z",
        "summary": " ".join(lines), "notes": notes, "regions": rows, "has_delta": prev is not None,
        "whole": whole.get(var), "ref": f"gc:{init:%Y%m%d%H}:{var}:{lead}",
        "source": "NOAA GraphCast(GRAP_v100_GFS) 0.5° 격자",
    }
