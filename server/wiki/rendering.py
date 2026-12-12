# -*- coding: utf-8 -*-

import re
import secrets
from functools import partial
from xml.etree.ElementTree import Element

import markdown
import nh3
from django.conf import settings
from django.utils.safestring import SafeString, mark_safe
from markdown.extensions import Extension
from markdown.inlinepatterns import InlineProcessor
from markdown.treeprocessors import Treeprocessor

TILES_NOTATION = r"[0-9mpszx_=-]{1,100}"
TILES_FILE = ".svg?h=40"
TILES_TAG = r"\{\{t:(" + TILES_NOTATION + r")\}\}"

ROW_ID_PREFIX = "term-"
STASH_PLACEHOLDER = r"\x02[^\x03]*\x03"
ALLOWED_ATTRIBUTES = {**nh3.ALLOWED_ATTRIBUTES, "tr": nh3.ALLOWED_ATTRIBUTES["tr"] | {"id"}}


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


def build_row_id(first_cell_text: str) -> str | None:
    visible_text = re.sub(STASH_PLACEHOLDER, " ", first_cell_text)
    slug = re.sub(r"[\W_]+", "-", visible_text.lower()).strip("-")
    return f"{ROW_ID_PREFIX}{slug}" if slug else None


class TableRowIdsProcessor(Treeprocessor):
    def __init__(self, md: markdown.Markdown, render_token: str) -> None:
        super().__init__(md)
        self.render_token = render_token

    def run(self, root: Element) -> None:
        used_ids: set[str] = set()
        for row in root.iterfind(".//tbody/tr"):
            first_cell = row.find("td")
            if first_cell is None:
                continue

            row_id = build_row_id("".join(first_cell.itertext()))
            if row_id is None or row_id in used_ids:
                continue

            used_ids.add(row_id)
            row.set("id", f"{self.render_token}{row_id}")


class TableRowIdsExtension(Extension):
    def __init__(self, render_token: str) -> None:
        super().__init__()
        self.render_token = render_token

    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.treeprocessors.register(TableRowIdsProcessor(md, self.render_token), "wiki_table_row_ids", 5)


def filter_attribute(render_token: str, tag: str, attribute: str, value: str) -> str | None:
    if tag == "img" and attribute == "src":
        is_tiles = re.fullmatch(re.escape(settings.WIKI_TILES_URL) + TILES_NOTATION + re.escape(TILES_FILE), value)
        return value if is_tiles else None

    if attribute == "id":
        return value.removeprefix(render_token) if value.startswith(render_token) else None

    return value


def render_markdown(text: str) -> SafeString:
    render_token = secrets.token_hex(16)
    html = markdown.markdown(
        text,
        extensions=["tables", "fenced_code", "sane_lists", TilesExtension(), TableRowIdsExtension(render_token)],
    )
    cleaned = nh3.clean(
        html,
        attributes=ALLOWED_ATTRIBUTES,
        attribute_filter=partial(filter_attribute, render_token),
        link_rel="noopener noreferrer nofollow ugc",
    )
    return mark_safe(cleaned)
