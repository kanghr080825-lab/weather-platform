from django.contrib import admin

from .models import DailyClimate


@admin.register(DailyClimate)
class DailyClimateAdmin(admin.ModelAdmin):
    list_display = ("station", "date", "ta_avg", "ta_max", "ta_min", "rn_day", "ws_avg", "hm_avg", "ss_hr")
    list_filter = ("station",)
    date_hierarchy = "date"
