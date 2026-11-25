from django.contrib import admin

from .models import AirQuality, Airspace, BriefingDoc, Schedule, WeeklyOutlook


@admin.register(Schedule)
class ScheduleAdmin(admin.ModelAdmin):
    list_display = ("date", "start", "end", "base", "subject", "unit", "airspace")
    list_filter = ("date",)


@admin.register(Airspace)
class AirspaceAdmin(admin.ModelAdmin):
    list_display = ("name",)


@admin.register(AirQuality)
class AirQualityAdmin(admin.ModelAdmin):
    list_display = ("date", "region", "pm10", "pm25")


@admin.register(WeeklyOutlook)
class WeeklyOutlookAdmin(admin.ModelAdmin):
    list_display = ("date", "sky", "wind", "high", "low", "precip")


@admin.register(BriefingDoc)
class BriefingDocAdmin(admin.ModelAdmin):
    list_display = ("date", "draft", "updated_at")
    readonly_fields = ("overrides", "drawings", "snapshot")
