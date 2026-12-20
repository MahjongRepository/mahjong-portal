# -*- coding: utf-8 -*-

from django.http import HttpRequest
from django.utils.functional import SimpleLazyObject

from wiki.models import WikiSettings


def wiki_context(request: HttpRequest) -> dict[str, SimpleLazyObject]:
    return {"wiki_editing_enabled": SimpleLazyObject(WikiSettings.is_editing_enabled)}
