"""Read-only weather snapshot connection, separate from Django demo database."""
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
