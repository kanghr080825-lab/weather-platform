# BEGIN: jeraldinekr-max historical GFS forecast-only station extraction
import pathlib,os,json,datetime,urllib.request,time,hashlib,csv,math
import eccodes as ec
root=pathlib.Path("gfs-output");root.mkdir(exist_ok=True)
year=int(os.environ["YEAR"])
stations=json.loads(pathlib.Path("experiments/gfs-review/stations.json").read_text())
fields={("CAPE","surface"):"gfs_cape",("CIN","surface"):"gfs_cin",("PWAT","entire atmosphere (considered as a single layer)"):"gfs_pwat"}
for level in [850,500]:
    for variable in ["TMP","RH","UGRD","VGRD"]:fields[(variable,str(level)+" mb")]="gfs_"+variable.lower()+"_"+str(level)
rows=[];records=[];downloaded=0
def get(url,byte_range=None):
    global downloaded
    headers={"Range":"bytes="+byte_range} if byte_range else {}
    for attempt in range(2):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=25) as r:
                if byte_range and r.status!=206:raise ValueError("Range not honored")
                b=r.read(3*1024**2+1)
                if len(b)>3*1024**2:raise ValueError("Oversize response")
                downloaded+=len(b);return b
        except Exception:
            if attempt:raise
            time.sleep(1)
start=datetime.date(year,6,1);end=datetime.date(year,9,1)
for offset in range((end-start).days):
    date=start+datetime.timedelta(days=offset);stamp=date.strftime("%Y%m%d")
    base="https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs."+stamp+"/00/atmos/gfs.t00z.pgrb2.0p25.f006"
    record={"initialization_utc":stamp+"0000","forecast_lead_hours":6,"prediction_time_utc":stamp+"0500","assumed_available_utc":stamp+"0400","valid_utc":stamp+"0600","source":base}
    try:
        idx=get(base+".idx");lines=[l.split(":") for l in idx.decode().splitlines()]
        selected=[(i,fields[(v[3],v[4])]) for i,v in enumerate(lines) if (v[3],v[4]) in fields]
        if len(selected)!=len(fields):raise ValueError("Expected unique fields unavailable")
        values=[dict(s, date_kst=date.isoformat(), forecast_init_utc=date.isoformat()+"T00:00:00Z", assumed_available_utc=date.isoformat()+"T04:00:00Z", prediction_time_kst=date.isoformat()+"T14:00:00", forecast_valid_utc=date.isoformat()+"T06:00:00Z") for s in stations]
        fingerprints=[]
        for i,name in selected:
            first=int(lines[i][1]);last=int(lines[i+1][1])-1
            b=get(base,str(first)+"-"+str(last))
            if len(b)!=last-first+1 or b[:4]!=b"GRIB" or b[-4:]!=b"7777":raise ValueError("Invalid GRIB range")
            handle=ec.codes_new_from_message(b)
            try:
                assert int(ec.codes_get(handle,"dataDate"))==int(stamp)
                assert int(ec.codes_get(handle,"dataTime"))==0
                assert int(ec.codes_get(handle,"endStep"))==6
                assert int(ec.codes_get(handle,"validityDate"))==int(stamp) and int(ec.codes_get(handle,"validityTime"))==600
                assert ec.codes_get(handle,"Ni")==1440 and ec.codes_get(handle,"Nj")==721
                assert ec.codes_get(handle,"iScansNegatively")==0 and ec.codes_get(handle,"jScansPositively")==0 and ec.codes_get(handle,"jPointsAreConsecutive")==0
                assert abs(ec.codes_get(handle,"latitudeOfFirstGridPointInDegrees")-90)<1e-6
                assert abs(ec.codes_get(handle,"longitudeOfFirstGridPointInDegrees"))<1e-6
                indices=[int(math.floor((90-s["latitude"])*4+.5))*1440+int(math.floor((s["longitude"]%360)*4+.5))%1440 for s in stations]
                sampled=ec.codes_get_double_elements(handle,"values",indices)
                for v,x in zip(values,sampled):v[name]=float(x) if math.isfinite(x) and abs(x)<1e10 else None
                fingerprints.append({"field":name,"units":ec.codes_get(handle,"units"),"range":[first,last],"sha256":hashlib.sha256(b).hexdigest(),"bytes":len(b)})
                if offset==0:(root/(stamp+"_"+name+".grib2")).write_bytes(b)
            finally:ec.codes_release(handle)
        for v in values:
            v["gfs_temp_850_minus_500"]=v["gfs_tmp_850"]-v["gfs_tmp_500"] if v["gfs_tmp_850"] is not None and v["gfs_tmp_500"] is not None else None
            v["gfs_shear_850_500"]=math.hypot(v["gfs_ugrd_850"]-v["gfs_ugrd_500"],v["gfs_vgrd_850"]-v["gfs_vgrd_500"])
        rows.extend(values);record.update(status="downloaded",fields=fingerprints,index_sha256=hashlib.sha256(idx).hexdigest(),station_rows=len(values))
    except Exception as e:record.update(status="failed",error_type=type(e).__name__)
    records.append(record)
    with (root/"manifest.jsonl").open("a") as f:f.write(json.dumps(record)+"\n")
    print(json.dumps({"date":stamp,"status":record["status"],"bytes":downloaded,"days_ok":sum(r["status"]=="downloaded" for r in records)}),flush=True)
if rows:
    with (root/"station_forecasts.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
report={"year":year,"expected_days":92,"downloaded_days":sum(r["status"]=="downloaded" for r in records),"rows":len(rows),"transfer_bytes":downloaded,"failed_days":[r["initialization_utc"][:8] for r in records if r["status"]!="downloaded"],"availability_assumption":"4 hours after initialization; actual historical delivery times not measured; prediction time 05UTC, valid 06UTC, lead6 forecast only.","scope":"JJA daily 14KST only, 0.25deg nearest grid; 114 historical station-coordinate pairs require month-specific join; only first day raw fields retained, all source range hashes retained."}
(root/"report.json").write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
# END: jeraldinekr-max historical GFS forecast-only station extraction
