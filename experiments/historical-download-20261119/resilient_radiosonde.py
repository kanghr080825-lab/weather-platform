# BEGIN: jeraldinekr-max | resilient radiosonde experiment
"""Bounded Osan experiment. No application modules or database writes."""
import collections
import hashlib
import json
import os
import pathlib
import re
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path("radiosonde-stable-results")
ROOT.mkdir(exist_ok=True)
KEY = os.environ.get("KMA_API_KEY", "").strip()
FLAGS = ["surface", "standard_pressure", "temperature_significant", "wind_significant",
         "tropopause", "maximum_wind", "61616", "52525", "TTAA", "TTBB", "TTCC", "TTDD"]
LIMIT = 2_000_000

def parse(raw):
    for encoding in ("utf-8", "euc-kr"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            pass
    else:
        raise ValueError("undecodable_response")
    if KEY and KEY in text:
        raise ValueError("credential_in_response")
    lines = text.splitlines()
    if any(re.search(r"<html|<!doctype|<script", l, re.I) for l in lines):
        raise ValueError("html_error")
    rows = [re.split(r"\s+", l.strip()) for l in lines if re.match(r"^\s*\d", l)]
    header = None
    for line in lines:
        if line.lstrip().startswith("#"):
            fields = line.lstrip().lstrip("#").split()
            if "FLAG" in fields and "STN" in fields and (not rows or len(fields) == len(rows[0])):
                header = fields
    if not header:
        raise ValueError("unrecognised_header")
    if any(len(r) != len(header) for r in rows):
        raise ValueError("row_width_mismatch")
    if not any("#START" in l for l in lines):
        raise ValueError("unrecognised_envelope")
    for row in rows:
        if not re.fullmatch(r"[01YNyn]{12}", row[header.index("FLAG")]):
            raise ValueError("invalid_flag")
    stn_index = header.index("STN")
    if any(r[stn_index] != "47122" for r in rows):
        raise ValueError("unexpected_station")
    return text, header, rows

def analyse(raw):
    text, header, rows = parse(raw)
    fields = collections.Counter()
    patterns = {}
    flag_index = header.index("FLAG")
    ambiguous = collections.Counter()
    for row in rows:
        flag = row[flag_index]
        labels = [FLAGS[i] for i, c in enumerate(flag[:12]) if c.upper() in ("Y", "1")]
        group = patterns.setdefault(flag, dict(rows=0, categories=labels, missing_by_field={}))
        group["rows"] += 1
        for name, value in zip(header, row):
            if name in ("STN", "FLAG") or name.startswith(("TM", "YY")):
                continue
            # -9/-99 can be real temperatures or heights: never automatically call them missing.
            if value in ("NA", "NaN", "null") or re.fullmatch(r"-9{3,4}(?:\.0+)?", value):
                fields[name] += 1
                group["missing_by_field"][name] = group["missing_by_field"].get(name, 0) + 1
            elif re.fullmatch(r"-9{1,2}(?:\.0+)?", value):
                ambiguous[name] += 1
    return dict(rows=len(rows), header=header, missing_marker_cells=sum(fields.values()),
                missing_by_field=dict(fields), ambiguous_minus9_or_minus99=dict(ambiguous),
                by_flag=patterns,
                interpretation="Source missing markers grouped by reporting FLAG; not transport loss. Expected fields per FLAG not assumed; unresolved missing causes remain unknown.")

def collect(stamp, seed=None):
    target = ROOT / (stamp + "_47122.txt")
    info = dict(time_utc=stamp, station="47122", attempts=[], status="pending")
    if not target.exists() and seed and seed.exists():
        raw = seed.read_bytes()
        _, _, rows = parse(raw)
        if rows:
            target.write_bytes(raw)
            info["seed_provenance"] = "run 44443964819 / upper_historical_47122.txt"
    if target.exists():
        raw = target.read_bytes()
        if parse(raw)[2]:
            info.update(status="cached", analysis=analyse(raw), sha256=hashlib.sha256(raw).hexdigest())
            return info
    params = dict(tm=stamp, stn="47122", pa="0", help="1", authKey=KEY)
    request = urllib.request.Request(
        "https://apihub.kma.go.kr/api/typ01/url/upp_temp.php?" + urllib.parse.urlencode(params),
        headers={"User-Agent": "weather-platform-resilient-radiosonde/1.0"})
    for attempt in range(1, 4):
        event = dict(attempt=attempt)
        info["attempts"].append(event)
        retry = True
        try:
            with urllib.request.urlopen(request, timeout=50) as response:
                raw = response.read(LIMIT + 1)
                event["http"] = response.status
            if len(raw) > LIMIT:
                raise ValueError("size_limit")
            analysis = analyse(raw)
            event["rows"] = analysis["rows"]
            if analysis["rows"]:
                temp = target.with_suffix(".tmp")
                temp.write_bytes(raw)
                temp.replace(target)
                info.update(status="downloaded", analysis=analysis, sha256=hashlib.sha256(raw).hexdigest())
                return info
            # Keep empty responses for evidence, but never cache them as a successful sounding.
            (ROOT / (stamp + "_empty_attempt" + str(attempt) + ".txt")).write_bytes(raw)
            info["status"] = "empty_observation_response"
        except urllib.error.HTTPError as exc:
            event["http"] = exc.code
            retry = exc.code in (408, 429, 500, 502, 503, 504)
            info["status"] = "http_failure"
        except (TimeoutError, urllib.error.URLError) as exc:
            event["error_type"] = type(exc).__name__
            info["status"] = "transport_failure"
        except ValueError as exc:
            event["validation_error"] = str(exc)
            info["status"] = "invalid_response"
            retry = False
        if not retry:
            break
        if attempt < 3:
            delay = 5 * (2 ** (attempt - 1))
            event["backoff_seconds"] = delay
            time.sleep(delay)
    return info

def main():
    if not KEY:
        raise SystemExit("Missing GitHub Secret KMA_API_KEY")
    results = [
        collect("202507150000", pathlib.Path("seed/upper_historical_47122.txt")),
        collect("202507151200")]
    cached = [r for r in results if r["status"] in ("downloaded", "cached")]
    # Exercise restart behaviour against actual validated data, with no further API call.
    checks = []
    for row in cached:
        repeated = collect(row["time_utc"])
        checks.append(dict(time_utc=row["time_utc"], status=repeated["status"],
                           no_network_attempts=not repeated["attempts"],
                           same_sha256=repeated["sha256"] == row["sha256"]))
    report = dict(results=results, restart_checks=checks,
        expected_soundings=2, obtained_soundings=len(cached),
        unresolved_slots=[r["time_utc"] for r in results if r not in cached],
        missing_rule="Conservative source marker candidates: -999/-9999 (.0 included), NA/NaN/null. -9 and -99 are ambiguous; no automatic zero filling.",
        limitations="FLAG describes level/message membership, not an outage code. Missing source values do not prove collection loss. Empty responses do not establish no launch.",
        seed_required=True)
    (ROOT/"report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
        f.write("Osan 2025-07-15 00/12 UTC\n\nObtained soundings: "+str(len(cached))+"/2\n\n")
        for row in results:
            f.write("- "+row["time_utc"]+": "+row["status"]+"; rows="+str(row.get("analysis",{}).get("rows"))+"\n")
        f.write("\n"+report["missing_rule"]+"\n\n"+report["limitations"])
    if len(cached) != 2:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
# END: jeraldinekr-max | resilient radiosonde experiment
