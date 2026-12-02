"""위성·레이다영상 분석 보고서 테스트. 실제 인터넷은 부르지 않는다."""
import io
from datetime import datetime, timezone
from unittest.mock import patch

import numpy as np
from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from imagery import radar_live as RL
from imagery import sat_report as SR


def blobs(shape, seed=0):
    rng = np.random.default_rng(seed)
    k = np.zeros(shape)
    k[:9, :9] = 1
    sm = np.real(np.fft.ifft2(np.fft.fft2(rng.random(shape)) * np.fft.fft2(k)))
    return sm > np.percentile(sm, 70)


class SatelliteReportTests(SimpleTestCase):
    def test_stats_category_and_gibs_time(self):
        t = np.full((SR.ROWS, SR.COLS), 10.0, dtype=np.float32)
        t[: SR.ROWS // 2] = -40.0                                   # 북쪽 절반만 차가운 구름
        north = SR.stats(t, (126.0, 40.0, 130.7, 43.0))
        south = SR.stats(t, (126.0, 34.3, 127.8, 36.0))
        self.assertEqual((north["cloud"], north["high"]), (100, 100))
        self.assertEqual(south["cloud"], 0)
        self.assertEqual([SR.category(c) for c in (10, 30, 60, 90)], ["맑음", "구름조금", "구름많음", "흐림"])
        self.assertEqual(SR.gibs_time(datetime(2026, 11, 17, 4, 34, tzinfo=timezone.utc)), "2026-11-17T04:30:00Z")
        self.assertEqual(SR.gibs_time(datetime(2026, 11, 17, 4, 36, tzinfo=timezone.utc)), "2026-11-17T04:40:00Z")

    def test_decode_uses_colormap_and_drops_mixed_colors(self):
        cmap = ([(140, 140, 140), (0, 255, 0)], [3.0, -40.0])
        img = np.zeros((1, 3, 4), dtype=np.uint8)
        img[0, 0] = (140, 140, 140, 255)       # 색표 그대로 → 3℃
        img[0, 1] = (0, 255, 0, 255)           # 색표 그대로 → -40℃
        img[0, 2] = (70, 200, 70, 255)         # 두 색이 섞인 화소 → 빼기
        buf = io.BytesIO()
        Image.fromarray(img, "RGBA").save(buf, "PNG")
        t = SR.decode(buf.getvalue(), cmap)
        self.assertEqual(t[0, 0], 3.0)
        self.assertEqual(t[0, 1], -40.0)
        self.assertTrue(np.isnan(t[0, 2]))

    def test_motion_direction(self):
        prev = np.where(blobs((SR.ROWS, SR.COLS)), -30.0, 10.0)
        now = np.roll(prev, shift=(0, 20), axis=(0, 1))            # 1시간에 20칸 동쪽
        m = SR.motion(prev, now, 1.0)
        self.assertEqual(m["dir"], "동")
        self.assertTrue(m["reliable"])

    @override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": False})
    def test_report_respects_switch(self):
        rep = SR.report(datetime(2026, 11, 17, 4, 30, tzinfo=timezone.utc))
        self.assertFalse(rep["available"])
        self.assertIn("인터넷 조회 꺼짐(LIVE_WEATHER=0)", rep["errors"])


class RadarReportTests(SimpleTestCase):
    def test_lut_matches_rainviewer_colors(self):
        keys, vals = RL._lut()
        code = int(RL.UNIVERSAL_BLUE[40], 16)
        self.assertEqual(vals[np.searchsorted(keys, code)], 40.0)

    def test_stats_category_and_rain_rate(self):
        g = np.full((RL.ROWS, RL.COLS), np.nan, dtype=np.float32)
        r0, r1 = int((RL.BBOX[3] - 38.1) / RL.RES), int((RL.BBOX[3] - 36.8) / RL.RES)   # 수도권보다 조금 넓게
        c0, c1 = int((126.3 - RL.BBOX[0]) / RL.RES), int((127.7 - RL.BBOX[0]) / RL.RES)
        g[r0:r1, c0:c1] = 45.0                                     # 수도권 전체에 강한 에코
        st = RL.stats(g, (126.4, 36.9, 127.6, 38.0))
        self.assertEqual((st["echo"], st["strong"], st["max"]), (100.0, 100.0, 45))
        self.assertEqual(RL.category(st), "강한 에코")
        self.assertEqual(RL.category(RL.stats(g, (129.6, 35.0, 131.2, 36.5))), "에코 없음")
        self.assertAlmostEqual(RL.rain_rate(40), 11.5, delta=0.2)

    def test_motion_needs_echo_and_finds_direction(self):
        empty = np.full((RL.ROWS, RL.COLS), np.nan, dtype=np.float32)
        self.assertIsNone(RL.motion(empty, empty, 1.0))
        prev = np.where(blobs((RL.ROWS, RL.COLS), 1), 35.0, np.nan).astype(np.float32)
        now = np.roll(prev, shift=(15, 0), axis=(0, 1))            # 남쪽으로 15칸
        self.assertEqual(RL.motion(prev, now, 1.0)["dir"], "남")

    def test_dry_summary_says_no_echo(self):
        rows = [{"kind": "land", "name": "수도권", "echo": 0.0, "moderate": 0.0, "strong": 0.0, "max": None, "rate": 0.0}]
        summary, notes = RL.compose(datetime(2026, 12, 1, 15, 30), rows, rows[0], 0.0, None)
        self.assertIn("의미 있는 강수 에코가 거의 없습니다", summary)
        self.assertTrue(any("관측 범위 밖" in n for n in notes))


class RadarPageTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("radar", password="x"))

    def test_live_radar_page_and_report(self):
        frames = [{"ts": 1796106600, "path": "/v2/radar/x", "host": "https://example.test", "time_kst": "12-01 15:30"}]
        fake = {"available": True, "ts": 1796106600}
        with patch("imagery.radar_live.frames", return_value=frames), patch("imagery.radar_live.report", return_value=fake):
            page = self.client.get(reverse("imagery:radar"))
            self.assertContains(page, "레이다영상 분석 보고서")
            self.assertContains(page, reverse("imagery:radar_frame", args=[1796106600]))
            self.assertEqual(self.client.get(reverse("imagery:radar_report"), {"ts": 1796106600}).json(), fake)

    def test_falls_back_to_demo_viewer_when_offline(self):
        with patch("imagery.radar_live.frames", side_effect=OSError("offline")):
            self.assertEqual(self.client.get(reverse("imagery:radar")).status_code, 200)


class RadarDemoTests(TestCase):
    """시연(가상 집중호우) 레이더: 인터넷 없이도 영상·보고서가 나오고 '시연'으로 표시된다."""
    @override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": False, "DEMO_SEVERE": True})
    def test_demo_frames_report_strong_echo_and_northeast_motion(self):
        from django.core.cache import cache

        from imagery import radar_live
        cache.clear()
        fl = radar_live.frames()
        self.assertEqual(len(fl), 13)
        r = radar_live.report(fl[-1]["ts"])
        self.assertTrue(r["available"] and r["demo"])
        self.assertGreater(r["whole"]["strong"], 0)                       # 40dBZ 이상 강한 에코
        names = {x["name"]: x for x in r["regions"]}
        self.assertIn(names["충청"]["category"], ("강한 에코", "다소 강한 에코"))
        self.assertEqual(names["제주"]["category"], "에코 없음")               # 강수대 밖은 비가 없다
        self.assertTrue(r["motion"] and r["motion"]["reliable"])
        self.assertIn(r["motion"]["dir"], ("북동", "동북동", "북북동"))
        self.assertIn("시연", r["notes"][0])
        png = radar_live.frame_png(fl[-1])
        self.assertEqual(png[:4], b"\x89PNG")


class SatelliteIRTests(TestCase):
    """흑백 적외 위성: 색표 → 밝기온도 → 회색(차가울수록 흰색), 인터넷이 안 되면 저장 영상."""
    def setUp(self):
        self.client.force_login(User.objects.create_user("sat", password="x"))

    def test_gray_is_white_for_cold_and_dark_for_warm(self):
        from imagery import sat_ir

        cmap = ([(140, 140, 140), (0, 255, 0), (255, 26, 0)], [3.0, -40.0, -60.0])
        img = np.zeros((1, 4, 4), dtype=np.uint8)
        img[0, 0] = (140, 140, 140, 255)      # 3℃ → 어두운 회색
        img[0, 1] = (0, 255, 0, 255)          # -40℃ → 밝은 회색
        img[0, 2] = (255, 26, 0, 255)         # -60℃ → 거의 흰색
        img[0, 3] = (0, 0, 0, 0)              # 자료 없음 → 투명
        buf = io.BytesIO()
        Image.fromarray(img, "RGBA").save(buf, "PNG")
        t = sat_ir.temperature(buf.getvalue(), cmap, ([], []))
        la = np.asarray(Image.open(io.BytesIO(sat_ir.gray_png(t))).convert("LA"))
        g = la[0, :, 0]
        self.assertLess(g[0], g[1])
        self.assertLess(g[1], g[2])
        self.assertGreater(g[2], 230)
        self.assertEqual(la[0, 3, 1], 0)

    def test_stored_frames_cover_offline(self):
        from imagery import sat_ir

        stored = sat_ir.stored()
        self.assertGreaterEqual(len(stored), 6)                 # 저장소에 넣어 둔 지난 영상
        with override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": False}):
            fl, live = sat_ir.frames()
            self.assertFalse(live)
            self.assertEqual([f["ts"] for f in fl], stored[-6:])
            page = self.client.get(reverse("imagery:satellite"))
            self.assertContains(page, "저장 영상")
            png = self.client.get(reverse("imagery:sat_frame", args=[stored[-1]]))
            self.assertEqual(png.status_code, 200)
            self.assertEqual(png.content[:4], b"\x89PNG")
            self.assertEqual(self.client.get(reverse("imagery:sat_frame", args=[123])).status_code, 404)

    def test_live_failure_falls_back_to_stored(self):
        with patch("imagery.sat_ir.latest_ts", side_effect=OSError("offline")):
            page = self.client.get(reverse("imagery:satellite"))
        self.assertContains(page, "저장 영상")


class RadarStoredFallbackTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("radar2", password="x"))

    def test_offline_radar_uses_stored_demo_frames(self):
        with patch("imagery.radar_live.frames", side_effect=OSError("offline")):
            page = self.client.get(reverse("imagery:radar"))
        self.assertContains(page, "?fb=1")
        latest = max(f["ts"] for f in RL._demo_frames())
        old = latest - 6 * 3600                                  # 목록에서 빠진 오래된 시각도 빈 화면이 아니다
        r = self.client.get(reverse("imagery:radar_frame", args=[old]) + "?fb=1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, (RL.DEMO_STORE / "k12.png").read_bytes())
