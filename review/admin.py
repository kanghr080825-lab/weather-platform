from django.contrib import admin

from .models import Draft, DraftRevision


class RevisionInline(admin.TabularInline):
    model = DraftRevision
    extra = 0
    readonly_fields = ("version", "action", "edited_by", "comment", "created_at")


@admin.register(Draft)
class DraftAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "status", "version", "confidence", "created_at", "reviewer")
    list_filter = ("status", "kind", "confidence")
    inlines = [RevisionInline]
