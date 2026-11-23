# BEGIN: jeraldinekr-max | retry failed summer archive requests only
import argparse,collections,concurrent.futures,json,pathlib,zipfile
import collect_summer as source
parser=argparse.ArgumentParser();parser.add_argument("--seed",type=pathlib.Path,required=True);args=parser.parse_args()
with zipfile.ZipFile(args.seed) as z:
    manifest=[json.loads(line) for line in z.read("manifest.jsonl").decode().splitlines() if line]
pending=[r for r in manifest if r["status"] not in ("downloaded","valid_empty_response") or (r["dataset"]=="radiosonde" and r.get("analysis",{}).get("rows",0)==0)]
results=[]
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    for row in pool.map(source.collect,pending):
        results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
        with (source.OUT/"manifest.jsonl").open("a",encoding="utf-8") as f:f.write(json.dumps(row,ensure_ascii=False)+"\n")
summary=dict(year=source.YEAR,repair_requests=len(pending),status_counts=dict(collections.Counter(r["status"] for r in results)),
    observation_rows_by_dataset={d:sum(r.get("analysis",{}).get("rows",0) for r in results if r["dataset"]==d) for d in ("radiosonde","lightning")},
    unresolved=[dict(dataset=r["dataset"],id=r["id"],status=r["status"]) for r in results if r["status"] not in ("downloaded","valid_empty_response")],
    note="Delta only. Merge by (dataset,id) with original manifest. Do not sum duplicate slots.")
(source.OUT/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
with zipfile.ZipFile(str(source.OUT)+"-repair.zip","w",zipfile.ZIP_STORED) as z:
    for path in source.OUT.rglob("*"):
        if path.is_file():z.write(path,path.relative_to(source.OUT))
print(json.dumps(summary,ensure_ascii=False))
# END: jeraldinekr-max | retry failed summer archive requests only
