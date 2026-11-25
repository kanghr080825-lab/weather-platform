import shutil
import tempfile
from datetime import datetime, timezone as dt_timezone
from io import StringIO
from unittest import mock

import h5py
import numpy as np
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from core.models import Station

from . import ingest, services, source
from .models import GraphcastField, GraphcastRun, GraphcastStationSeries

INIT = datetime(2026, 11, 24, 12, tzinfo=dt_timezone.utc)
STEPS = 41  # 0~240h, 6시간 간격


def _write_source(path, lat_range=(50.0, 20.0), lon_range=(110.0, 150.0)):
    """원천 파일과 같은 변수 이름·구조의 작은 합성 netCDF(HDF5) 파일."""
    lat = np.arange(lat_range[0], lat_range[1] - 0.001, -0.25, dtype=np.float32)
    lon = np.arange(lon_range[0], lon_range[1] + 0.001, 0.25, dtype=np.float32)
    shape = (STEPS, lat.size, lon.size)
    step = np.arange(STEPS, dtype=np.float32)[:, None, None] * np.ones(shape, dtype=np.float32)
    with h5py.File(path, "w") as h:
        h.create_dataset("latitude", data=lat)
        h.create_dataset("longitude", data=lon)
        h.create_dataset("t2", data=273.15 + step)  # 시간에 따라 +1K → 기온 = 시간 단계
        h.create_dataset("msl", data=np.full(shape, 101300.0, dtype=np.float32))  # 1013 hPa
        h.create_dataset("u10", data=np.full(shape, 3.0, dtype=np.float32))
        h.create_dataset("v10", data=np.full(shape, 4.0, dtype=np.float32))  # 풍속 5 m/s
        h.create_dataset("apcp", data=np.full(shape, 0.002, dtype=np.float32))  # 2 mm / 6h


class FetchTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.mkdtemp(prefix="gc-test-")
        cls.path = f"{cls.tmp}/synthetic.nc"
        _write_source(cls.path)
        cls.bad_path = f"{cls.tmp}/outside.nc"
        _write_source(cls.bad_path, lat_range=(10.0, 0.0), lon_range=(0.0, 10.0))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        Station.objects.create(code="T-SEOUL", name="서울테스트", lat=37.5, lon=127.0)
        Station.objects.create(code="T-FAR", name="먼지점", lat=60.0, lon=127.0)  # 격자 밖이라 건너뛴다

    def test_fetch_saves_ready_run_with_values(self):
        run = ingest.fetch_run(INIT, source_path=self.path)
        self.assertEqual(run.status, GraphcastRun.Status.READY)
        self.assertEqual(run.fields.count(), 4 * STEPS)
        self.assertEqual(GraphcastStationSeries.objects.filter(run=run).count(), 1)  # 격자 밖 지점은 제외

        n_lat, n_lon = len(run.grid["lat"]), len(run.grid["lon"])
        self.assertGreater(n_lat, 0)
        field = run.fields.get(var="t2m_c", lead_h=12)
        self.assertEqual(len(field.values), n_lat * n_lon)
        self.assertAlmostEqual(field.values[0], 2.0, places=1)  # 12h = 2 단계 → 2 ℃

        series = GraphcastStationSeries.objects.get(run=run)
        self.assertAlmostEqual(series.values["t2m_c"][0], 0.0, places=1)
        self.assertAlmostEqual(series.values["msl_hpa"][0], 1013.0, places=0)
        self.assertAlmostEqual(series.values["wind_ms"][0], 5.0, places=1)
        self.assertAlmostEqual(series.values["precip_mm"][3], 2.0, places=1)
        self.assertEqual(len(series.values["t2m_c"]), STEPS)

    def test_region_missing_marks_run_failed(self):
        with self.assertRaises(ValueError):
            ingest.fetch_run(INIT, source_path=self.bad_path)
        run = GraphcastRun.objects.get(init_time=INIT)
        self.assertEqual(run.status, GraphcastRun.Status.FAILED)
        self.assertIn("격자", run.message)

    def test_management_command_fetches_local_file(self):
        out = StringIO()
        call_command("fetch_graphcast", "--init", "2026112412", "--source", self.path, stdout=out)
        self.assertIn("준비됨", out.getvalue())
        self.assertEqual(GraphcastRun.objects.get(init_time=INIT).status, GraphcastRun.Status.READY)


class SourceTests(TestCase):
    def test_run_url_follows_bucket_layout(self):
        url = source.run_url(INIT)
        self.assertEqual(
            url,
            "https://noaa-oar-mlwp-data.s3.amazonaws.com/GRAP_v100_GFS/2026/1124/"
            "GRAP_v100_GFS_2026112412_f000_f240_06.nc",
        )

    def test_latest_available_init_skips_unpublished_runs(self):
        # 11/25 04:00 UTC → 8시간 전(11/24 20:00)의 12UTC 회분이 가장 최근 후보
        now = datetime(2026, 11, 25, 4, tzinfo=dt_timezone.utc)
        published = source.run_url(INIT)
        with mock.patch.object(source, "exists", side_effect=lambda url: url == published):
            self.assertEqual(source.latest_available_init(now), INIT)
        with mock.patch.object(source, "exists", return_value=False):
            self.assertIsNone(source.latest_available_init(now))


class PageTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.mkdtemp(prefix="gc-page-")
        cls.path = f"{cls.tmp}/synthetic.nc"
        _write_source(cls.path)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        from django.contrib.auth import get_user_model

        services._state.update(checked=None, busy=False)
        user = get_user_model().objects.create_user("gc-tester", password="Test-only-pass-123!")
        self.client = Client()
        self.client.force_login(user)
        Station.objects.create(code="T-SEOUL", name="서울테스트", lat=37.5, lon=127.0)
        ingest.fetch_run(INIT, source_path=self.path)

    def test_index_renders_map_without_station_charts(self):
        with mock.patch.object(services, "kick", return_value=False):
            response = self.client.get(reverse("graphcast:index"))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("AI기상모델", body)
        self.assertIn('id="gcMap"', body)
        self.assertNotIn('data-rchart="line"', body)
        self.assertNotIn('name="station"', body)

    def test_field_endpoint_returns_grid_and_station_value(self):
        response = self.client.get(reverse("graphcast:field"), {"var": "t2m_c", "lead": 12})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["ready"])
        self.assertEqual(len(data["values"]), len(data["lat"]) * len(data["lon"]))
        self.assertAlmostEqual(data["stations"][0]["value"], 2.0, places=1)
        self.assertEqual(data["range"], [-20.0, 35.0])

    def test_field_endpoint_rejects_bad_input(self):
        url = reverse("graphcast:field")
        self.assertEqual(self.client.get(url, {"var": "t2m_c", "lead": 5}).status_code, 400)
        self.assertEqual(self.client.get(url, {"var": "nope", "lead": 6}).status_code, 400)
        self.assertEqual(self.client.get(url, {"var": "t2m_c", "lead": 246}).status_code, 400)
        self.assertEqual(self.client.get(url, {"var": "t2m_c", "lead": "x"}).status_code, 400)

    def test_field_row_missing_returns_404(self):
        GraphcastField.objects.filter(lead_h=12).delete()
        response = self.client.get(reverse("graphcast:field"), {"var": "t2m_c", "lead": 12})
        self.assertEqual(response.status_code, 404)

    def test_refresh_is_not_started_twice_while_busy(self):
        services._state.update(busy=True)
        with mock.patch.object(services.threading, "Thread") as thread:
            self.assertFalse(services.kick())
        thread.assert_not_called()
        services._state.update(busy=False, checked=None)

    def test_menu_points_ai_model_to_graphcast(self):
        from core.context_processors import MODES

        links = [item for group in MODES["general"]["menu"] for item in group[2]]
        self.assertIn(("AI기상모델", "graphcast:index", ()), links)

    def test_coastline_file_is_bundled_and_linked(self):
        import json
        from pathlib import Path

        from django.conf import settings

        path = Path(settings.BASE_DIR) / "static" / "data" / "east_asia_coast.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreater(len(data["lines"]), 50)
        self.assertIn("Natural Earth", data["source"])
        with mock.patch.object(services, "kick", return_value=False):
            body = self.client.get(reverse("graphcast:index")).content.decode()
        self.assertIn("east_asia_coast.json", body)
