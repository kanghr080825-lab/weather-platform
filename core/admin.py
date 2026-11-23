from django.contrib import admin

from .models import AuditLog, Station, UserProfile


@admin.register(Station)
class StationAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "icao", "branch", "lat", "lon", "runways", "is_airbase")
    list_filter = ("branch", "is_airbase")
    search_fields = ("name", "code", "icao", "aliases")


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "branch", "unit", "clearance", "home_station")
    list_filter = ("role", "branch", "clearance")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "action", "target", "ip")
    list_filter = ("action",)
    readonly_fields = ("created_at", "user", "action", "target", "detail", "ip")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
