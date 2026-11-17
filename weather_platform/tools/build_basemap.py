"""Natural Earth 10m → 한반도 주변 바탕지도(basemap.js) 추출.
사용: python -I build_basemap.py <ne_data 폴더> <출력 basemap.js>
"""
import json
import math
import sys

SRC, OUT = sys.argv[1], sys.argv[2]
CLIP = (116.5, 28.5, 138.0, 45.5)  # W, S, E, N

SHORT = {"KR-11": "서울", "KR-26": "부산", "KR-27": "대구", "KR-28": "인천", "KR-29": "광주", "KR-30": "대전",
         "KR-31": "울산", "KR-50": "세종", "KR-41": "경기", "KR-42": "강원", "KR-43": "충북", "KR-44": "충남",
         "KR-45": "전북", "KR-46": "전남", "KR-47": "경북", "KR-48": "경남", "KR-49": "제주"}
RIVER_KO = {"Han": "한강", "Namhan": "남한강", "Bukhan": "북한강", "Nakdong": "낙동강", "Geum": "금강",
            "Yalu": "압록강", "Tumen": "두만강", "Seomjin": "섬진강", "Yeongsan": "영산강", "Imjin": "임진강",
            "Taedong": "대동강"}


def load(name):
    with open(f"{SRC}\\{name}.geojson", encoding="utf-8") as fh:
        return json.load(fh)["features"]


def polygons(geom):
    if geom is None:
        return []
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    return []


def clip_ring(ring, box=CLIP):
    """Sutherland–Hodgman 사각형 클리핑."""
    w, s, e, n = box
    edges = [(0, w, 1), (0, e, -1), (1, s, 1), (1, n, -1)]
    pts = [tuple(p[:2]) for p in ring]
    for axis, val, sign in edges:
        if not pts:
            break
        out = []
        prev = pts[-1]
        for cur in pts:
            pin = (prev[axis] - val) * sign >= 0
            cin = (cur[axis] - val) * sign >= 0
            if pin != cin:
                t = (val - prev[axis]) / (cur[axis] - prev[axis])
                out.append((prev[0] + t * (cur[0] - prev[0]), prev[1] + t * (cur[1] - prev[1])))
            if cin:
                out.append(cur)
            prev = cur
        pts = out
    return pts


def simplify(pts, tol):
    """Douglas–Peucker (반복형)."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]
        bx, by = pts[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy)
        best, idx = 0.0, None
        for i in range(a + 1, b):
            px, py = pts[i]
            d = abs(dx * (ay - py) - (ax - px) * dy) / norm if norm else math.hypot(px - ax, py - ay)
            if d > best:
                best, idx = d, i
        if idx is not None and best > tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def area(pts):
    return abs(sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts)))) / 2


def rings_of(geom, tol, min_area):
    out = []
    for poly in polygons(geom):
        for ring in poly:
            r = clip_ring(ring)
            if len(r) < 4 or area(r) < min_area:
                continue
            r = simplify(r, tol)
            if len(r) >= 4:
                out.append(r)
    return out


def flat(pts):
    out = []
    for x, y in pts:
        out += [round(x, 3), round(y, 3)]
    return out


def in_clip(x, y, pad=0.0):
    return CLIP[0] + pad <= x <= CLIP[2] - pad and CLIP[1] + pad <= y <= CLIP[3] - pad


a0 = {f["properties"]["ADM0_A3"]: f for f in load("ne_10m_admin_0_countries")}
data = {"clip": list(CLIP), "source": "Natural Earth 1:10m (public domain)"}

# 주변국 육지
data["neighbors"] = [{"id": code, "rings": [flat(r) for r in rings_of(a0[code]["geometry"], 0.006, 0.0004)]}
                     for code in ("PRK", "CHN", "RUS", "JPN")]

# 대한민국 외곽(해안선)
data["korea"] = [flat(r) for r in rings_of(a0["KOR"]["geometry"], 0.002, 0.00002)]

# 군사분계선: KOR 과 PRK 가 공유하는 꼭짓점 열
prk_pts = {(round(x, 5), round(y, 5)) for poly in polygons(a0["PRK"]["geometry"]) for ring in poly for x, y, *_ in ring}
main = max((ring for poly in polygons(a0["KOR"]["geometry"]) for ring in poly[:1]), key=len)
flags = [(round(x, 5), round(y, 5)) in prk_pts for x, y, *_ in main]
runs, cur = [], []
for p, f in zip(main + main, flags + flags):  # 시작점이 경계 중간일 수 있어 두 바퀴
    if f:
        cur.append(tuple(p[:2]))
    else:
        if len(cur) > len(max(runs, key=len, default=[])):
            runs = [cur]
        cur = []
mdl = runs[0] if runs else []
mdl = mdl[:sum(flags)]
data["mdl"] = flat(simplify(mdl, 0.002))

# 시·도
provinces = []
for f in load("ne_10m_admin_1_states_provinces"):
    p = f["properties"]
    if p.get("iso_a2") != "KR":
        continue
    code = p.get("iso_3166_2")
    provinces.append({"code": code, "name": SHORT.get(code, p.get("name_ko") or p.get("name")),
                      "full": p.get("name_ko"), "label": [round(p["longitude"], 3), round(p["latitude"], 3)],
                      "rings": [flat(r) for r in rings_of(f["geometry"], 0.002, 0.00002)]})
data["provinces"] = sorted(provinces, key=lambda x: x["code"])

# 북한 도 경계(옅게)
data["prk_provinces"] = [flat(r) for f in load("ne_10m_admin_1_states_provinces") if f["properties"].get("iso_a2") == "KP"
                         for r in rings_of(f["geometry"], 0.006, 0.0004)]

# 작은 섬 (독도 포함)
islands = []
for f in load("ne_10m_minor_islands"):
    for poly in polygons(f["geometry"]):
        ring = [tuple(p[:2]) for p in poly[0]]
        xs = [x for x, _ in ring]
        ys = [y for _, y in ring]
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        if not in_clip(cx, cy, 0.2):
            continue
        r = simplify(ring, 0.001)
        if len(r) < 4:
            r = ring
        kor = 124.0 <= cx <= 132.0 and 32.9 <= cy <= 38.4 and not (cx > 128.9 and cy < 34.85)
        islands.append({"kr": kor, "ring": flat(r)})
data["islands"] = islands

# 하천
rivers = []
for f in load("ne_10m_rivers_lake_centerlines"):
    g = f["geometry"]
    if not g or not g["coordinates"]:
        continue
    lines = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
    name = f["properties"].get("name") or ""
    for line in lines:
        pts = [tuple(p[:2]) for p in line if in_clip(p[0], p[1])]
        if len(pts) < 2:
            continue
        cx = sum(x for x, _ in pts) / len(pts)
        cy = sum(y for _, y in pts) / len(pts)
        if not (123.5 <= cx <= 131.5 and 33.0 <= cy <= 43.2):
            continue
        rivers.append({"name": RIVER_KO.get(name, ""), "en": name, "rank": f["properties"].get("scalerank"),
                       "pts": flat(simplify(pts, 0.003))})
data["rivers"] = rivers

text = "/* 바탕지도 자료: Natural Earth 1:10m (퍼블릭 도메인) 에서 한반도 주변만 추출·단순화. 자동 생성 파일 — 직접 고치지 말 것. */\n" \
       "window.BASEMAP = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
with open(OUT, "w", encoding="utf-8") as fh:
    fh.write(text)

n = lambda rings: sum(len(r) // 2 for r in rings)
print("size KB", round(len(text.encode("utf-8")) / 1024))
print("korea rings", len(data["korea"]), "pts", n(data["korea"]))
for nb in data["neighbors"]:
    print(nb["id"], len(nb["rings"]), n(nb["rings"]))
print("provinces", len(provinces), sum(n(p["rings"]) for p in provinces))
print("mdl pts", len(data["mdl"]) // 2, data["mdl"][:2], data["mdl"][-2:])
print("islands", len(islands), "kr", sum(i["kr"] for i in islands))
print("rivers", [(r["en"], r["name"], len(r["pts"]) // 2) for r in rivers])
