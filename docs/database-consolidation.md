# Four database consolidation

Keep the Render Django database for authentication, sessions, permissions, audit, station master, mission thresholds, PIREP, briefing documents and schedules, chat and approval history. Keep real ASOS/AWS/AMOS/METAR, lightning, radar and satellite observations and daily climate in observations.sqlite3. Keep AI forecasts, validation, model versions, official forecasts and warnings, GraphCast, detection results, air quality forecasts and weekly outlook in predictions.sqlite3; distinguish sources and issuance times.

RAG is a fourth independent physical database (proposed rag.sqlite3), owning documents, chunks, search indexes and embeddings. Its implementation, migration and deployment are owned by the ongoing RAG work and excluded from this weather consolidation. Do not change knowledge models, RAG settings, build steps or existing RAG data in this work.

Migration gates: inventory existing records and dependencies, back up the Render database privately (never publish credentials, user records or operational data), create target schemas, copy with source and stable keys, compare counts and integrity, switch web reads and writes, test authentication and each affected screen, then retire duplicate tables only after approval. Do not delete demo data or change authentication before verification. Django foreign keys across databases are unsupported: use stable station codes and explicit lookup rather than cross-database ORM relations. GitHub Actions snapshots are read-only from the web and expire; do not store user credentials in public artifacts. Render free storage is ephemeral; durable private storage for mutable web data remains unresolved.

Initial change: status endpoint reads forecast_history rather than the legacy prediction_results table, with compatibility fallback. Actual migration and web deployment remain pending.

Permanent boundary: RAG storage must remain independent as document and embedding volumes grow. All future weather/web database migrations exclude RAG tables, documents, indexes, embeddings, configuration and deployment steps. Never merge RAG into weather snapshots or web backups; coordinate any shared infrastructure changes with the RAG owner.

## Free-tier storage policy

Weather snapshots must stay inside the free tier. `db_maintenance.py` runs before every checkpoint export:

- Budgets: observations 48 MiB, predictions 32 MiB, training state 12 MiB (hard checkpoint limit 128 MiB).
- Above a budget the oldest days are deleted first, down to 85%. Rebuildable inputs (radar features, ASOS model inputs) go before real observations; the newest day is always kept. Models and tables without a time column are never deleted.
- Historical backfill stops at 70% of the observation budget and never re-collects deleted days.
- Backups: the newest 3 runs plus one per day for 5 older days, 400 MiB in total (the newest two runs always stay). Surplus is deleted daily by `weather-storage-cleanup.yml` after the newest backup verifies.
- `station_map` resolves station codes. `prediction_validation` is filled only from complete observations; a nearby ASOS is marked `verified_auxiliary`, 30-minute rain is `not_verifiable`.
