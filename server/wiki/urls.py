# -*- coding: utf-8 -*-

from django.urls import path

from wiki.views import (
    all_changes,
    all_pages,
    page_create,
    page_delete,
    page_detail,
    page_diff,
    page_edit,
    page_history,
    page_revert,
    preview,
    search,
    wiki_home,
)

urlpatterns = [
    path("", wiki_home, name="wiki_home"),
    path("new/", page_create, name="wiki_page_create"),
    path("changes/", all_changes, name="wiki_all_changes"),
    path("preview/", preview, name="wiki_preview"),
    path("pages/", all_pages, name="wiki_all_pages"),
    path("search/", search, name="wiki_search"),
    path("<slug:slug>/", page_detail, name="wiki_page"),
    path("<slug:slug>/create/", page_create, name="wiki_page_translate"),
    path("<slug:slug>/edit/", page_edit, name="wiki_page_edit"),
    path("<slug:slug>/history/", page_history, name="wiki_page_history"),
    path("<slug:slug>/diff/<int:number>/", page_diff, name="wiki_page_diff"),
    path("<slug:slug>/revert/<int:number>/", page_revert, name="wiki_page_revert"),
    path("<slug:slug>/delete/", page_delete, name="wiki_page_delete"),
]
