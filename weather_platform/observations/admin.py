from django.contrib import admin

from .models import Observation


@admin.register(Observation)
class ObservationAdmin(admin.ModelAdmin):
    list_display = ("station", "obs_time", "source", "wind_dir", "wind_speed_kt", "visibility_m",
                    "ceiling_ft", "temperature_c", "qc_flag")
    list_filter = ("source", "qc_flag", "station")
    date_hierarchy = "obs_time"
