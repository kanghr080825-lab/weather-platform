# BEGIN: jeraldinekr-max | historical lightning backfill
"""Download KMA lightning observations in bounded KST intervals."""
import argparse
import datetime as dt
import gzip
import json
import os
import pathlib
import re
import time
import urllib.error
import urllib.parse
import urllib.request

KST = dt.timezone(dt.timedelta(hours=9))
ENDPOINT = "https://apihub.kma.go.kr/api/typ01/url/lgt_kma_nx1.php"

def parse_time(value):
    return dt.datetime.strptime(value, "%Y%m%d%H%M").replace(tzinfo=KST)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True, help="KST YYYYMMDDHHMM")
    parser.add_argument("--end", required=True, help="KST YYYYMMDDHHMM, exclusive")
    parser.add_argument("--chunk-minutes", type=int, default=60)
    parser.add_argument("--output", default="weather-data-downloads/lightning")
    parser.add_argument("--max-requests", type=int, default=168)
    args = parser.parse_args()
    key = os.getenv("KMA_API_KEY", "").strip()
    if not key:
        raise SystemExit("KMA_API_KEY secret is missing")
    start, end = parse_time(args.start), parse_time(args.end)
    if not start < end or not 1 <= args.chunk_minutes <= 1440:
        raise SystemExit("Invalid interval or chunk size")
    total = int((end-start).total_seconds() / 60)
    if (total + args.chunk_minutes - 1) // args.chunk_minutes > args.max_requests:
        raise SystemExit("Interval exceeds max-requests safety limit")
    out = pathlib.Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    manifest = []
    current = start
    while current < end:
        stop = min(current + dt.timedelta(minutes=args.chunk_minutes), end)
        # API tm2 is inclusive; subtract one minute to avoid boundary duplication.
        last = stop - dt.timedelta(minutes=1)
        params = {"tm1": current.strftime("%Y%m%d%H%M"),
                  "tm2": last.strftime("%Y%m%d%H%M"), "authKey": key}
        request = urllib.request.Request(ENDPOINT + "?" + urllib.parse.urlencode(params),
                                         headers={"User-Agent": "weather-platform-lightning-backfill/1.0"})
        raw = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    raw = response.read(16 * 1024 * 1024 + 1)
                break
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt == 2:
                    raise RuntimeError("KMA request failed for " + current.isoformat()) from exc
                time.sleep(3 * (attempt + 1))
        if len(raw) > 16 * 1024 * 1024:
            raise RuntimeError("Response too large; reduce chunk-minutes")
        decoded = raw.decode("utf-8-sig", errors="replace")
        if re.search(r"(?i)(invalid auth|service key|인증.*오류|접근.*거부|<html)", decoded[:2048]):
            raise RuntimeError("KMA returned an API error; stopping")
        filename = "lightning_" + current.strftime("%Y%m%d%H%M") + "_" + stop.strftime("%Y%m%d%H%M") + ".txt.gz"
        with gzip.open(out / filename, "wb", compresslevel=6) as fp:
            fp.write(raw)
        manifest.append({"start_kst": current.isoformat(), "end_exclusive_kst": stop.isoformat(),
                         "file": filename, "bytes": len(raw), "lines": len(decoded.splitlines())})
        print(current.isoformat(), "->", stop.isoformat(), "bytes", len(raw), flush=True)
        current = stop
        time.sleep(0.5)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Saved", len(manifest), "chunks")

if __name__ == "__main__":
    main()
# END: jeraldinekr-max | historical lightning backfill
