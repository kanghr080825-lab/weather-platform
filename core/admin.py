from django.contrib import admin

from .models import AIFeedback, AuditLog, Station, UserProfile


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


@admin.register(AIFeedback)
class AIFeedbackAdmin(admin.ModelAdmin):
    """예보관의 AI 해석 평가(좋아요·나빠요). 해석 개선·강화학습용 자료를 여기서 확인·내보낸다."""

    list_display = ("updated_at", "user", "kind", "ref", "rating", "comment")
    list_filter = ("kind", "rating")
    search_fields = ("ref", "summary", "comment")
    readonly_fields = ("created_at", "updated_at")
