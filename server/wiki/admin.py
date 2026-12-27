# -*- coding: utf-8 -*-

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest

from wiki.models import HOME_SLUG, Page, PageRevision, WikiSettings
from wiki.services import HasChildren, delete_permanently, has_live_children


class PageRevisionInline(admin.TabularInline):
    model = PageRevision
    fk_name = "page"
    extra = 0
    fields = ("number", "title", "author_display", "comment", "created_on")
    readonly_fields = fields

    def get_queryset(self, request: HttpRequest) -> QuerySet[PageRevision]:
        return (
            super()
            .get_queryset(request)
            .select_related("page", "author__attached_player")
            .defer("content", "page__search_text")
        )

    def has_add_permission(self, request: HttpRequest, obj: Page | None = None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Page | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Page | None = None) -> bool:
        return False


class PageAdmin(admin.ModelAdmin):
    list_display = ("language", "slug", "parent", "position", "created_on")

    def get_queryset(self, request: HttpRequest) -> QuerySet[Page]:
        return super().get_queryset(request).select_related("parent").defer("search_text", "parent__search_text")

    inlines = [PageRevisionInline]

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Page | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Page | None = None) -> bool:
        if not request.user.is_superuser or not WikiSettings.is_editing_enabled():
            return False

        return obj is None or (obj.slug != HOME_SLUG and not has_live_children(obj))

    def delete_model(self, request: HttpRequest, obj: Page) -> None:
        try:
            delete_permanently(obj)
        except HasChildren as error:
            raise PermissionDenied from error

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[Page]) -> None:
        with transaction.atomic():
            for page in queryset:
                self.delete_model(request, page)


class WikiSettingsAdmin(admin.ModelAdmin):
    list_display = ("__str__", "editing_enabled", "updated_on")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return super().has_add_permission(request) and not WikiSettings.objects.exists()

    def has_delete_permission(self, request: HttpRequest, obj: WikiSettings | None = None) -> bool:
        return False


admin.site.register(Page, PageAdmin)
admin.site.register(WikiSettings, WikiSettingsAdmin)
