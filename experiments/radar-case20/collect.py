# BEGIN: jeraldinekr-max twenty-day native compressed radar acquisition
import os,json,pathlib,datetime,time,urllib.request,urllib.parse,urllib.error,gzip,hashlib,struct,shutil
selection=json.loads(pathlib.Path("experiments/radar-case20/selection.json").read_text())
segment=int(os.environ["SEGMENT"]);run=os.environ["GITHUB_RUN_ID"];attempt=os.environ.get("GITHUB_RUN_ATTEMPT","1")
root=pathlib.Path("radar-case20-batch");root.mkdir(exist_ok=True)
(root/"manifest.jsonl").touch()
key=os.environ["KMA_API_KEY"].strip()
dates=[d["date"].replace("-","") for d in selection["dates"]]
full_plan=[date+f"{h:02d}{m:02d}" for h in range(24) for m in range(0,60,10) for date in dates]
plan=[tm for tm in full_plan if int(tm[8:10])//6==segment]
assert len(full_plan)==2880 and len(plan)==720
today=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date().isoformat()
prior_done=set();prior_bytes=0;blocked=None
for path in pathlib.Path("previous").rglob("report.json"):
    r=json.loads(path.read_text())
    prior_done.update(r.get("cumulative_success_times",[]))
    if r.get("budget_day_kst")==today:prior_bytes+=r.get("batch_received_bytes",0)
    if r.get("provider_stop") and str(r.get("run_attempt","1"))==attempt:blocked=r["provider_stop"]
assert prior_done.issubset(set(full_plan))
session_cap=4*1024**3;batch_cap=1024**3;max_response=4*1024**2
rows=[];received=0;start=time.monotonic();reason="segment_complete"
if blocked:reason="previous_segment_provider_stop"
for tm in plan:
    if blocked:break
    if tm in prior_done:continue
    if prior_bytes+received+max_response>session_cap or received+max_response>batch_cap:
        reason="configured_transfer_budget";break
    if time.monotonic()-start>75*60:
        reason="bounded_batch_time";break
    row={"time_kst":tm,"product":"HSR","source":"rdr_cmp_file.php native PUB gzip","run_id":run,"attempt":attempt,"segment":segment,"attempts":[]}
    for retry in range(2):
        if received+max_response>batch_cap:break
        time.sleep(1.5)
        started=time.monotonic();retry_after=None
        try:
            params=urllib.parse.urlencode({"tm":tm,"data":"bin","cmp":"hsr","authKey":key})
            try:
                with urllib.request.urlopen("https://apihub.kma.go.kr/api/typ04/url/rdr_cmp_file.php?"+params,timeout=35) as response:
                    data=response.read(max_response+1);http=response.status
            except urllib.error.HTTPError as e:
                data=e.read(4096);http=e.code;retry_after=e.headers.get("Retry-After")
            received+=len(data)
            row["attempts"].append({"http":http,"received_bytes":len(data),"seconds":round(time.monotonic()-started,3)})
            if http==429 and retry==0:
                wait=max(60,int(retry_after)) if retry_after and retry_after.isdigit() else 60
                if wait<=120:
                    time.sleep(wait);continue
            if http in (401,403,429):
                body=data.decode("utf-8",errors="replace").replace(key,"[REDACTED]")
                blocked={"http":http,"time_kst":tm,"message":body[:1000],"retry_after":retry_after}
                row["status"]="provider_http_"+str(http);reason=row["status"];break
            if http!=200:
                row["status"]="http_"+str(http);continue
            if len(data)>max_response:
                row["status"]="oversize_response";break
            if data[:2]!=b"\x1f\x8b":
                row["status"]="not_gzip";continue
            raw=gzip.decompress(data)
            assert len(raw)==13282434
            assert raw[0]==1 and struct.unpack_from("<h",raw,1)[0]==5
            assert struct.unpack_from("<4h",raw,20)==(2305,2881,1,500)
            assert raw[18]==1 and raw[33]==1
            observed=datetime.datetime(*struct.unpack_from("<h5B",raw,3))
            created=datetime.datetime(*struct.unpack_from("<h5B",raw,10))
            assert observed.strftime("%Y%m%d%H%M")==tm
            name=tm[:8]+"/"+tm+".hsr.native.bin.gz"
            path=root/"raw"/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
            row.update(status="downloaded",file=name,gzip_bytes=len(data),decoded_bytes=len(raw),
                       gzip_sha256=hashlib.sha256(data).hexdigest(),sha256=hashlib.sha256(data).hexdigest(),
                       raw_sha256=hashlib.sha256(raw).hexdigest(),created_kst=created.isoformat(),validated="gzip CRC, full size, native product/grid/time header")
            break
        except Exception as e:row["attempts"].append({"error_type":type(e).__name__})
    row.setdefault("status","request_failed");rows.append(row)
    with (root/"manifest.jsonl").open("a") as f:f.write(json.dumps(row)+"\n")
    if len(rows)%20==0:print(json.dumps({"segment":segment,"processed":len(rows),"downloaded":sum(r["status"]=="downloaded" for r in rows),"received_bytes":received}),flush=True)
success={r["time_kst"] for r in rows if r["status"]=="downloaded"}
done=prior_done|success
report={"budget_day_kst":today,"run_id":run,"run_attempt":attempt,"segment":segment,"dates_kst":dates,"interval_minutes":10,
        "global_expected":2880,"segment_expected":720,"new_success":len(success),
        "cumulative_success":len(done),"cumulative_success_times":sorted(done),
        "batch_received_bytes":received,"prior_reported_received_bytes":prior_bytes,
        "provider_stop":blocked,"stop_reason":reason,"pending_segment":[t for t in plan if t not in done],
        "pending_all":[t for t in full_plan if t not in done],"complete":len(done)==2880,
        "selection_note":selection["selection_note"],"raw_preservation":"Original gzip payloads, no transformations; GitHub artifacts only."}
(root/"report.json").write_text(json.dumps(report,indent=2))
shard=0;size=0
for path in sorted((root/"raw").rglob("*.gz")):
    if size+path.stat().st_size>55*1024**2:shard+=1;size=0
    dest=pathlib.Path("shards")/f"part-{shard:02d}"/path.parent.name
    dest.mkdir(parents=True,exist_ok=True);size+=path.stat().st_size;shutil.move(str(path),str(dest/path.name))
assert shard<20
print(json.dumps({k:v for k,v in report.items() if k not in ["pending_all","pending_segment","cumulative_success_times"]}),flush=True)
# END: jeraldinekr-max twenty-day native compressed radar acquisition
