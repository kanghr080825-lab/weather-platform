from django.contrib import admin

from .models import Detection, ImageProduct


class DetectionInline(admin.TabularInline):
    model = Detection
    extra = 0


@admin.register(ImageProduct)
class ImageProductAdmin(admin.ModelAdmin):
    list_display = ("kind", "product", "valid_time", "source", "classification")
    list_filter = ("kind", "product", "classification")
    inlines = [DetectionInline]
