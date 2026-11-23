# BEGIN: jeraldinekr-max | NOAA GFS regional forecast archive
"""Fetch one available NOAA GFS 0.25-degree regional forecast, with issue-time metadata."""
import argparse
import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://nomads.ncep.noaa.gov/cgi-bin/filter_gfs_0p25.pl"
def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="weather-data-downloads/gfs")
    p.add_argument("--cycle", help="UTC YYYYMMDDHH; defaults to latest 6h cycle at least 5h old")
    p.add_argument("--forecast-hour", type=int, default=6)
    a = p.parse_args()
    if a.forecast_hour not in (3, 6, 9, 12):
        p.error("forecast-hour must be 3, 6, 9 or 12")
    now = dt.datetime.now(dt.timezone.utc)
    if a.cycle:
        cycle = dt.datetime.strptime(a.cycle, "%Y%m%d%H").replace(tzinfo=dt.timezone.utc)
        if cycle.hour not in (0, 6, 12, 18):
            p.error("cycle must be 00/06/12/18 UTC")
    else:
        lagged = now - dt.timedelta(hours=5)
        cycle = lagged.replace(hour=(lagged.hour // 6) * 6, minute=0, second=0, microsecond=0)
    params = {
        "file": f"gfs.t{cycle:%H}z.pgrb2.0p25.f{a.forecast_hour:03d}",
        "dir": f"/gfs.{cycle:%Y%m%d}/{cycle:%H}/atmos",
        "leftlon": "120", "rightlon": "135", "toplat": "43", "bottomlat": "30",
        "var_CAPE": "on", "var_RH": "on", "var_TMP": "on",
        "var_UGRD": "on", "var_VGRD": "on", "var_APCP": "on",
        "lev_surface": "on", "lev_2_m_above_ground": "on",
        "lev_10_m_above_ground": "on", "lev_850_mb": "on", "lev_500_mb": "on",
    }
    url = BASE + "?" + urllib.parse.urlencode(params)
    dest = Path(a.output)
    dest.mkdir(parents=True, exist_ok=True)
    stem = f"gfs_{cycle:%Y%m%d%H}_f{a.forecast_hour:03d}_korea"
    target = dest / (stem + ".grib2")
    last_error = None
    for attempt in range(4):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "weather-platform-research/1.0"})
            with urllib.request.urlopen(request, timeout=150) as response:
                data = response.read(80 * 1024 * 1024 + 1)
            if not data.startswith(b"GRIB") or len(data) > 80 * 1024 * 1024 or len(data) < 100:
                raise ValueError("Invalid or unexpectedly large GRIB response")
            target.write_bytes(data)
            break
        except Exception as exc:
            last_error = str(exc)
            if attempt == 3:
                raise RuntimeError(f"GFS fetch failed after retries: {last_error}") from exc
            time.sleep(15 * (attempt + 1))
    metadata = {
        "model": "NOAA GFS 0.25 degree", "cycle_utc": cycle.isoformat(),
        "forecast_hour": a.forecast_hour,
        "valid_time_utc": (cycle + dt.timedelta(hours=a.forecast_hour)).isoformat(),
        "download_time_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "bounds": {"west": 120, "east": 135, "south": 30, "north": 43},
        "requested_variables": ["CAPE", "RH", "TMP", "UGRD", "VGRD", "APCP"],
        "size_bytes": target.stat().st_size,
        "source": "NOAA NOMADS GFS GRIB Filter",
        "note": "Forecast issue time must be respected to avoid future-data leakage.",
    }
    (dest / (stem + ".json")).write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(json.dumps(metadata, ensure_ascii=False))
if __name__ == "__main__":
    main()
# END: jeraldinekr-max | NOAA GFS regional forecast archive
