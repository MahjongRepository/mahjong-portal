# -*- coding: utf-8 -*-

import re
from xml.etree.ElementTree import Element

import markdown
import nh3
from django.conf import settings
from django.utils.safestring import SafeString, mark_safe
from markdown.extensions import Extension
from markdown.inlinepatterns import InlineProcessor

TILES_NOTATION = r"[0-9mpszx_=-]{1,100}"
TILES_FILE = ".svg?h=40"
TILES_TAG = r"\{\{t:(" + TILES_NOTATION + r")\}\}"


def build_tiles_url(notation: str) -> str:
    return f"{settings.WIKI_TILES_URL}{notation}{TILES_FILE}"


class TilesProcessor(InlineProcessor):
    def handleMatch(self, m: re.Match[str], data: str) -> tuple[Element, int, int]:
        image = Element("img")
        image.set("src", build_tiles_url(m.group(1)))
        image.set("alt", m.group(1))
        return image, m.start(0), m.end(0)


class TilesExtension(Extension):
    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.inlinePatterns.register(TilesProcessor(TILES_TAG, md), "wiki_tiles", 175)


def filter_attribute(tag: str, attribute: str, value: str) -> str | None:
    if tag == "img" and attribute == "src":
        is_tiles = re.fullmatch(re.escape(settings.WIKI_TILES_URL) + TILES_NOTATION + re.escape(TILES_FILE), value)
        return value if is_tiles else None
    return value


def render_markdown(text: str) -> SafeString:
    html = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists", TilesExtension()])
    cleaned = nh3.clean(html, attribute_filter=filter_attribute, link_rel="noopener noreferrer nofollow ugc")
    return mark_safe(cleaned)
