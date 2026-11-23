"""Isolated KMA HSR graphic region probe. Never reads or changes historical data."""
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from PIL import Image
from pyproj import CRS, Transformer

OUT = Path("hsr-daejeon-20261123")
OUT.mkdir(exist_ok=True)
KEY = os.environ.get("KMA_API_KEY", "")
BASE = "https://apihub.kma.go.kr"
ENDPOINT = BASE + "/api/typ03/cgi/rdr/nph-rdr_cmp1_imgp"
LIMIT = 8 * 1024 * 1024
report = {"date_kst": "2026-11-23", "status": "unverified", "requests": [],
          "historical_data_accessed": False, "center_lon_lat": [127.3845, 36.3504],
          "region": "200 km x 200 km projected square enclosing approximately 100 km radius",
          "interpretation": "HSR ECHD rendered colors are not exact numerical rainfall; verify legend units, not daily accumulated rainfall.",
          "quota": {"general_daily_calls": 20000, "general_daily_bytes": 5000000000,
                    "source": BASE + "/apiInfo.do"}}
def safe(s):
    return re.sub(r"(?i)(authKey[=\\\" :]+)[^&\\s\\\"<>]+", r"\1[REDACTED]", str(s).replace(KEY, "[REDACTED]") if KEY else str(s))
def save(name, obj):
    (OUT / name).write_text(safe(json.dumps(obj, ensure_ascii=False, indent=2)), encoding="utf-8")
def fetch(url, params=None):
    if params is not None:
        url += "?" + urllib.parse.urlencode({**params, "authKey": KEY})
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "apihub.kma.go.kr":
        raise ValueError("Unexpected image host")
    start = dt.datetime.now(dt.timezone.utc)
    req = urllib.request.Request(url, headers={"User-Agent": "weather-platform-isolated-hsr-probe/1"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read(LIMIT + 1)
            status, ctype = r.status, r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raw, status, ctype = e.read(LIMIT + 1), e.code, e.headers.get("Content-Type", "")
    report["requests"].append({"path": parsed.path, "params": params, "http_status": status,
                              "content_type": ctype, "bytes": len(raw),
                              "seconds": (dt.datetime.now(dt.timezone.utc) - start).total_seconds()})
    if len(raw) > LIMIT:
        raise ValueError("Response exceeds 8 MiB cap")
    if status != 200:
        raise ValueError("HTTP " + str(status) + ": " + safe(raw[:1000].decode(errors="replace")))
    return raw
def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)
def metadata(params, label):
    raw = fetch(ENDPOINT, params)
    text = raw.decode("utf-8-sig", errors="replace")
    (OUT / (label + ".txt")).write_text(safe(text), encoding="utf-8")
    print(label + ": " + safe(text[:12000]), flush=True)
    return json.loads(text)
def image_links(obj):
    for s in strings(obj):
        if re.search(r"\.(png|gif|jpe?g)(?:\?|$)", s, re.I) or s.startswith("/IMG/"):
            yield urllib.parse.urljoin(BASE, s)
def main():
    if not KEY:
        raise ValueError("Missing KMA_API_KEY repository secret")
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    if now.date().isoformat() != "2026-11-23":
        raise ValueError("Guard: this one-day probe only permits 2026-11-23 KST")
    target = (now - dt.timedelta(minutes=30)).replace(second=0, microsecond=0)
    target = target.replace(minute=target.minute // 5 * 5)
    if target.date() != now.date():
        raise ValueError("No previous-day fallback permitted")
    stamp = target.strftime("%Y%m%d%H%M")
    report["requested_time_kst"] = stamp
    p = dict(PROJ="LCC", cmp="HSR", obs="ECHD", qcd="HSLP", grid="2", itv="5",
             tm_mode="m05", data0="RCM", level="C", map="R", dtm="m0", zoom_level="0",
             zoom_rate="2", zoom_x="0000000", zoom_y="0000000", auto_man="m", mode="H",
             umove="5", fmove="0", dmove="0", bmove="0", winnum="0", rand="10",
             size="600", an_frn="1", an_itv="1", ctrl="0", dataDtlCd="rdr_hsr_0",
             data1="h01", data2="hsr", data3="0", overlay="spr", color="C4",
             effect="N", height="600", ef="", legend="1",
             STARTX="-384032.28285233676", STARTY="4878817.500765007",
             ENDX="758967.7171476632", ENDY="3778150.834098339", ZOOMLVL="11",
             tm=stamp, tm_st=stamp, tm_ed=stamp, tm2=stamp)
    initial = metadata(p, "projection-discovery")
    projs = [s for s in strings(initial) if "+proj=" in s]
    if not projs:
        raise ValueError("No explicit PROJ definition returned; coordinates cannot safely be asserted")
    proj = projs[0]
    crs = CRS.from_user_input(proj)
    report["response_projection"] = proj
    if crs.is_geographic:
        raise ValueError("Expected projected metre coordinates")
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x, y = t.transform(*report["center_lon_lat"])
    report["projected_center"] = [x, y]
    p.update(STARTX=str(x-100000), STARTY=str(y+100000),
             ENDX=str(x+100000), ENDY=str(y-100000), ZOOMLVL="14")
    report["requested_region_params"] = dict(p)
    regional = metadata(p, "daejeon-region")
    links = list(dict.fromkeys(image_links(regional)))
    report["returned_image_urls"] = links
    if not links:
        raise ValueError("No image links in regional metadata")
    images = []
    for index, link in enumerate(links[:6]):
        raw = fetch(link)
        im = Image.open(io.BytesIO(raw))
        im.verify()
        im = Image.open(io.BytesIO(raw))
        suffix = (im.format or "png").lower()
        name = f"hsr_{stamp}_daejeon_{index}.{suffix}"
        (OUT / name).write_bytes(raw)
        images.append({"file": name, "bytes": len(raw), "size": list(im.size),
                       "sha256": hashlib.sha256(raw).hexdigest()})
    report["images"] = images
    report["status"] = "regional_images_downloaded_extent_requires_review"
    print("Regional images downloaded; inspect returned extent/projection before claiming coverage.")
try:
    main()
except Exception as e:
    report["status"] = "failed"
    report["error"] = safe(type(e).__name__ + ": " + str(e))
finally:
    save("report.json", report)
    print(safe(json.dumps(report, ensure_ascii=False, indent=2)), flush=True)
sys.exit(1 if report["status"] == "failed" else 0)
