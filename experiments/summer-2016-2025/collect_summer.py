# BEGIN: jeraldinekr-max | ten summers national observations
"""2016-2025 JJA in KST. Preserve upstream bytes; auth stays in Actions Secrets."""
import calendar,collections,concurrent.futures,datetime as dt,gzip,hashlib,json,os,pathlib,re,threading,time,urllib.error,urllib.parse,urllib.request,zipfile
YEAR=int(os.environ["COLLECT_YEAR"])
KEY=os.environ["KMA_API_KEY"].strip()
OUT=pathlib.Path("summer-"+str(YEAR));OUT.mkdir(exist_ok=True)
KST=dt.timezone(dt.timedelta(hours=9));UTC=dt.timezone.utc
DEADLINE=time.monotonic()+52*60
MAX_RAW_YEAR=160*1024*1024
MAX_RESPONSE=16*1024*1024
gate=threading.Lock()
raw_total=0
abort=threading.Event()
log=[]
def jobs():
    start=dt.datetime(YEAR,6,1,tzinfo=KST)
    end=dt.datetime(YEAR,9,1,tzinfo=KST)
    # Four standard/special six-hourly slots, selected by their KST season.
    t=start.astimezone(UTC).replace(hour=18)
    while t<start.astimezone(UTC):t+=dt.timedelta(hours=6)
    while t<end.astimezone(UTC):
        stamp=t.strftime("%Y%m%d%H%M")
        yield dict(dataset="radiosonde",id=stamp,timezone="UTC",endpoint="upp_temp.php",params=dict(tm=stamp,stn="0",pa="0",help="1"))
        t+=dt.timedelta(hours=6)
    for day in range(92):
        t=start+dt.timedelta(days=day)
        # Preserve day boundary inclusion; duplicates across adjacent days must be deduplicated in ML.
        yield dict(dataset="lightning",id=t.strftime("%Y%m%d"),timezone="Asia/Seoul",endpoint="lgt_kma_nx1.php",params=dict(tm1=t.strftime("%Y%m%d0000"),tm2=(t+dt.timedelta(days=1)).strftime("%Y%m%d0000"),help="1"))
def validate(raw,job):
    if not raw or len(raw)>MAX_RESPONSE:raise ValueError("empty_or_size_limit")
    if KEY.encode() in raw:raise ValueError("credential_in_body")
    text=raw.decode("euc-kr",errors="replace")
    if re.search(r"<html|<!doctype|<script",text,re.I) or text.lstrip().startswith(("{","[")):raise ValueError("not_observation_text")
    if "#START" not in text or "STN" not in text and job["dataset"]=="radiosonde":raise ValueError("unrecognised_envelope")
    rows=[re.split(r"\s+",l.strip()) for l in text.splitlines() if re.match(r"^\s*\d",l)]
    widths=sorted(set(map(len,rows)))
    if len(widths)>1:raise ValueError("inconsistent_row_width")
    header=[]
    for l in text.splitlines():
        fields=l.lstrip("# ").split()
        if l.startswith("#") and rows and len(fields)==len(rows[0]) and ("FLAG" in fields or "LAT" in fields):header=fields
    missing=collections.Counter()
    if job["dataset"]=="radiosonde" and rows:
        if not header or "STN" not in header or "FLAG" not in header:raise ValueError("unknown_upper_schema")
        ti=header.index("YYMMDDHHMI") if "YYMMDDHHMI" in header else header.index("TM")
        if any(row[ti]!=job["id"] for row in rows):raise ValueError("timestamp_mismatch")
    for row in rows:
        for i,value in enumerate(row):
            if re.fullmatch(r"-9{3,4}(?:\.0+)?",value):
                missing[header[i] if header else "column_"+str(i+1)]+=1
    return dict(rows=len(rows),columns=header,row_widths=widths,missing_marker_cells=sum(missing.values()),missing_by_field=dict(missing))
def collect(job):
    global raw_total
    result={k:job[k] for k in ("dataset","id","timezone","endpoint")}
    result["params"]=job["params"];result["attempts"]=[]
    result["status"]="pending"
    if abort.is_set() or time.monotonic()>DEADLINE:
        result["status"]="not_attempted_budget";return result
    request=urllib.request.Request("https://apihub.kma.go.kr/api/typ01/url/"+job["endpoint"]+"?"+urllib.parse.urlencode(dict(job["params"],authKey=KEY)),headers={"User-Agent":"weather-platform-summer-archive/1.0"})
    for attempt in range(1,3):
        event=dict(attempt=attempt);result["attempts"].append(event)
        try:
            with urllib.request.urlopen(request,timeout=35) as response:
                raw=response.read(MAX_RESPONSE+1);event["http"]=response.status
            stats=validate(raw,job)
            if not stats["rows"]:
                result.update(status="valid_empty_response",analysis=stats)
                # A valid empty event interval is not a proven absence of observations.
            else:result.update(status="downloaded",analysis=stats)
            with gate:
                if raw_total+len(raw)>MAX_RAW_YEAR:
                    abort.set();result["status"]="not_saved_size_budget";return result
                raw_total+=len(raw)
            relative=pathlib.Path(job["dataset"])/(job["id"]+".txt.gz")
            target=OUT/relative;target.parent.mkdir(exist_ok=True)
            with target.open("wb") as f:
                with gzip.GzipFile(filename="",mode="wb",fileobj=f,mtime=0) as z:z.write(raw)
            result.update(file=relative.as_posix(),raw_bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),gzip_sha256=hashlib.sha256(target.read_bytes()).hexdigest())
            break
        except urllib.error.HTTPError as exc:
            event["http"]=exc.code;result["status"]="http_error"
            if exc.code in (401,403,429):abort.set();break
            if exc.code not in (408,500,502,503,504):break
        except (urllib.error.URLError,TimeoutError) as exc:
            event["error_type"]=type(exc).__name__;result["status"]="transport_error"
        except ValueError as exc:
            event["validation_error"]=str(exc);result["status"]="invalid_response";break
        if attempt<2 and not abort.is_set() and time.monotonic()<DEADLINE:time.sleep(3)
    return result
def main():
    all_jobs=list(jobs())
    # Interleave archive types instead of postponing one until the other finishes.
    upper=[j for j in all_jobs if j["dataset"]=="radiosonde"]
    light=[j for j in all_jobs if j["dataset"]=="lightning"]
    ordered=[]
    for i,day in enumerate(light):
        ordered.extend(upper[4*i:4*i+4]);ordered.append(day)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            for result in pool.map(collect,ordered):
                log.append(result)
                with (OUT/"manifest.jsonl").open("a",encoding="utf-8") as f:f.write(json.dumps(result,ensure_ascii=False)+"\n")
                if len(log)%20==0:print(json.dumps(dict(year=YEAR,processed=len(log),planned=len(ordered),status_counts=dict(collections.Counter(r["status"] for r in log)))),flush=True)
    finally:
        counts=collections.Counter(r["status"] for r in log)
        summary=dict(year=YEAR,season="June-August, selected in Asia/Seoul",coverage="national (stn=0), upper six-hourly regular/special slots; lightning full-day intervals",
            planned_requests=len(ordered),processed=len(log),status_counts=dict(counts),raw_bytes=raw_total,
            observation_rows_by_dataset={d:sum(r.get("analysis",{}).get("rows",0) for r in log if r["dataset"]==d) for d in ("radiosonde","lightning")},
            unresolved=[dict(dataset=r["dataset"],id=r["id"],status=r["status"]) for r in log if r["status"]!="downloaded"],
            missing_definition="-999/-9999 numeric marker candidates, not final QC; preserve flags. -9/-99 not automatically missing.",
            limitations="Empty radiosonde is not success; zero lightning events cannot prove complete coverage. Lightning day boundaries can overlap: deduplicate exact original events when assembling ML data. Requests not logged are not collected.",
            complete_nonempty=(len(log)==len(ordered) and counts["downloaded"]==len(ordered)))
        (OUT/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(summary,ensure_ascii=False),flush=True)
        with zipfile.ZipFile(str(OUT)+".zip","w",zipfile.ZIP_STORED) as archive:
            for path in OUT.rglob("*"):
                if path.is_file():archive.write(path,path.relative_to(OUT))
        archive_path=pathlib.Path(str(OUT)+".zip")
        if archive_path.stat().st_size>24*1024*1024:
            raise RuntimeError("Compressed transport exceeds 24MiB free-storage budget; do not upload")

if __name__ == '__main__':
    main()
# END: jeraldinekr-max | ten summers national observations
