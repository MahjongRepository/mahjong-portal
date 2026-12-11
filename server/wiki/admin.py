# -*- coding: utf-8 -*-

from django.contrib import admin
from django.http import HttpRequest

from wiki.models import Page, PageRevision


class PageRevisionInline(admin.TabularInline):
    model = PageRevision
    extra = 0
    fields = ("number", "title", "author_display", "comment", "created_on")
    readonly_fields = fields

    def has_add_permission(self, request: HttpRequest, obj: Page | None = None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Page | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Page | None = None) -> bool:
        return False


class PageAdmin(admin.ModelAdmin):
    list_display = ("language", "slug", "parent", "created_on")
    inlines = [PageRevisionInline]

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Page | None = None) -> bool:
        return False


admin.site.register(Page, PageAdmin)
