# Observation-first execution

The hourly and manual workflows now enter through `pipeline_db_first.py`.
Order: restore verified state, collect ASOS and station coordinates, upsert the
Observation database, write a verified checkpoint, then run prediction.

The checkpoint upload is guarded by `observation-db-ready`, created only after
DB persistence and checkpoint export succeed. It runs even when prediction fails.
Checkpoint cleanup runs only after a successful upload. Prediction failure stays
visible as a failed job; it is never reported as prediction success.

Identical ASOS and station-coordinate requests within that run reuse the already
downloaded bytes. Radar/lightning failures do not erase saved observations.
Check `observation-db-status.json` for row counts and UTC observation time.
The database remains in `review/observations.sqlite3` inside `weather-state-plan1`.
Render synchronization and lightning-event DB ingestion are outside this change.

Original source preserved in `backup/before-db-first-20261130`, plus the unchanged
`pipeline.py` and `pipeline_with_db.py` entry points. Storage quota failures can
still prevent uploading the checkpoint and are reported by Actions.
