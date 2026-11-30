import hashlib
import json
import pathlib
import sqlite3
from github_store import GitHubStore
from prediction_db import save

here=pathlib.Path(__file__).resolve().parent
store=GitHubStore({},'history-import-output')
path=store.state/'review'/'predictions.sqlite3'
def candidates(node):
    if isinstance(node,dict):
        if isinstance(node.get('forecasts'),dict) and node.get('prediction_time'):
            yield node
        else:
            for v in node.values():
                yield from candidates(v)
    elif isinstance(node,list):
        for v in node:
            yield from candidates(v)
reports=[]
for file in sorted((here.parent/'history').glob('*.json')):
    payload=json.loads(file.read_text())
    found=0
    for original in candidates(payload):
        result=dict(original)
        if not result.get('calculated_at'):
            print('SKIP missing calculation time',file.name,result.get('prediction_time'))
            continue
        result.setdefault('status','success')
        result.setdefault('model_version','historical-unknown:'+str(result.get('model_plan','unknown')))
        digest=hashlib.sha256(json.dumps(original,sort_keys=True).encode()).hexdigest()
        request={'id':'historical-'+digest}
        counts=save(path,request,result)
        found+=1
        reports.append({'file':file.name,'origin':result['prediction_time'],'rows':counts['run_rows']})
    print(json.dumps({'file':file.name,'forecast_groups':found,'root_keys':list(payload)[:20] if isinstance(payload,dict) else 'list'}))
if not reports:
    raise RuntimeError('No historical forecasts imported')
with sqlite3.connect(path) as db:
    assert db.execute('PRAGMA quick_check').fetchone()[0]=='ok'
    print(json.dumps({'imports':reports,'total_rows':db.execute('SELECT COUNT(*) FROM forecast_history').fetchone()[0]}))
store.export_checkpoint()
