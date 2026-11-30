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
    try:
        pipeline.main()
    finally:
        # Keep the existing sanitized error message visible even when artifact
        # uploads are blocked; do not log request headers, credentials or raw API URLs.
        result_path = pathlib.Path(os.environ.get('WEATHER_OUTPUT_ROOT', 'live-output'))/'result.json'
        if result_path.exists():
            payload = json.loads(result_path.read_text(encoding='utf-8'))
            print(json.dumps({key: payload[key] for key in
                              ['status', 'message', 'observation_database'] if key in payload},
                             ensure_ascii=False))
