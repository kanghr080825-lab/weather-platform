# BEGIN: jeraldinekr-max | shared weather data storage
"""Private R2 archive for explicitly allowlisted preserved weather samples."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sys

MANIFEST = [
    ("lightning", "lightning.txt", "2025-07-15T14:00:00+09:00", "2025-07-15T15:00:00+09:00", None, "initial", 44442049351),
    ("asos", "asos_hourly_14.txt", "2025-07-15T14:00:00+09:00", "2025-07-15T14:00:00+09:00", "108", "followup", 44442222966),
    ("asos", "asos_hourly_15.txt", "2025-07-15T15:00:00+09:00", "2025-07-15T15:00:00+09:00", "108", "followup", 44442222966),
    ("radiosonde", "upper_historical_47122.txt", "2025-07-15T00:00:00Z", "2025-07-15T00:00:00Z", "47122", "sounding", 44443964819),
    ("gk2a", "gk2a_202507150300.nc", "2025-07-15T03:00:00Z", "2025-07-15T03:00:00Z", None, "initial", 44442049351),
    ("gk2a", "gk2a_202507150310.nc", "2025-07-15T03:10:00Z", "2025-07-15T03:10:00Z", None, "initial", 44442049351),
]

def digest(data):
    return hashlib.sha256(data).hexdigest()

def stage(source, output):
    records = []
    for dataset, filename, start, end, station, folder, run_id in MANIFEST:
        matches = list((source/folder).rglob(filename))
        if len(matches) != 1:
            raise ValueError("Expected exactly one preserved sample: " + filename)
        data = matches[0].read_bytes()
        if not data or len(data) > 32*1024*1024:
            raise ValueError("Empty or oversized sample: " + filename)
        binary = filename.endswith(".nc")
        if binary and not data.startswith((b"CDF", b"\x89HDF\r\n\x1a\n")):
            raise ValueError("Not NetCDF: " + filename)
        if not binary:
            text = data.decode("utf-8")
            if re.search(r"authkey\s*[=:]|<html|<!doctype", text, re.I):
                raise ValueError("Credential reference or error page in sample: " + filename)
            if not any(re.match(r"^\s*\d", line) for line in text.splitlines()):
                raise ValueError("No observed rows: " + filename)
        sha = digest(data)
        key = "raw/" + dataset + "/" + start[:10].replace("-", "/") + "/" + sha + "/" + filename
        target = output/key
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.read_bytes() != data:
            raise ValueError("Local immutable-path conflict")
        target.write_bytes(data)
        records.append(dict(dataset=dataset, station=station, period_start=start, period_end=end,
            object_key=key, filename=filename, bytes=len(data), sha256=sha,
            content_type="application/x-netcdf" if binary else "text/plain; charset=utf-8",
            source_run_id=run_id,
            source_url="https://github.com/kanghr080825-lab/weather-platform/actions/runs/"+str(run_id),
            representation="downloaded NetCDF bytes" if binary else "preserved UTF-8 text; upstream downloader decoded/re-encoded API text",
            sharing_status="private_team_only; external redistribution terms not reviewed",
            quality_status="sample; see source reports; not a complete historical archive"))
    catalog = dict(schema_version=1, prepared_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                   raw_policy="Preserve imported file bytes. Content hash paths; conditional create only.",
                   objects=records)
    output.mkdir(parents=True, exist_ok=True)
    (output/"catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return catalog

def client_from_env():
    import boto3
    from botocore.config import Config
    account = os.environ.get("R2_ACCOUNT_ID", "")
    bucket = os.environ.get("R2_BUCKET_NAME", "")
    access = os.environ.get("R2_ACCESS_KEY_ID", "")
    secret = os.environ.get("R2_SECRET_ACCESS_KEY", "")
    if not (account and bucket and access and secret):
        raise ValueError("Missing R2 configuration: R2_ACCOUNT_ID, R2_BUCKET_NAME, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY")
    if not re.fullmatch(r"[a-fA-F0-9]{32}", account):
        raise ValueError("R2_ACCOUNT_ID must be a 32-character account ID")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket):
        raise ValueError("Invalid R2 bucket name")
    client = boto3.client("s3", endpoint_url="https://"+account+".r2.cloudflarestorage.com",
        aws_access_key_id=access, aws_secret_access_key=secret, region_name="auto",
        config=Config(signature_version="s3v4", connect_timeout=10, read_timeout=60,
            retries={"max_attempts":3,"mode":"standard"}))
    return client, bucket

def create_once(client, bucket, key, data, kind):
    from botocore.exceptions import ClientError
    sha = digest(data)
    try:
        client.put_object(Bucket=bucket, Key=key, Body=data, ContentType=kind,
            Metadata={"sha256":sha}, IfNoneMatch="*")
        return "created"
    except ClientError as exc:
        if str(exc.response.get("Error",{}).get("Code")) not in ("PreconditionFailed","412"):
            raise
        # Verify the existing bytes, not just mutable metadata or multipart ETags.
        response = client.get_object(Bucket=bucket, Key=key)
        body = response["Body"]
        try:
            existing = body.read(len(data)+1)
        finally:
            body.close()
        if existing != data:
            raise ValueError("Remote immutable-path conflict")
        return "already_present_verified"

def publish(client, bucket, root):
    catalog = json.loads((root/"catalog.json").read_text(encoding="utf-8"))
    states = []
    for item in catalog["objects"]:
        data = (root/item["object_key"]).read_bytes()
        if digest(data) != item["sha256"] or len(data) != item["bytes"]:
            raise ValueError("Staged file hash mismatch")
        status = create_once(client,bucket,item["object_key"],data,item["content_type"])
        states.append(dict(object_key=item["object_key"],status=status))
    # Stable index identity excludes preparation time; identical imports do not create duplicates.
    entries = json.dumps(catalog["objects"],ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    key = "catalog/snapshots/"+digest(entries)+".json"
    create_once(client,bucket,key,entries,"application/json")
    return dict(status="uploaded",bucket=bucket,catalog_key=key,objects=states)

def list_catalogs(client,bucket):
    keys=[]
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket,Prefix="catalog/snapshots/"):
        keys.extend(o["Key"] for o in page.get("Contents",[]))
    return keys

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="command",required=True)
    st=sub.add_parser("stage");st.add_argument("--source",type=Path,default=Path("imported"));st.add_argument("--output",type=Path,default=Path("shared-data-staging"))
    up=sub.add_parser("upload");up.add_argument("--root",type=Path,default=Path("shared-data-staging"))
    sub.add_parser("list-catalogs")
    link=sub.add_parser("download-link");link.add_argument("--key",required=True);link.add_argument("--seconds",type=int,default=900)
    args=parser.parse_args()
    if args.command=="stage":
        report=stage(args.source,args.output)
        print(json.dumps(dict(status="staged_only",files=len(report["objects"]),bytes=sum(x["bytes"] for x in report["objects"]))))
        return
    try:
        client,bucket=client_from_env()
        if args.command=="upload":
            result=publish(client,bucket,args.root)
            (args.root/"upload-report.json").write_text(json.dumps(result,indent=2)+"\n")
            print(json.dumps(result))
        elif args.command=="list-catalogs":
            print(json.dumps(list_catalogs(client,bucket),indent=2))
        else:
            if not args.key.startswith(("raw/","catalog/snapshots/")) or not 60<=args.seconds<=3600:
                raise ValueError("Use an archive key and expiry between 60 and 3600 seconds")
            print(client.generate_presigned_url("get_object",Params={"Bucket":bucket,"Key":args.key},ExpiresIn=args.seconds))
    except Exception as exc:
        # Never log SDK exception strings: they may contain signed URLs or credentials.
        print(json.dumps(dict(status="failed",error_type=type(exc).__name__)),file=sys.stderr)
        raise SystemExit(1)

if __name__=="__main__":
    main()
# END: jeraldinekr-max | shared weather data storage
