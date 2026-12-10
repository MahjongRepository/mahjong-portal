# -*- coding: utf-8 -*-

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from wiki.diff import build_diff
from wiki.forms import RESERVED_SLUGS, PageCreateForm, PageEditForm
from wiki.models import HOME_SLUG, Page, PageRevision
from wiki.navigation import PageTree
from wiki.rendering import render_markdown
from wiki.services import EditConflict, PageExists, create_page, save_revision


def latest_with_author(wiki_page: Page) -> PageRevision | None:
    return wiki_page.revisions.select_related("author__attached_player").first()


def require_restore_permission(request: HttpRequest, latest: PageRevision) -> None:
    if latest.deleted and not request.user.is_superuser:
        raise PermissionDenied


def render_page(request: HttpRequest, wiki_page: Page, revision: PageRevision) -> HttpResponse:
    tree = PageTree(wiki_page.language)
    return render(
        request,
        "wiki/page_detail.html",
        {
            "page": "wiki",
            "wiki_page": wiki_page,
            "revision": revision,
            "content": render_markdown(revision.content),
            "pages": tree.entries(),
            "ancestors": tree.ancestors(wiki_page),
        },
    )


def wiki_home(request: HttpRequest) -> HttpResponse:
    wiki_page = Page.objects.filter(language=get_language(), slug=HOME_SLUG).first()
    if wiki_page is None:
        return render(request, "wiki/home.html", {"page": "wiki", "pages": PageTree(get_language()).entries()})
    return render_page(request=request, wiki_page=wiki_page, revision=latest_with_author(wiki_page))


def page_detail(request: HttpRequest, slug: str) -> HttpResponse:
    if slug == HOME_SLUG:
        return redirect("wiki_home")

    wiki_page = Page.objects.filter(language=get_language(), slug=slug).first()
    revision = latest_with_author(wiki_page) if wiki_page else None
    if revision is None or revision.deleted:
        context = {"page": "wiki", "slug": slug, "wiki_page": wiki_page, "pages": PageTree(get_language()).entries()}
        return render(request, "wiki/page_missing.html", context, status=404)
    return render_page(request=request, wiki_page=wiki_page, revision=revision)


@login_required
def page_create(request: HttpRequest, slug: str | None = None) -> HttpResponse:
    language = get_language()
    if slug is not None and (slug in RESERVED_SLUGS or len(slug) > 100):
        raise Http404

    if slug is not None and request.method == "GET" and Page.objects.filter(language=language, slug=slug).exists():
        return redirect("wiki_page_edit", slug)

    parent_choices = None if slug == HOME_SLUG else PageTree(language).parent_choices(None)
    form = PageCreateForm(request.POST if request.method == "POST" else None, parent_choices=parent_choices)
    if slug is not None:
        del form.fields["slug"]

    if form.is_valid():
        page_slug = slug if slug is not None else form.cleaned_data["slug"]
        try:
            wiki_page = create_page(
                language=language,
                slug=page_slug,
                title=form.cleaned_data["title"],
                content=form.cleaned_data["content"],
                comment=form.cleaned_data["comment"],
                author=request.user,
                parent=None if page_slug == HOME_SLUG else form.cleaned_data.get("parent"),
            )
        except PageExists:
            form.add_error(None, _("A page with this address already exists"))
        else:
            return redirect(wiki_page)

    heading = _("Create page") if slug is None else _("Create translation")
    return render(request, "wiki/page_form.html", {"page": "wiki", "form": form, "heading": heading})


@login_required
def page_edit(request: HttpRequest, slug: str) -> HttpResponse:
    wiki_page = get_object_or_404(Page, language=get_language(), slug=slug)
    latest = wiki_page.latest_revision()
    require_restore_permission(request=request, latest=latest)

    tree = PageTree(wiki_page.language)
    parent_choices = None if wiki_page.slug == HOME_SLUG else tree.parent_choices(wiki_page)
    context = {
        "page": "wiki",
        "wiki_page": wiki_page,
        "revision": latest,
        "heading": _("Edit page"),
        "ancestors": tree.ancestors(wiki_page),
    }
    if request.method != "POST":
        initial = {
            "parent": wiki_page.parent_id,
            "title": latest.title,
            "content": latest.content,
            "base_number": latest.number,
        }
        form = PageEditForm(initial=initial, parent_choices=parent_choices)
        return render(request, "wiki/page_form.html", {**context, "form": form})

    form = PageEditForm(request.POST, parent_choices=parent_choices)
    if not form.is_valid():
        return render(request, "wiki/page_form.html", {**context, "form": form})

    try:
        save_revision(
            page=wiki_page,
            base_number=form.cleaned_data["base_number"],
            title=form.cleaned_data["title"],
            content=form.cleaned_data["content"],
            comment=form.cleaned_data["comment"],
            author=request.user,
            parent=form.cleaned_data.get("parent"),
        )
    except EditConflict:
        latest = wiki_page.latest_revision()
        data = request.POST.copy()
        data["base_number"] = latest.number
        return render(
            request,
            "wiki/page_form.html",
            {
                **context,
                "revision": latest,
                "form": PageEditForm(data, parent_choices=parent_choices),
                "conflict": True,
            },
            status=409,
        )

    return redirect(wiki_page)


@login_required
@require_POST
def preview(request: HttpRequest) -> HttpResponse:
    return HttpResponse(render_markdown(request.POST.get("content", "")))


def all_changes(request: HttpRequest) -> HttpResponse:
    revisions = (
        PageRevision.objects.filter(page__language=get_language())
        .select_related("page", "author__attached_player")
        .defer("content")
        .order_by("-created_on", "-id")
    )
    page_obj = Paginator(revisions, 50).get_page(request.GET.get("page"))
    return render(request, "wiki/all_changes.html", {"page": "wiki", "page_obj": page_obj})


def render_history(request: HttpRequest, wiki_page: Page, error: str | None = None, status: int = 200) -> HttpResponse:
    revisions = list(wiki_page.revisions.select_related("author__attached_player").defer("content"))
    return render(
        request,
        "wiki/page_history.html",
        {
            "page": "wiki",
            "wiki_page": wiki_page,
            "revisions": revisions,
            "current": revisions[0],
            "can_revert": request.user.is_authenticated and (request.user.is_superuser or not revisions[0].deleted),
            "error": error,
            "redirect_to": wiki_page.get_absolute_url(),
            "ancestors": PageTree(wiki_page.language).ancestors(wiki_page),
        },
        status=status,
    )


def page_history(request: HttpRequest, slug: str) -> HttpResponse:
    wiki_page = get_object_or_404(Page, language=get_language(), slug=slug)
    return render_history(request=request, wiki_page=wiki_page)


def page_diff(request: HttpRequest, slug: str, number: int) -> HttpResponse:
    wiki_page = get_object_or_404(Page, language=get_language(), slug=slug)
    revision = get_object_or_404(wiki_page.revisions.select_related("author__attached_player"), number=number)
    previous = wiki_page.revisions.filter(number=number - 1).first()
    return render(
        request,
        "wiki/page_diff.html",
        {
            "page": "wiki",
            "wiki_page": wiki_page,
            "revision": revision,
            "diff_lines": build_diff(previous, revision),
            "redirect_to": wiki_page.get_absolute_url(),
            "ancestors": PageTree(wiki_page.language).ancestors(wiki_page),
        },
    )


@login_required
@require_POST
def page_revert(request: HttpRequest, slug: str, number: int) -> HttpResponse:
    try:
        base_number = int(request.POST["base_number"])
    except (KeyError, ValueError):
        return HttpResponseBadRequest()

    wiki_page = get_object_or_404(Page, language=get_language(), slug=slug)
    target = get_object_or_404(wiki_page.revisions, number=number)
    require_restore_permission(request=request, latest=wiki_page.latest_revision())

    comment = _("Reverted to revision %(number)s") % {"number": number}
    try:
        save_revision(
            page=wiki_page,
            base_number=base_number,
            title=target.title,
            content=target.content,
            comment=comment,
            author=request.user,
            parent=wiki_page.parent,
        )
    except EditConflict:
        error = _("The page was changed by someone else; nothing was reverted")
        return render_history(request=request, wiki_page=wiki_page, error=error, status=409)

    messages.success(request, comment)
    return redirect(wiki_page)


@user_passes_test(lambda u: u.is_superuser)
@login_required
def page_delete(request: HttpRequest, slug: str) -> HttpResponse:
    if slug == HOME_SLUG:
        raise Http404

    wiki_page = get_object_or_404(Page, language=get_language(), slug=slug)
    latest = wiki_page.latest_revision()
    if latest.deleted:
        raise Http404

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
                deleted=True,
            )
        except EditConflict:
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
            "ancestors": tree.ancestors(wiki_page),
            "children": tree.children.get(wiki_page.pk, []),
        },
    )
