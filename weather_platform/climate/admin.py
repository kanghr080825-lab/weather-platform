from django.contrib import admin

from .models import Outlook, Slide


class SlideInline(admin.TabularInline):
    model = Slide
    extra = 0
    readonly_fields = ("number", "image", "title")
    can_delete = False


@admin.register(Outlook)
class OutlookAdmin(admin.ModelAdmin):
    list_display = ("title", "period", "issued", "author", "status", "created")
    list_filter = ("status",)
    search_fields = ("title", "period", "author")
    readonly_fields = ("status", "convert_log", "created")
    inlines = [SlideInline]
