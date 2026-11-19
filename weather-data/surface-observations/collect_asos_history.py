# BEGIN: jeraldinekr-max | reusable nationwide ASOS archive backfill
"""Download a bounded date range of nationwide hourly ASOS observations.

Example: python weather-data/surface-observations/collect_asos_history.py --start 2021-11-19 --end 2021-11-25
Requires KMA_API_KEY; uses one API call per hour. No model training or main changes.
"""
import argparse
import datetime as dt
import gzip
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--start", required=True, help="YYYY-MM-DD inclusive, KST")
    p.add_argument("--end", required=True, help="YYYY-MM-DD inclusive, KST")
    p.add_argument("--output", default="weather-data-downloads/surface-observations")
    p.add_argument("--delay", type=float, default=0.5)
    args = p.parse_args()
    key = os.environ.get("KMA_API_KEY")
    if not key:
        raise SystemExit("Missing KMA_API_KEY secret")
    start = dt.date.fromisoformat(args.start)
    end = dt.date.fromisoformat(args.end)
    days = (end - start).days + 1
    if not 1 <= days <= 7:
        raise SystemExit("Choose a 1-7 day chunk to limit API usage and job runtime")
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    summary = {"start_kst": args.start, "end_kst": args.end, "success_hours": 0,
               "failed_hours": [], "record_count": 0, "stations": []}
    stations = set()
    for d in range(days):
        day = start + dt.timedelta(days=d)
        filename = out / f"asos_{day:%Y%m%d}.jsonl.gz"
        with gzip.open(filename, "wt", encoding="utf-8") as f:
            for hour in range(24):
                stamp = f"{day:%Y%m%d}{hour:02d}00"
                url = "https://apihub.kma.go.kr/api/typ01/url/kma_sfctm2.php?" + urlencode(
                    {"tm": stamp, "stn": "0", "help": "0", "disp": "1", "authKey": key})
                records = None
                for attempt in range(3):
                    try:
                        with urlopen(Request(url, headers={"User-Agent": "weather-platform-backfill/1.0"}), timeout=40) as response:
                            raw = response.read(4 * 1024 * 1024 + 1)
                        if len(raw) > 4 * 1024 * 1024:
                            raise ValueError("Oversize API response")
                        obj = json.loads(raw.decode("utf-8-sig"))
                        if not isinstance(obj, list):
                            raise ValueError("Expected JSON list")
                        records = [r for r in obj if isinstance(r, dict) and str(r.get("TM")) == stamp and r.get("STN_ID") is not None]
                        if not records:
                            raise ValueError("No valid station observations")
                        break
                    except (HTTPError, URLError, TimeoutError, ValueError, UnicodeError) as exc:
                        print(f"Retry {stamp} attempt {attempt+1}: {type(exc).__name__}", flush=True)
                        time.sleep(2 * (attempt + 1))
                if records is None:
                    summary["failed_hours"].append(stamp)
                else:
                    for r in records:
                        f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
                        stations.add(str(r["STN_ID"]))
                    summary["success_hours"] += 1
                    summary["record_count"] += len(records)
                time.sleep(max(args.delay, 0))
    summary["stations"] = sorted(stations)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "stations"}, ensure_ascii=False))
    if summary["failed_hours"]:
        raise SystemExit("Partial download: inspect summary.json and retry failed hours")


if __name__ == "__main__":
    main()
# END: jeraldinekr-max | reusable nationwide ASOS archive backfill
