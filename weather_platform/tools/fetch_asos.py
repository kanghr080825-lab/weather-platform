"""기상청 API허브 지상관측(ASOS) 전국 시간자료를 기간으로 내려받는다.

사용 (PowerShell, 프로젝트 최상단에서):
    $env:KMA_API_KEY = "<API허브 인증키>"
    .venv\\Scripts\\python.exe -I weather_platform\\tools\\fetch_asos.py --start 2024010100
    .venv\\Scripts\\python.exe -I weather_platform\\tools\\fetch_asos.py --merge

동작
- 하루(24시간)씩 kma_sfctm3.php(기간 조회, stn=0 전국)로 받는다. 기간 조회가 자료를 주지 않으면
  그날은 kma_sfctm2.php(1시간 단위)로 24번 나눠 받는다. --api 로 한쪽만 쓰게 할 수도 있다.
- 받은 원본은 ASOS_data/raw/YYYY/MM/asos_YYYYMMDD.txt.gz 로 저장한다. 이미 있는 날은 건너뛰므로
  중간에 끊기거나 일일 호출 한도에 걸려도 같은 명령을 다시 실행하면 이어 받는다.
- --merge 는 원본을 월별 CSV(ASOS_data/csv/asos_YYYYMM.csv, 엑셀용 UTF-8 BOM)로 합친다.
  결측값(-9, -99 등 기상청 결측 표기)은 바꾸지 않고 그대로 둔다.
- 시각은 모두 한국시(KST)다. 인증키는 화면·파일 어디에도 남기지 않는다.
"""
import argparse
import csv
import datetime as dt
import gzip
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://apihub.kma.go.kr/api/typ01/url/"
KST = dt.timezone(dt.timedelta(hours=9))
ROOT = pathlib.Path(__file__).resolve().parents[2]
RETRY_HTTP = {429, 500, 502, 503, 504}


class AuthError(Exception):
    pass


class LimitError(Exception):
    pass


def kst_now_hour():
    # 관측 자료가 다 들어오도록 2시간 전 정시까지만 받는다 (GitHub 수집 워크플로와 같은 기준).
    return (dt.datetime.now(KST) - dt.timedelta(hours=2)).replace(minute=0, second=0, microsecond=0, tzinfo=None)


def parse_hour(text):
    return dt.datetime.strptime(text, "%Y%m%d%H")


def call(api, params, key, timeout=60):
    query = urllib.parse.urlencode({**params, "help": "0", "disp": "1", "authKey": key})
    req = urllib.request.Request(BASE + api + "?" + query, headers={"User-Agent": "weather-platform-asos-fetch/1.0"})
    for attempt in range(1, 5):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
            break
        except urllib.error.HTTPError as exc:
            body = exc.read(4096)
            if exc.code in (401, 403):
                raise AuthError(f"HTTP {exc.code}: {error_message(body)}")
            if exc.code == 429 and attempt == 4:
                raise LimitError("호출 한도 초과 (HTTP 429)")
            if exc.code not in RETRY_HTTP or attempt == 4:
                raise RuntimeError(f"HTTP {exc.code}: {error_message(body)}")
        except (TimeoutError, urllib.error.URLError) as exc:
            if attempt == 4:
                raise RuntimeError(f"네트워크 오류: {type(exc).__name__}")
        time.sleep(attempt * 10)
    text = body.decode("utf-8-sig", errors="replace")
    check_error_json(text)
    return text


def error_message(body):
    try:
        return json.loads(body.decode("utf-8-sig", errors="replace"))["result"]["message"]
    except Exception:
        return body[:200].decode("utf-8", errors="replace")


def check_error_json(text):
    head = text.lstrip()[:400]
    if not head.startswith("{") or '"result"' not in head:
        return
    try:
        result = json.loads(text)["result"]
    except (ValueError, KeyError, TypeError):
        return
    status, msg = result.get("status"), result.get("message", "")
    if status in (401, 403):
        raise AuthError(f"{status}: {msg}")
    if status == 429 or "한도" in msg or "초과" in msg:
        raise LimitError(f"{status}: {msg}")
    raise RuntimeError(f"API 오류 {status}: {msg}")


# ---------------------------------------------------------------- 응답 해석

def parse_response(text):
    """기상청 typ01 응답(JSON 목록 또는 # 머리말이 붙은 표 텍스트)을 dict 목록으로 바꾼다."""
    stripped = text.lstrip()
    if stripped.startswith("["):
        data = json.loads(stripped)
        return [r for r in data if isinstance(r, dict)]
    header, units, rows = None, None, []
    comments = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.startswith("#"):
            comments.append(line[1:].split())
            continue
        if header is None:
            header, units = header_from(comments)
        sep = "," if "," in line else None
        values = [v.strip() for v in line.split(sep)]
        while values and values[-1] in ("", "="):
            values.pop()
        if not values:
            continue
        names = header if header and len(header) >= len(values) else [f"C{i}" for i in range(len(values))]
        rows.append(dict(zip(names, values)))
    return rows


def header_from(comments):
    """'# YYMMDDHHMI STN WD WS GST GST ...' 줄과 바로 아래 단위 줄로 고유한 열 이름을 만든다."""
    for i, toks in enumerate(comments):
        if len(toks) > 3 and toks[1] in ("STN", "STN_ID"):
            units = comments[i + 1] if i + 1 < len(comments) and len(comments[i + 1]) == len(toks) else None
            names, seen = [], {}
            for j, name in enumerate(toks):
                name = "TM" if j == 0 else name
                if toks.count(toks[j]) > 1:
                    suffix = units[j] if units and units[j].strip("-") else str(seen.get(name, 0) + 1)
                    seen[name] = seen.get(name, 0) + 1
                    name = f"{name}_{suffix}"
                names.append(name)
            return names, units
    return None, None


# ---------------------------------------------------------------- 내려받기

def fetch_day(day, key, api_mode, sleep):
    start = day.strftime("%Y%m%d%H00")
    end = (day + dt.timedelta(hours=23)).strftime("%Y%m%d%H00")
    if api_mode in ("auto", "sfctm3"):
        text = call("kma_sfctm3.php", {"tm1": start, "tm2": end, "stn": "0"}, key)
        if parse_response(text):
            return text, "sfctm3"
        if api_mode == "sfctm3":
            raise RuntimeError("기간 조회(sfctm3)가 자료를 주지 않았습니다")
    parts = []
    for h in range(24):
        stamp = (day + dt.timedelta(hours=h)).strftime("%Y%m%d%H00")
        parts.append(call("kma_sfctm2.php", {"tm": stamp, "stn": "0"}, key))
        time.sleep(sleep)
    return "\n".join(parts), "sfctm2"


def raw_path(out, day):
    return out / "raw" / f"{day:%Y}" / f"{day:%m}" / f"asos_{day:%Y%m%d}.txt.gz"


def download(args):
    key = os.environ.get("KMA_API_KEY", "").strip()
    if not key:
        sys.exit("KMA_API_KEY 환경변수가 없습니다. PowerShell에서 $env:KMA_API_KEY = \"인증키\" 를 먼저 실행하세요.")
    start = parse_hour(args.start).replace(hour=0)
    last = parse_hour(args.end) if args.end else kst_now_hour()
    days = [start + dt.timedelta(days=i) for i in range((last.date() - start.date()).days + 1)]
    out = pathlib.Path(args.out)
    todo = [d for d in days if not raw_path(out, d).exists()]
    print(f"기간 {start:%Y-%m-%d} ~ {last:%Y-%m-%d %H}시 (KST), 전체 {len(days)}일, 받을 날 {len(todo)}일 → {out}")
    done = 0
    for day in todo:
        partial = day.date() == last.date()  # 마지막 날은 last 시각까지만 있으므로 다음 실행 때 다시 받는다
        try:
            text, used = fetch_day(day, key, args.api, args.sleep)
        except AuthError as exc:
            sys.exit(f"인증 실패 ({exc}). 인증키와 API허브의 '지상관측' 활용신청 승인 여부를 확인하세요.")
        except LimitError as exc:
            sys.exit(f"{day:%Y-%m-%d} 에서 멈춤: {exc}. 내일 같은 명령을 다시 실행하면 이어 받습니다. ({done}일 받음)")
        except RuntimeError as exc:
            print(f"  {day:%Y-%m-%d} 실패: {exc} — 건너뜀 (다시 실행하면 재시도)")
            continue
        rows = parse_response(text)
        path = raw_path(out, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        if partial:
            path = path.with_name(path.name.replace(".txt.gz", ".partial.txt.gz"))
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            fh.write(text)
        stations = len({r.get("STN") or r.get("STN_ID") for r in rows})
        done += 1
        print(f"  {day:%Y-%m-%d} {used}: {len(rows)}행, {stations}개 지점 ({done}/{len(todo)})", flush=True)
        time.sleep(args.sleep)
    print(f"완료: {done}일 저장. 월별 CSV로 합치려면 --merge 를 실행하세요.")


def merge(args):
    out = pathlib.Path(args.out)
    files = sorted((out / "raw").rglob("asos_*.txt.gz"))
    if not files:
        sys.exit(f"{out / 'raw'} 에 받은 자료가 없습니다.")
    by_month = {}
    for f in files:
        by_month.setdefault(f.name[5:11], []).append(f)
    (out / "csv").mkdir(parents=True, exist_ok=True)
    for month, group in sorted(by_month.items()):
        # 같은 날의 완전본이 있으면 partial 은 버린다
        full = {g.name[:13] for g in group if ".partial" not in g.name}
        group = [g for g in group if ".partial" not in g.name or g.name[:13] not in full]
        rows, cols, seen = [], [], set()
        for f in group:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for r in parse_response(fh.read()):
                    k = (r.get("TM"), r.get("STN") or r.get("STN_ID"))
                    if k in seen:
                        continue
                    seen.add(k)
                    rows.append(r)
                    cols.extend(c for c in r if c not in cols)
        rows.sort(key=lambda r: (str(r.get("TM")), str(r.get("STN") or r.get("STN_ID") or "").zfill(5)))
        path = out / "csv" / f"asos_{month}.csv"
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        print(f"  {path.name}: {len(rows)}행, {len(cols)}개 열")
    print(f"완료: {out / 'csv'}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", default="2024010100", help="시작 시각 KST YYYYMMDDHH (기본 2024010100)")
    p.add_argument("--end", default="", help="끝 시각 KST YYYYMMDDHH (기본: 지금부터 2시간 전 정시)")
    p.add_argument("--out", default=str(ROOT / "ASOS_data"), help="저장 폴더 (기본: 프로젝트/ASOS_data)")
    p.add_argument("--api", choices=["auto", "sfctm3", "sfctm2"], default="auto",
                   help="auto: 기간 조회 우선, 안 되면 1시간 조회 / sfctm3 / sfctm2")
    p.add_argument("--sleep", type=float, default=0.5, help="호출 사이 대기 초 (기본 0.5)")
    p.add_argument("--merge", action="store_true", help="받은 원본을 월별 CSV로 합치기만 한다")
    args = p.parse_args()
    merge(args) if args.merge else download(args)


if __name__ == "__main__":
    main()
