from django.test import SimpleTestCase
from django.urls import reverse

from .context_processors import MODES, PLANNED


class MenuStructureTests(SimpleTestCase):
    def test_six_top_groups_in_final_order(self):
        titles = [title for title, _, _ in MODES["general"]["menu"]]
        self.assertEqual(titles, ["기상실황 모니터링", "기상관측실황", "작전기상지원", "기상예보모델", "기상통계", "AI 기상비서"])

    def test_every_menu_link_resolves(self):
        for _, _, items in MODES["general"]["menu"]:
            for _, name, args in items:
                reverse(name, args=args)

    def test_screens_removed_from_menu_keep_their_urls(self):
        # 최종 메뉴에서만 뺀 기존 화면은 주소가 남아 있어야 한다
        for name in ["forecasts:nwp", "observations:current_af", "operations:sun"]:
            reverse(name)
        reverse("core:planned", args=("airlift",))
        reverse("core:planned", args=("fire-code",))
        reverse("core:planned", args=("recon",))

    def test_new_blank_menus_have_planned_entries(self):
        self.assertIn("air-obs", PLANNED)
        self.assertIn("disaster-safety", PLANNED)
        reverse("core:planned", args=("air-obs",))
        reverse("core:planned", args=("disaster-safety",))
