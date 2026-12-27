# -*- coding: utf-8 -*-

import difflib
from itertools import islice

from django.utils.translation import gettext as _

from wiki.models import PageRevision

MAX_DIFF_LINES = 2000


def classify_line(line: str) -> str:
    if line.startswith("@@"):
        return "meta"
    if line.startswith("+"):
        return "added"
    if line.startswith("-"):
        return "removed"
    return "context"


def build_diff(old: PageRevision | None, new: PageRevision) -> list[tuple[str, str]] | None:
    """Return None when a version has too many lines: difflib's time grows with their cube at worst."""
    old_title = old.title if old else ""
    old_lines = old.content.splitlines() if old else []
    new_lines = new.content.splitlines()
    if max(len(old_lines), len(new_lines)) > MAX_DIFF_LINES:
        return None

    lines = []
    if old_title != new.title:
        lines.append(("meta", f"{_('Title')}: {old_title} → {new.title}"))

    diff_lines = difflib.unified_diff(old_lines, new_lines, lineterm="")
    for line in islice(diff_lines, 2, None):
        lines.append((classify_line(line), line))
    return lines
