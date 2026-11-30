"""Read-only weather snapshot connection, separate from Django demo database."""
import json
import os
import sys
import sqlite3
import tempfile
from pathlib import Path
from contextlib import closing
from django.conf import settings
from django.http import JsonResponse
from django.core.cache import cache
from django.contrib.auth.decorators import login_required

@login_required
def status(request):
    if not (os.environ.get("WEATHER_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")):
        return JsonResponse({"connected": False, "reason": "Weather GitHub token not configured"}, status=503)
    cached = cache.get("weather_sqlite_status")
    if cached is not None and request.GET.get("refresh") != "1":
        return JsonResponse(cached)
    try:
        sys.path.insert(0, str(settings.BASE_DIR / "experiments/prediction-ui/live"))
        from github_store import GitHubStore
        with tempfile.TemporaryDirectory() as root:
            store = GitHubStore({}, root)
            result = {}
            for name, table in (("observations", "observations_observation"), ("predictions", "forecast_history")):
                path = store.state / "review" / (name + ".sqlite3")
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise RuntimeError("Invalid database")
                    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    if table not in tables and name == "predictions" and "prediction_results" in tables:
                        table = "prediction_results"
                    result[name] = {"rows": db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0], "table": table}
            result["connected"] = True
        cache.set("weather_sqlite_status", result, 60)
        return JsonResponse(result)
    except Exception:
        return JsonResponse({"connected": False, "reason": "Verified snapshot unavailable"}, status=503)


def _snapshot_rows(name, sql, params=()):
    """Read only verified weather snapshots; never touch the Django/RAG DB."""
    if not (os.environ.get("WEATHER_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")):
        raise RuntimeError("Weather snapshot token unavailable")
    sys.path.insert(0, str(settings.BASE_DIR / "experiments/prediction-ui/live"))
    from github_store import GitHubStore
    with tempfile.TemporaryDirectory() as root:
        store = GitHubStore({}, root)
        path = store.state / "review" / (name + ".sqlite3")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("Invalid database")
            return [dict(row) for row in db.execute(sql, params)]


@login_required
def observation_latest(request):
    """Canonical ASOS latest records, without demo fallback."""
    try:
        rows = _snapshot_rows("observations", """
            SELECT s.code AS station, s.name, o.obs_time, o.source,
                   o.temperature_c, o.wind_dir, o.wind_speed_kt,
                   o.humidity, o.precip_mm, o.qc_flag
            FROM observations_observation o JOIN core_station s ON s.id=o.station_id
            WHERE o.source='ASOS' AND o.obs_time=(
                SELECT MAX(i.obs_time) FROM observations_observation i
                WHERE i.station_id=o.station_id AND i.source=o.source)
            ORDER BY s.code
        """)
        return JsonResponse({"source": "ASOS", "results": rows})
    except Exception:
        return JsonResponse({"error": "Verified observation snapshot unavailable"}, status=503)


def _with_station(rows):
    """Attach the fixed target (ICAO, name) to each station code; other codes are labelled, not guessed."""
    catalog = json.loads((settings.BASE_DIR / "experiments/prediction-ui/live/airports.json").read_text(encoding="utf-8"))
    targets = {a["id"]: a for a in catalog["airports"]}
    for row in rows:
        code = str(row.get("station_code", ""))
        target = targets.get(code)
        row["station_kind"] = "target" if target else "asos" if code.isdigit() else "unknown"
        row["icao"] = target["icao"] if target else None
        row["station_name"] = target["name"] if target else None
    return rows


@login_required
def forecast_latest(request):
    """Canonical AI forecast records; historical replays are explicitly labelled."""
    try:
        rows = _snapshot_rows("predictions", """
            SELECT f.*, r.issued_at, r.origin_at, r.model_version,
                   CASE WHEN r.run_id LIKE 'historical-%' THEN 1 ELSE 0 END AS historical
            FROM forecast_history f JOIN prediction_runs r ON r.run_id=f.run_id
            WHERE r.run_id=(SELECT run_id FROM prediction_runs
                WHERE status='success' ORDER BY origin_at DESC, issued_at DESC, run_id DESC LIMIT 1)
        """)
        return JsonResponse({"results": _with_station(rows)})
    except Exception:
        return JsonResponse({"error": "Verified prediction snapshot unavailable"}, status=503)
