from django.contrib import admin

from .models import Forecast, ForecastPoint, WeatherWarning


@admin.register(Forecast)
class ForecastAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "station", "issue_time", "valid_from", "valid_to", "classification")
    list_filter = ("kind", "classification")


@admin.register(ForecastPoint)
class ForecastPointAdmin(admin.ModelAdmin):
    list_display = ("station", "model", "issue_time", "valid_time", "wind_speed_kt", "visibility_m", "ceiling_ft",
                    "precip_mm")
    list_filter = ("model", "station")


@admin.register(WeatherWarning)
class WeatherWarningAdmin(admin.ModelAdmin):
    list_display = ("area", "kind", "level", "issued_at", "valid_until", "active")
    list_filter = ("active", "level", "kind")
    filter_horizontal = ("stations",)
