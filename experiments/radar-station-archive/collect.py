# BEGIN: jeraldinekr-max national station radar archive collector
import os,json,pathlib,datetime,time,urllib.request,urllib.parse,urllib.error,gzip,hashlib,csv,io,collections,math
root=pathlib.Path("radar-station-batch");root.mkdir(exist_ok=True)
scope=json.loads(pathlib.Path("experiments/radar-station-archive/station_scope.json").read_text())
stations={m["year_month"]:set(m["stations"]) for m in scope["months"]}
state_path=pathlib.Path("experiments/radar-station-archive/progress.json")
state=json.loads(state_path.read_text()) if state_path.exists() else {}
today=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date().isoformat()
used_bytes=state.get("daily_bytes",0) if state.get("budget_day_kst")==today else 0
used_calls=state.get("daily_calls",0) if state.get("budget_day_kst")==today else 0
tm=datetime.datetime.fromisoformat(state.get("next_time_kst","2016-06-01T00:00:00"))
products=scope.get("products",["HSR"]);pi=products.index(state.get("next_product","HSR")) if state.get("next_product","HSR") in products else 0
key=os.environ["KMA_API_KEY"].strip()
start=time.monotonic();rows=[];received=0;calls=0;stored=0;selected_count=0;consecutive_unusable=0;reason="complete"
feature=gzip.open(root/"selected_station_radar.csv.gz","wt",encoding="utf-8",newline="")
writer=csv.writer(feature)
writer.writerow(["time_kst","source_time_code","time_decoding","station","product","qcd","echo_source","echo_value","echo_unit","height_source_m","coverage_state"])
try:
 while tm.year<=2025:
    if tm.month not in (6,7,8):tm=datetime.datetime(tm.year+1,6,1);continue
    if used_bytes+received+2*1024**2>256*1024**2:reason="configured_station_transfer_budget";break
    if used_calls+calls>=15000:reason="configured_daily_request_budget";break
    if time.monotonic()-start>40*60:reason="batch_time_budget";break
    if stored>65*1024**2:reason="artifact_size_budget";break
    stamp=tm.strftime("%Y%m%d%H%M");product=products[pi]
    r={"requested_time_kst":stamp,"product":product,"qcd":"EXT","attempts":[]}
    for attempt in range(2):
        p={"tm":stamp,"qcd":"EXT","cmp":product,"help":1,"authKey":key}
        url="https://apihub.kma.go.kr/api/typ01/cgi-bin/url/nph-rdr_cmp_aws_all_pt_data?"+urllib.parse.urlencode(p)
        calls+=1
        try:
            try:
                with urllib.request.urlopen(url,timeout=35) as resp:b=resp.read(2*1024**2+1);http=resp.status
            except urllib.error.HTTPError as e:http=e.code;b=e.read(10000)
            received+=len(b);r["attempts"].append({"http":http,"received_bytes":len(b)})
            if http in (401,403,429):reason="provider_http_"+str(http);r["status"]=reason;break
            if http!=200:continue
            if len(b)>2*1024**2:r["status"]="oversize_response";break
            try:text=b.decode("utf-8")
            except UnicodeDecodeError:text=b.decode("cp949")
            if not text.startswith("#START"):r["status"]="unexpected_text_response";continue
            records=list(csv.reader(line for line in text.splitlines() if line.strip() and not line.startswith("#")))
            name="raw/"+stamp[:8]+"/"+stamp+"."+product+".txt.gz"
            path=root/name;path.parent.mkdir(parents=True,exist_ok=True)
            compressed=gzip.compress(b,compresslevel=6,mtime=0);path.write_bytes(compressed);stored+=len(compressed)
            r.update(file=name,sha256=hashlib.sha256(b).hexdigest(),gzip_sha256=hashlib.sha256(compressed).hexdigest(),raw_rows=len(records),gzip_bytes=len(compressed))
            if not records:r["status"]="valid_empty_response";break
            if any(len(row)!=7 for row in records):r["status"]="invalid_schema";break
            canonical=int(stamp);wrapped=canonical%(2**32);signed=wrapped if wrapped<2**31 else wrapped-2**32
            if any(int(row[0].strip()) not in (canonical,wrapped,signed) for row in records):r["status"]="time_code_mismatch";break
            if any(row[2].strip()!=product or row[3].strip()!="EXT" for row in records):r["status"]="product_mismatch";break
            ids=[int(row[1].strip()) for row in records]
            if len(ids)!=len(set(ids)):r["status"]="duplicate_station_ids";break
            counts=collections.Counter();active=stations[stamp[:6]]
            for row in records:
                sid=int(row[1]);echo=float(row[4]);height=float(row[5])
                if not math.isfinite(echo):counts["invalid_numeric"]+=1;continue
                if echo==-300:coverage="outside_coverage";value=""
                elif echo==-250:coverage="no_echo";value=0.0 if product=="HSP" else ""
                elif echo>=0 or product=="HSR":coverage="echo";value=echo
                else:coverage="other_negative_value";value=""
                counts[coverage]+=1
                if sid in active:
                    encoding="canonical" if int(row[0])==canonical else ("signed32_recovered_from_validated_request" if int(row[0])<0 else "unsigned32_recovered_from_validated_request")
                    writer.writerow([tm.isoformat()+"+09:00",row[0].strip(),encoding,sid,product,"EXT",row[4].strip(),value,"dBZ" if product=="HSR" else "mm/h",row[5].strip(),coverage])
                    selected_count+=1;counts["selected_station_rows"]+=1
            r.update(status="downloaded",station_count=len(ids),quality_counts=dict(counts),absent_target_stations=sorted(active-set(ids)))
            break
        except Exception as e:r["attempts"].append({"error_type":type(e).__name__})
    r.setdefault("status","request_failed");rows.append(r)
    with (root/"manifest.jsonl").open("a") as f:f.write(json.dumps(r)+"\n")
    if len(rows)%25==0 or r["status"]!="downloaded":print(json.dumps({k:r.get(k) for k in ("requested_time_kst","product","status","station_count")}),flush=True)
    if reason.startswith("provider_http"):break
    consecutive_unusable=0 if r["status"]=="downloaded" else consecutive_unusable+1
    if consecutive_unusable>=12:reason="source_coverage_audit_required";break
    pi+=1
    if pi==len(products):pi=0;tm+=datetime.timedelta(minutes=10)
finally:feature.close()
progress={"scope":"National "+"/".join(products)+" EXT station values, 2016-2025 JJA KST, 10-minute requests","next_time_kst":tm.isoformat(),"next_product":products[pi],"budget_day_kst":today,"daily_bytes":used_bytes+received,"daily_calls":used_calls+calls,"last_batch_bytes":received,"last_batch_calls":calls,"last_batch_success":sum(r["status"]=="downloaded" for r in rows),"selected_station_rows":selected_count,"last_batch_failed":[{"tm":r["requested_time_kst"],"product":r["product"],"status":r["status"]} for r in rows if r["status"]!="downloaded"],"prior_failed":state.get("prior_failed",[])+state.get("last_batch_failed",[]),"stop_reason":reason,"last_run":os.environ.get("GITHUB_RUN_ID"),"complete":tm.year>2025}
(root/"progress.json").write_text(json.dumps(progress,indent=2))
(root/"README.txt").write_text("Partial sequential HSR/HSP national station archive. Original gzip responses are byte-preserved, including provider time-code defects. Derived timestamps are restored only when every returned code matches the requested canonical time or its signed/unsigned 32-bit representation. HSR values dBZ, HSP values mm/h. Source -250 means no echo (HSP derived 0 mm/h; HSR dBZ missing with a separate no-echo flag), -300 means outside radar coverage (derived missing). Other negative values require review. These are radar-estimated input features, not future precipitation ground truth or verified forecast skill. Station availability and missing source rows are explicit in manifests.")
print(json.dumps(progress),flush=True)
# END: jeraldinekr-max national station radar archive collector
