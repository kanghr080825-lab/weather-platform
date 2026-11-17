from django.contrib import admin

from .models import MissionProfile, Pirep, Threshold


class ThresholdInline(admin.TabularInline):
    model = Threshold
    extra = 0


@admin.register(MissionProfile)
class MissionProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "keywords")
    inlines = [ThresholdInline]


@admin.register(Threshold)
class ThresholdAdmin(admin.ModelAdmin):
    list_display = ("mission", "station", "variable", "direction", "limited_value", "nogo_value", "reference")
    list_filter = ("mission", "variable")


@admin.register(Pirep)
class PirepAdmin(admin.ModelAdmin):
    list_display = ("report_time", "area", "aircraft", "altitude_ft", "phenomenon", "intensity")
