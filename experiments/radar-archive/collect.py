# BEGIN: jeraldinekr-max resumable summer HSR acquisition
import os,json,pathlib,datetime,time,urllib.request,urllib.parse,urllib.error,gzip,hashlib,struct,array,sys,collections
root=pathlib.Path("radar-batch");root.mkdir(exist_ok=True)
(root/"manifest.jsonl").touch()
state_path=pathlib.Path("experiments/radar-archive/progress.json")
state=json.loads(state_path.read_text()) if state_path.exists() else {}
repair_path=pathlib.Path("experiments/radar-archive/repairs_verified.json")
recovered={r["requested_time_kst"] for r in json.loads(repair_path.read_text()).get("frames",[])} if repair_path.exists() else set()
tz=datetime.timezone(datetime.timedelta(hours=9))
today=datetime.datetime.now(tz).date().isoformat()
used=state.get("daily_bytes",0) if state.get("budget_day_kst")==today else 0
# Keep headroom for earlier API calls whose account-wide usage is unavailable.
limit=3*1024**3; reserve=14*1024**2
# Preserve the older archive cursor while prioritizing the agreed five summers.
legacy_resume=state.get("legacy_2016_2020_resume_kst")
previous=state.get("next_time_kst","2016-06-01T00:00:00")
if datetime.datetime.fromisoformat(previous).year<2021:
    legacy_resume=previous
    previous="2021-06-01T00:00:00"
tm=datetime.datetime.fromisoformat(previous)
key=os.environ["KMA_API_KEY"].strip()
start=time.monotonic(); rows=[]; transfer=0; stored=0; reason="complete"
while tm.year<=2025:
    if tm.month not in (6,7,8):
        tm=datetime.datetime(tm.year+1,6,1);continue
    if used+transfer+reserve>limit:reason="configured_daily_transfer_budget";break
    if time.monotonic()-start>40*60:reason="batch_time_budget";break
    if stored>75*1024**2:reason="artifact_size_budget";break
    stamp=tm.strftime("%Y%m%d%H%M")
    r={"requested_time_kst":stamp,"product":"HSR","qcd":"MSK","encoding":"little-endian signed int16 grid, first 4 bytes nx,ny","attempts":[]}
    for attempt in range(2):
        if used+transfer+reserve>limit:break
        params={"tm":stamp,"cmp":"HSR","qcd":"MSK","obs":"ECHO","map":"HB","disp":"B","authKey":key}
        url="https://apihub.kma.go.kr/api/typ01/cgi-bin/url/nph-rdr_cmp1_api?"+urllib.parse.urlencode(params)
        data=b""
        try:
            try:
                with urllib.request.urlopen(url,timeout=45) as response:
                    data=response.read(reserve+1);http=response.status
            except urllib.error.HTTPError as e:
                http=e.code;data=e.read(10000)
            transfer+=len(data);r["attempts"].append({"http":http,"received_bytes":len(data)})
            if http in (401,403,429):
                reason="provider_http_"+str(http);r["status"]=reason;break
            if http!=200:continue
            if len(data)>reserve:r["status"]="oversize_response";break
            if len(data)<4:r["status"]="empty_response";continue
            nx,ny=struct.unpack("<hh",data[:4])
            if nx<=0 or ny<=0 or len(data)!=4+2*nx*ny:
                r["status"]="invalid_grid";continue
            vals=array.array("h",data[4:])
            if sys.byteorder!="little":vals.byteswap()
            counts=collections.Counter(vals)
            missing=counts.get(-30000,0);noecho=counts.get(-25000,0)
            compressed=gzip.compress(data,compresslevel=1,mtime=0)
            fname=stamp+".hsr.grid.bin.gz";(root/fname).write_bytes(compressed)
            stored+=len(compressed)
            r.update(status="downloaded",file=fname,nx=nx,ny=ny,cells=nx*ny,source_bytes=len(data),gzip_bytes=len(compressed),sha256=hashlib.sha256(data).hexdigest(),gzip_sha256=hashlib.sha256(compressed).hexdigest(),outside_coverage_cells=missing,no_echo_cells=noecho,other_negative_cells=sum(c for v,c in counts.items() if v<0 and v not in (-30000,-25000)),value_unit="dBZ*100; do not turn outside-coverage sentinel into no-rain")
            break
        except Exception as e:r["attempts"].append({"error_type":type(e).__name__})
    r.setdefault("status","request_failed");rows.append(r)
    with (root/"manifest.jsonl").open("a") as f:f.write(json.dumps(r)+"\n")
    print(json.dumps({k:r.get(k) for k in ("requested_time_kst","status","gzip_bytes","outside_coverage_cells")}),flush=True)
    if reason.startswith("provider_http"):break
    # Failures are retained for explicit repair, never treated as no precipitation.
    tm+=datetime.timedelta(minutes=10)
progress={"scope":"PHASE 1: 2021-2025 June-August KST, HSR MSK 10-minute grid","legacy_2016_2020_resume_kst":legacy_resume,"phase_2":"Resume 2016-2020 after five-year benchmark","next_time_kst":tm.isoformat(),"budget_day_kst":today,"daily_bytes":used+transfer,"last_batch_bytes":transfer,"last_batch_requests":sum(len(r["attempts"]) for r in rows),"last_batch_success":sum(r["status"]=="downloaded" for r in rows),"last_batch_failed":[r["requested_time_kst"] for r in rows if r["status"]!="downloaded"],"stop_reason":reason,"prior_failed":[t for t in state.get("prior_failed",[])+state.get("last_batch_failed",[]) if t not in recovered],"last_run":os.environ.get("GITHUB_RUN_ID"),"complete":tm.year>2025}
(root/"progress.json").write_text(json.dumps(progress,indent=2))
(root/"README.txt").write_text("Losslessly gzipped original HSR grid responses. All grid files start with int16 nx,ny followed by nx*ny signed int16 values in row-major order from lower left. Values dBZ*100. -30000 outside radar coverage; -25000 no echo. Negative numerical reflectivity can be valid; other negatives are not automatically missing. Request timestamps KST; actual arrival latency must be separately measured. Phase 1 prioritizes 2021-2025 summers; 2016-2020 remains phase 2. This is a partial batch, not a complete archive.")
print(json.dumps(progress),flush=True)
# END: jeraldinekr-max resumable summer HSR acquisition
