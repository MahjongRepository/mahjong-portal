# -*- coding: utf-8 -*-

from collections.abc import Callable
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import OuterRef, QuerySet, Subquery
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.utils.translation import override
from django.views.decorators.http import require_POST

from wiki.diff import build_diff
from wiki.forms import PageCreateForm, PageEditForm
from wiki.models import (
    HOME_SLUG,
    MAX_CONTENT_LENGTH,
    MAX_NEW_PAGES_PER_DAY,
    RESERVED_SLUGS,
    SLUG_MAX_LENGTH,
    Page,
    PageRevision,
    WikiSettings,
)
from wiki.navigation import Crumb, PageTree, TreeItem
from wiki.rendering import build_toc, render_markdown, render_saved_page
from wiki.search import search_pages
from wiki.services import (
    EditConflict,
    HasChildren,
    InvalidPlacement,
    NothingChanged,
    PageExists,
    TooManyNewPages,
    create_page,
    save_revision,
)

TOC_MIN_HEADINGS = 3
REVISIONS_PER_PAGE = 50


def wiki_pages() -> QuerySet[Page]:
    return Page.objects.defer("search_text")


def latest_revisions(language: str, slug: str) -> QuerySet[PageRevision]:
    return (
        PageRevision.objects.filter(page__language=language, page__slug=slug)
        .select_related("page")
        .defer("page__search_text")
        .order_by("-number")
    )


def require_restore_permission(request: HttpRequest, latest: PageRevision) -> None:
    if latest.deleted and not request.user.is_superuser:
        raise PermissionDenied


def require_loaded_revision(base_number: int, latest: PageRevision) -> None:
    """The permission checks looked at `latest`, so a save based on any other revision has not been checked."""
    if base_number != latest.number:
        raise EditConflict


def require_editing_enabled(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    @wraps(view)
    def wrapper(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        if not WikiSettings.is_editing_enabled():
            context = {"page": "wiki", "crumbs": root_crumbs()}
            return render(request, "wiki/editing_disabled.html", context, status=403)

        return view(request, *args, **kwargs)

    return wrapper


def build_tree_items(tree: PageTree, section: Page, current: Page, listed: frozenset[int]) -> list[TreeItem]:
    items = tree.items(tree.children.get(section.pk, []), current, omit=listed)
    return items if any(not item.current for item in items) else []


def nav_context(tree: PageTree, page: Page, listed: frozenset[int] = frozenset()) -> dict:
    current = tree.pages.get(page.pk, page)
    section = tree.section_of(current)
    items = [] if section is None else build_tree_items(tree=tree, section=section, current=current, listed=listed)
    return {"nav_section": section if items else None, "tree_items": items}


def build_crumbs(tree: PageTree, page: Page, page_title: str | None = None) -> list[Crumb]:
    return tree.crumbs(page=page, home_url=reverse("wiki_home"), page_title=page_title)


def root_crumbs() -> list[Crumb]:
    return [Crumb(title=_("Wiki"), url=reverse("wiki_home"))]


def show_page(request: HttpRequest, wiki_page: Page, revision: PageRevision) -> HttpResponse:
    tree = PageTree(wiki_page.language)
    rendered = render_saved_page(revision.content)
    subpages = [(child, len(tree.children.get(child.pk, []))) for child in tree.children.get(wiki_page.pk, [])]
    toc = build_toc(rendered.headings) if len(rendered.headings) >= TOC_MIN_HEADINGS else []
    return render(
        request,
        "wiki/page_detail.html",
        {
            "page": "wiki",
            "wiki_page": wiki_page,
            "revision": revision,
            "content": rendered.html,
            "toc": toc,
            "crumbs": build_crumbs(tree=tree, page=wiki_page),
            "subpages": subpages,
            "create_parent": wiki_page.slug if wiki_page.slug != HOME_SLUG else "",
            "directory": tree.directory() if wiki_page.slug == HOME_SLUG else None,
            **nav_context(tree=tree, page=wiki_page, listed=frozenset(child.pk for child, _count in subpages)),
        },
    )


def wiki_home(request: HttpRequest) -> HttpResponse:
    revision = latest_revisions(language=get_language(), slug=HOME_SLUG).first()
    if revision is None:
        tree = PageTree(get_language())
        context = {
            "page": "wiki",
            "directory": tree.directory(),
            "crumbs": [Crumb(title=_("Wiki"), url=None, current=True)],
        }
        return render(request, "wiki/home.html", context)
    return show_page(request=request, wiki_page=revision.page, revision=revision)


def all_pages(request: HttpRequest) -> HttpResponse:
    tree = PageTree(get_language())
    sections = [
        (section, tree.items(tree.children.get(section.pk, []), current=None, expand_all=True))
        for section in tree.sections()
    ]
    orphans = tree.items(tree.orphans, current=None, expand_all=True)
    context = {
        "page": "wiki",
        "all_sections": sections,
        "orphans": orphans,
        "page_count": sum(len(items) + 1 for _section, items in sections) + len(orphans),
        "crumbs": root_crumbs(),
    }
    return render(request, "wiki/all_pages.html", context)


def search(request: HttpRequest) -> HttpResponse:
    query = request.GET.get("q", "").strip()[:100]
    results = None
    if query:
        results = search_pages(tree=PageTree(get_language()), query=query, page_number=request.GET.get("page"))
    context = {"page": "wiki", "query": query, "results": results, "crumbs": root_crumbs()}
    return render(request, "wiki/search.html", context)


def live_other_versions(slug: str, language: str) -> QuerySet[Page]:
    latest_deleted = PageRevision.objects.filter(page=OuterRef("pk")).order_by("-number").values("deleted")[:1]
    return (
        Page.objects.filter(slug=slug)
        .exclude(language=language)
        .alias(deleted=Subquery(latest_deleted))
        .filter(deleted=False)
        .only("language", "slug")
        .order_by("language")
    )


def other_language_versions(slug: str, language: str) -> list[tuple[str, str]]:
    names = dict(settings.LANGUAGES)
    versions = []
    for other in live_other_versions(slug=slug, language=language):
        with override(other.language):
            versions.append((names.get(other.language, other.language), other.get_absolute_url()))
    return versions


def page_detail(request: HttpRequest, slug: str) -> HttpResponse:
    if slug == HOME_SLUG:
        return redirect("wiki_home")

    revision = latest_revisions(language=get_language(), slug=slug).first()
    if revision is None or revision.deleted:
        context = {
            "page": "wiki",
            "slug": slug,
            "wiki_page": revision.page if revision else None,
            "other_versions": [] if revision else other_language_versions(slug=slug, language=get_language()),
            "can_create": len(slug) <= SLUG_MAX_LENGTH,
            "crumbs": root_crumbs(),
        }
        return render(request, "wiki/page_missing.html", context, status=404)

    return show_page(request=request, wiki_page=revision.page, revision=revision)


@login_required
@require_editing_enabled
def page_create(request: HttpRequest, slug: str | None = None) -> HttpResponse:
    language = get_language()
    if slug is not None and (slug in RESERVED_SLUGS or len(slug) > SLUG_MAX_LENGTH):
        raise Http404

    if slug is not None and request.method == "GET" and Page.objects.filter(language=language, slug=slug).exists():
        return redirect("wiki_page_edit", slug)

    parent_choices = None if slug == HOME_SLUG else PageTree(language).parent_choices(None)
    form = PageCreateForm(
        request.POST if request.method == "POST" else None,
        parent_choices=parent_choices,
        allow_root=request.user.is_superuser,
        initial={"parent": request.GET.get("parent", "")},
    )
    if slug is not None:
        del form.fields["slug"]

    if form.is_valid():
        page_slug = slug if slug is not None else form.cleaned_data["slug"]
        is_home = page_slug == HOME_SLUG
        try:
            wiki_page = create_page(
                language=language,
                slug=page_slug,
                title=form.cleaned_data["title"],
                content=form.cleaned_data["content"],
                comment=form.cleaned_data["comment"],
                author=request.user,
                parent=None if is_home else form.cleaned_data.get("parent"),
                position=None if is_home else form.cleaned_data.get("position"),
            )
        except PageExists:
            form.add_error(None, _("A page with this address already exists"))
        except TooManyNewPages:
            message = _("You can create at most %(max)s pages in 24 hours. Try again later.")
            form.add_error(None, message % {"max": MAX_NEW_PAGES_PER_DAY})
        except InvalidPlacement as error:
            form.add_error("parent" if "parent" in form.fields else None, str(error))
        else:
            return redirect(wiki_page)

    is_translation = slug is not None and live_other_versions(slug=slug, language=language).exists()
    heading = _("Create translation") if is_translation else _("Create page")
    crumbs = [*root_crumbs(), Crumb(title=heading, url=None, current=True)]
    return render(request, "wiki/page_form.html", {"page": "wiki", "form": form, "heading": heading, "crumbs": crumbs})


@login_required
@require_editing_enabled
def page_edit(request: HttpRequest, slug: str) -> HttpResponse:
    latest = (
        latest_revisions(language=get_language(), slug=slug)
        .select_related("page__parent")
        .defer("page__parent__search_text")
        .first()
    )
    if latest is None:
        raise Http404

    wiki_page = latest.page
    require_restore_permission(request=request, latest=latest)

    tree = PageTree(wiki_page.language)
    can_place = wiki_page.slug != HOME_SLUG and (request.user.is_superuser or wiki_page.parent_id is not None)
    parent_choices = tree.parent_choices(wiki_page) if can_place else None
    form_options = {
        "parent_choices": parent_choices,
        "allow_root": request.user.is_superuser,
        "content_required": not tree.children.get(wiki_page.pk),
    }
    context = {
        "page": "wiki",
        "wiki_page": wiki_page,
        "revision": latest,
        "heading": _("Edit page"),
        "crumbs": [
            *build_crumbs(tree=tree, page=wiki_page, page_title=latest.title),
            Crumb(title=_("Edit page"), url=None, current=True),
        ],
        "siblings": tree.children.get(wiki_page.parent_id, []) if can_place else [],
    }
    if request.method != "POST":
        initial = {
            "parent": wiki_page.parent.slug if wiki_page.parent else "",
            "position": wiki_page.position,
            "title": latest.title,
            "content": latest.content,
            "base_number": latest.number,
        }
        form = PageEditForm(initial=initial, **form_options)
        return render(request, "wiki/page_form.html", {**context, "form": form})

    form = PageEditForm(request.POST, **form_options)
    if not form.is_valid():
        return render(request, "wiki/page_form.html", {**context, "form": form})

    try:
        require_loaded_revision(base_number=form.cleaned_data["base_number"], latest=latest)
        save_revision(
            page=wiki_page,
            base_number=form.cleaned_data["base_number"],
            title=form.cleaned_data["title"],
            content=form.cleaned_data["content"],
            comment=form.cleaned_data["comment"],
            author=request.user,
            parent=form.cleaned_data["parent"] if can_place else wiki_page.parent,
            position=form.cleaned_data["position"] if can_place else wiki_page.position,
        )
    except InvalidPlacement as error:
        form.add_error("parent", str(error))
        return render(request, "wiki/page_form.html", {**context, "form": form})
    except NothingChanged:
        form.add_error(None, _("You have not changed anything"))
        return render(request, "wiki/page_form.html", {**context, "form": form})
    except EditConflict:
        latest = wiki_page.latest_revision()
        if latest is None:
            raise Http404 from None

        data = request.POST.copy()
        data["base_number"] = latest.number
        return render(
            request,
            "wiki/page_form.html",
            {
                **context,
                "revision": latest,
                "form": PageEditForm(data, **form_options),
                "conflict": True,
            },
            status=409,
        )

    return redirect(wiki_page)


@login_required
@require_POST
@require_editing_enabled
def preview(request: HttpRequest) -> HttpResponse:
    content = request.POST.get("content", "")
    if len(content) > MAX_CONTENT_LENGTH:
        return HttpResponse(status=413)

    return HttpResponse(render_markdown(content))


def all_changes(request: HttpRequest) -> HttpResponse:
    revisions = (
        PageRevision.objects.filter(page__language=get_language())
        .select_related("page", "author__attached_player")
        .defer("content", "page__search_text")
        .order_by("-created_on", "-id")
    )
    page_obj = Paginator(revisions, 50).get_page(request.GET.get("page"))
    context = {"page": "wiki", "page_obj": page_obj, "crumbs": root_crumbs()}
    return render(request, "wiki/all_changes.html", context)


def placement(revision: PageRevision) -> tuple[int | None, int | None]:
    return revision.parent_id, revision.position


def render_history(request: HttpRequest, wiki_page: Page, error: str | None = None, status: int = 200) -> HttpResponse:
    history = wiki_page.revisions.select_related("author__attached_player").defer("content")
    current = history.first()
    if current is None:
        raise Http404

    page_obj = Paginator(history, REVISIONS_PER_PAGE).get_page(request.GET.get("page"))
    offset = page_obj.start_index() - 1
    shown_and_next_older = list(history[offset : offset + REVISIONS_PER_PAGE + 1])
    revisions = shown_and_next_older[:REVISIONS_PER_PAGE]
    moved = {
        newer.number
        for newer, older in zip(shown_and_next_older, shown_and_next_older[1:], strict=False)
        if placement(newer) != placement(older)
    }
    tree = PageTree(wiki_page.language)
    return render(
        request,
        "wiki/page_history.html",
        {
            "page": "wiki",
            "wiki_page": wiki_page,
            "page_obj": page_obj,
            "revisions": revisions,
            "moved_numbers": moved,
            "show_titles": any(revision.title != current.title for revision in revisions),
            "current": current,
            "can_revert": request.user.is_authenticated and (request.user.is_superuser or not current.deleted),
            "error": error,
            "redirect_to": wiki_page.get_absolute_url(),
            "crumbs": build_crumbs(tree=tree, page=wiki_page, page_title=current.title),
            **nav_context(tree=tree, page=wiki_page),
        },
        status=status,
    )


def page_history(request: HttpRequest, slug: str) -> HttpResponse:
    wiki_page = get_object_or_404(wiki_pages(), language=get_language(), slug=slug)
    return render_history(request=request, wiki_page=wiki_page)


def page_diff(request: HttpRequest, slug: str, number: int) -> HttpResponse:
    wiki_page = get_object_or_404(wiki_pages(), language=get_language(), slug=slug)
    adjacent = wiki_page.revisions.select_related("author__attached_player").filter(number__in=[number - 1, number])
    revisions = {revision.number: revision for revision in adjacent}
    if number not in revisions:
        raise Http404

    revision = revisions[number]
    previous = revisions.get(number - 1)
    tree = PageTree(wiki_page.language)
    moved = previous is not None and placement(previous) != placement(revision)
    return render(
        request,
        "wiki/page_diff.html",
        {
            "page": "wiki",
            "wiki_page": wiki_page,
            "revision": revision,
            "previous": previous,
            "moved": moved,
            "restored": previous is not None and previous.deleted and not revision.deleted,
            "old_parent": tree.pages.get(previous.parent_id) if moved else None,
            "new_parent": tree.pages.get(revision.parent_id) if moved else None,
            "diff_lines": build_diff(previous, revision),
            "redirect_to": wiki_page.get_absolute_url(),
            "crumbs": build_crumbs(tree=tree, page=wiki_page, page_title=revision.title),
            **nav_context(tree=tree, page=wiki_page),
        },
    )


@login_required
@require_POST
@require_editing_enabled
def page_revert(request: HttpRequest, slug: str, number: int) -> HttpResponse:
    try:
        base_number = int(request.POST["base_number"])
    except (KeyError, ValueError):
        return HttpResponseBadRequest()

    latest = latest_revisions(language=get_language(), slug=slug).first()
    if latest is None:
        raise Http404

    wiki_page = latest.page
    target = get_object_or_404(wiki_page.revisions, number=number)
    require_restore_permission(request=request, latest=latest)
    if len(target.content) > MAX_CONTENT_LENGTH:
        error = _("Revision %(number)s is too long to be restored") % {"number": number}
        return render_history(request=request, wiki_page=wiki_page, error=error, status=409)

    comment = _("Reverted to revision %(number)s") % {"number": number}
    try:
        require_loaded_revision(base_number=base_number, latest=latest)
        save_revision(
            page=wiki_page,
            base_number=base_number,
            title=target.title,
            content=target.content,
            comment=comment,
            author=request.user,
            parent=wiki_page.parent,
            position=wiki_page.position,
        )
    except EditConflict:
        error = _("The page was changed by someone else; nothing was reverted")
        return render_history(request=request, wiki_page=wiki_page, error=error, status=409)
    except NothingChanged:
        error = _("The page is already the same as revision %(number)s") % {"number": number}
        return render_history(request=request, wiki_page=wiki_page, error=error, status=409)
    except InvalidPlacement as error:
        message = _("%(reason)s. Edit the page to choose where it goes.") % {"reason": str(error).rstrip(".")}
        return render_history(request=request, wiki_page=wiki_page, error=message, status=409)

    messages.success(request, comment)
    return redirect(wiki_page)


@user_passes_test(lambda u: u.is_superuser)
@login_required
@require_editing_enabled
def page_delete(request: HttpRequest, slug: str) -> HttpResponse:
    if slug == HOME_SLUG:
        raise Http404

    latest = latest_revisions(language=get_language(), slug=slug).first()
    if latest is None or latest.deleted:
        raise Http404

    wiki_page = latest.page
    if request.method == "POST":
        try:
            base_number = int(request.POST["base_number"])
        except (KeyError, ValueError):
            return HttpResponseBadRequest()
        try:
            save_revision(
                page=wiki_page,
                base_number=base_number,
                title=latest.title,
                content=latest.content,
                comment=_("Page deleted"),
                author=request.user,
                parent=wiki_page.parent,
                position=wiki_page.position,
                deleted=True,
            )
        except (EditConflict, HasChildren):
            return redirect("wiki_page_delete", slug)
        messages.success(request, _('Page "%(title)s" was deleted') % {"title": latest.title})
        return redirect("wiki_home")

    tree = PageTree(wiki_page.language)
    return render(
        request,
        "wiki/page_delete.html",
        {
            "page": "wiki",
            "wiki_page": wiki_page,
            "title": latest.title,
            "base_number": latest.number,
            "crumbs": build_crumbs(tree=tree, page=wiki_page, page_title=latest.title),
            "subpages": tree.children.get(wiki_page.pk, []),
            **nav_context(tree=tree, page=wiki_page),
        },
    )
