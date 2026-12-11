# -*- coding: utf-8 -*-

import difflib
from itertools import islice

from django.utils.translation import gettext as _

from wiki.models import PageRevision


def classify_line(line: str) -> str:
    if line.startswith("@@"):
        return "meta"
    if line.startswith("+"):
        return "added"
    if line.startswith("-"):
        return "removed"
    return "context"


def build_diff(old: PageRevision | None, new: PageRevision) -> list[tuple[str, str]]:
    old_title = old.title if old else ""
    old_content = old.content if old else ""

    lines = []
    if old_title != new.title:
        lines.append(("meta", f"{_('Title')}: {old_title} → {new.title}"))

    diff_lines = difflib.unified_diff(old_content.splitlines(), new.content.splitlines(), lineterm="")
    for line in islice(diff_lines, 2, None):
        lines.append((classify_line(line), line))
    return lines
