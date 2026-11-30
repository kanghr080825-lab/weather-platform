"""Versioned entry point: preserve pipeline.py and append durable DB ingestion."""
import json
import os
import pathlib

import pipeline
from observation_db import ingest_output

original_execute = pipeline.execute


def execute(request, store=None, out=None):
    config = json.loads((pipeline.HERE/'storage-config.json').read_text())
    out = pathlib.Path(out) if out is not None else pathlib.Path(os.environ.get('WEATHER_OUTPUT_ROOT', 'live-output'))
    store = store or pipeline.GitHubStore(config, out)
    result = original_execute(request, store=store, out=out)
    # GitHubStore restores and validates this file before ingestion, and includes
    # every review/* file in its hash-checked checkpoint. Repeated windows upsert.
    result['observation_database'] = ingest_output(store.state/'review'/'observations.sqlite3', out)
    store.write(config['review_folder_id'], 'latest-result.json',
                json.dumps(result, ensure_ascii=False).encode(),
                'application/json', replace=True, kind='latest-prediction')
    store.export_checkpoint()
    return result


if __name__ == '__main__':
    pipeline.execute = execute
    pipeline.main()
