#!/usr/bin/env python3
"""Check the legacy GK2A Level-1B basic observation listing API."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://apihub.kma.go.kr/api/typ05/api/GK2A/LE1B/IR105/KO/list"
OUT = Path("kma_probe/gk2a_basic_observation.json")

def main():
    key = os.environ.get("KMA_API_KEY", "").strip()
    if not key:
        print("Missing KMA_API_KEY", file=sys.stderr)
        return 2
    params = {"sDate": "202210272350", "eDate": "202210280000", "format": "json", "authKey": key}
    url = BASE + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": "weather-platform/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            payload = response.read(1_000_001)
            content_type = response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        print(f"GK2A basic observation HTTP {exc.code}; verify API approval and endpoint.", file=sys.stderr)
        return 1
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"GK2A request failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    if len(payload) > 1_000_000:
        print("Response exceeds safe test limit", file=sys.stderr)
        return 1
    try:
        data = json.loads(payload.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        print(f"Unexpected response (content-type: {content_type}); no body printed to protect credentials.", file=sys.stderr)
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"GK2A basic observation listing response saved ({len(payload)} bytes).")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
