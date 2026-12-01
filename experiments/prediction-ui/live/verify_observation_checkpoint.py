"""Verify uploaded bytes and DB integrity after bounded artifact propagation delay."""
import os
from pathlib import Path
import sqlite3
import tempfile
import time

from github_store import GitHubStore


def download_verified_upload(store, artifact_id, sleep=time.sleep):
    # A newly finalized artifact can briefly return 404 from the download API.
    # Hash/content failures are never retried or ignored.
    for attempt, delay in enumerate((1, 2, 4, 8, 16, 0)):
        try:
            return store.api('actions/artifacts/'+str(artifact_id)+'/zip', binary=True)
        except RuntimeError as exc:
            if str(exc) not in {'GitHub storage HTTP '+str(c) for c in (404, 429, 500, 502, 503, 504)} or not delay:
                raise
            print('Waiting for uploaded checkpoint availability; attempt', attempt+1, flush=True)
            sleep(delay)


def verify(artifact_id):
    with tempfile.TemporaryDirectory() as root:
        store = GitHubStore({}, root, restore=False)
        store.import_checkpoint(download_verified_upload(store, artifact_id))
        path = store.state/'review'/'observations.sqlite3'
        expected = Path('live-output/state/review/observations.sqlite3')
        if path.read_bytes() != expected.read_bytes():
            raise RuntimeError('Uploaded observation checkpoint differs from saved DB')
        with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as db:
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('Uploaded observation checkpoint DB integrity failure')
            if db.execute('SELECT COUNT(*) FROM observations_observation').fetchone()[0] <= 0:
                raise RuntimeError('Uploaded observation checkpoint has no observations')
    print('Uploaded observation checkpoint bytes and DB verified.', flush=True)


if __name__ == '__main__':
    verify(os.environ['ARTIFACT_ID'])
