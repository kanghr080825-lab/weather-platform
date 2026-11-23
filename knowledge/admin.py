from django.contrib import admin

from .indexer import index_document
from .models import Document, IndexEntry


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "doc_type", "classification", "published_at", "author")
    list_filter = ("doc_type", "classification")
    search_fields = ("title", "body")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        index_document(obj)  # 저장 즉시 색인 갱신


@admin.register(IndexEntry)
class IndexEntryAdmin(admin.ModelAdmin):
    list_display = ("title", "data_type", "chunk_no", "classification", "valid_time", "blocked")
    list_filter = ("data_type", "classification", "blocked")
    search_fields = ("title", "text")
