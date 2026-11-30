# Collected observation database

The hourly and manual Actions workers now enter through
`experiments/prediction-ui/live/pipeline_with_db.py`. The original prediction
pipeline and its models remain unchanged. The wrapper uses the already collected
`surface-window.parquet` and KMA station coordinates; it makes no additional API
requests. A missing/invalid coordinate file or failed DB write fails the run.

The database is `review/observations.sqlite3` inside the existing verified
`weather-state-plan1` checkpoint. It uses the existing Django `Station` and
`Observation` tables, migrates without demo data, restores on each run, and upserts
by station/time/source. Check `result.json.observation_database` for counts and the
latest UTC timestamp. Download the checkpoint artifact to inspect it with SQLite.
This database is separate from the Render web service's demo database; web pages
are not automatically redirected to it.

Collected ASOS stations keep `KMA-ASOS-{source number}` identities, coordinates,
KMA affiliation and `is_airbase=False`. No airport registry is changed. Source
times are KST, stored times UTC; wind direction uses 10-degree source units and
wind speeds convert m/s to knots. Hourly rain uses the collector's cleaned RN,
including winter reconstruction. Missing rain is NULL, never inferred zero.
The platform QC runs before saving. QNH, visibility and cloud base remain unset
rather than guessing conversions. This change stores surface observations only;
lightning event tables and prediction history are separate future changes.

Existing raw-file expiry and checkpoint limits remain in effect. The checkpoint
store rejects payloads over 128 MiB rather than silently truncating observation
history; migrate to durable server storage before that limit is reached. The
current artifact retention is 90 days, refreshed by successful scheduled runs.

Previous source: `backup/before-observation-db-20261130` on GitHub. Roll back the
two workflow entrypoints and requirements paths to use the original runner.
