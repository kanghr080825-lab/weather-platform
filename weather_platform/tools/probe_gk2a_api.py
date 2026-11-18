#!/usr/bin/env python3
"""Probe KMA GK2A product metadata without modifying existing imagery files."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ENDPOINT = "https://apihub.kma.go.kr/api/typ01/url/sat_meta_list.php"
OUTPUT = Path("kma_probe/gk2a_metadata.json")


def main():
    key = os.environ.get("KMA_API_KEY", "").strip()
    if not key:
        print("KMA_API_KEY GitHub Secret is missing.", file=sys.stderr)
        return 2
    url = ENDPOINT + "?" + urllib.parse.urlencode({"disp": "1", "authKey": key})
    request = urllib.request.Request(url, headers={"User-Agent": "weather-platform-gk2a-probe/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            payload = response.read(5_000_001)
            content_type = response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        print(f"KMA metadata HTTP error: {exc.code}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"KMA metadata request failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    if len(payload) > 5_000_000:
        print("KMA metadata response exceeded 5 MB.", file=sys.stderr)
        return 1
    try:
        data = json.loads(payload.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        print(f"KMA response was not JSON (content type: {content_type}). Check API permissions.", file=sys.stderr)
        return 1
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved GK2A metadata: {OUTPUT} ({len(payload)} bytes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
