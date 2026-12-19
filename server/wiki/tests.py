# -*- coding: utf-8 -*-

import threading
from functools import partial
from unittest import skipUnless

from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext

from account.models import User
from player.models import Player
from wiki.diff import build_diff
from wiki.models import Page, PageRevision, WikiSettings
from wiki.search import Snippet


class PageRevisionAuthorDisplayTestCase(TestCase):
    def setUp(self):
        self.page = Page.objects.create(language="en", slug="rules")

    def create_revision(self, user):
        return PageRevision.objects.create(page=self.page, number=1, title="Rules", content="text", author=user)

    def test_author_display_with_attached_player_expect_player_full_name(self):
        player = Player.objects.create(first_name="Ivan", last_name="Petrov", slug="ivan-petrov")
        user = User.objects.create_user(
            username="ivan@example.com", email="ivan@example.com", password=None, attached_player=player
        )
        revision = self.create_revision(user)

        self.assertEqual(revision.author_display, player.full_name)
        self.assertNotIn("ivan@example.com", revision.author_display)

    def test_author_display_without_player_expect_user_id(self):
        user = User.objects.create_user(username="anon@example.com", email="anon@example.com", password=None)
        revision = self.create_revision(user)

        self.assertEqual(revision.author_display, f"User #{user.id}")
        self.assertNotIn("anon@example.com", revision.author_display)

    def test_author_display_without_author_expect_site_name(self):
        revision = self.create_revision(None)

        self.assertEqual(revision.author_display, "Mahjong portal")


@override_settings(STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})
class WikiViewsTestCase(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(username="editor@example.com", email="editor@example.com", password=None)

    def create_page(self, language: str, slug: str, content: str) -> Page:
        page = Page.objects.create(language=language, slug=slug)
        PageRevision.objects.create(page=page, number=1, title="Rules", content=content, author=self.user)
        return page

    def test_wiki_home_expect_seeded_home_page_content(self):
        response = self.client.get("/en/wiki/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "wiki/page_detail.html")
        self.assertContains(response, "<h1>Riichi wiki</h1>")
        self.assertContains(response, '<a href="/ru/wiki/"')

    def test_home_slug_expect_redirect_to_wiki_root(self):
        response = self.client.get("/en/wiki/home/")

        self.assertRedirects(response, "/en/wiki/", fetch_redirect_response=False)

    def test_page_detail_with_markdown_and_script_expect_rendered_and_sanitized(self):
        self.create_page(language="en", slug="rules", content="# Heading\n<script>alert(1)</script>")

        response = self.client.get("/en/wiki/rules/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<h1 id="heading">Heading</h1>')
        self.assertNotContains(response, "<script>alert(1)")

    def test_page_detail_with_image_expect_only_tiles_image_kept(self):
        content = (
            "![tile](/static/tile.png)\n"
            '<img src="/online/x/">\n'
            '<img src="http://tiles.test/api/../admin/1m.svg">\n'
            "hand {{t:123m406p_x77zx_3-3=3m}} and `{{t:1m}}` and {{t:1q}}"
        )
        self.create_page(language="en", slug="rules", content=content)

        with self.settings(WIKI_TILES_URL="http://tiles.test/api/"):
            response = self.client.get("/en/wiki/rules/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<p><img alt="tile">\n<img>\n<img>\nhand <img')
        self.assertContains(
            response, '<img alt="123m406p_x77zx_3-3=3m" src="http://tiles.test/api/123m406p_x77zx_3-3=3m.svg?h=40">'
        )
        self.assertContains(response, "<code>{{t:1m}}</code>")
        self.assertContains(response, "{{t:1q}}")

    def test_page_detail_with_table_expect_row_ids_from_first_cell(self):
        content = (
            "| Термин | Ромадзи | Значение |\n"
            "|---|---|---|\n"
            "| Яку | yaku | Условие |\n"
            "| Дилер (оя) | oya | Игрок на Востоке |\n"
            "| **Живая** стена | — | Часть стены |\n"
            "| Яку | yaku | Повтор |\n"
            "| — | — | Пусто |\n"
        )
        self.create_page(language="ru", slug="glossary", content=content)

        response = self.client.get("/ru/wiki/glossary/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<tr id="term-яку">', count=1)
        self.assertContains(response, '<tr id="term-дилер-оя">', count=1)
        self.assertContains(response, '<tr id="term-живая-стена">', count=1)
        self.assertContains(response, "<tr id=", count=3)

    def test_page_detail_with_raw_html_ids_expect_only_generated_row_ids_kept(self):
        content = (
            '<table><tbody><tr id="navbar"><td>x</td></tr><tr id="term-яку"><td>other</td></tr></tbody></table>\n\n'
            '<p id="term-p">text</p>\n\n'
            "| Term | Meaning |\n|---|---|\n| Яку | Условие |\n| <b>A</b> &amp; B | Entity |\n"
        )
        self.create_page(language="en", slug="rules", content=content)

        response = self.client.get("/en/wiki/rules/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<td>x</td>")
        self.assertContains(response, "<tr><td>other</td></tr>")
        self.assertContains(response, '<tr id="term-яку">\n<td>Яку</td>')
        self.assertContains(response, '<tr id="term-a-b">')
        self.assertContains(response, "<tr id=", count=2)
        self.assertNotContains(response, 'id="navbar"')
        self.assertNotContains(response, 'id="term-p"')

    def test_page_detail_in_other_language_expect_404(self):
        self.create_page(language="en", slug="rules", content="text")

        response = self.client.get("/ru/wiki/rules/")

        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, "wiki/page_missing.html")
        self.assertEqual(response.context["other_versions"], [("English", "/en/wiki/rules/")])
        self.assertContains(response, 'href="/en/wiki/rules/"', count=1, status_code=404)

    def make_superuser(self) -> None:
        self.user.is_superuser = True
        self.user.save()

    def test_create_page_expect_page_with_first_revision(self):
        self.make_superuser()
        self.client.force_login(self.user)

        response = self.client.post(
            "/en/wiki/new/", {"slug": "rules", "title": "Rules", "content": "text", "comment": "first"}
        )

        self.assertRedirects(response, "/en/wiki/rules/", fetch_redirect_response=False)
        page = Page.objects.get(language="en", slug="rules")
        self.assertEqual(list(page.revisions.values_list("number", "title", "author")), [(1, "Rules", self.user.id)])

    def test_create_page_with_reserved_slug_expect_rejected(self):
        self.client.force_login(self.user)

        response = self.client.post("/en/wiki/new/", {"slug": "new", "title": "New", "content": "text"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("slug", response.context["form"].errors)
        self.assertFalse(Page.objects.filter(slug="new").exists())

    def test_create_translation_expect_ru_page_and_en_page_unchanged(self):
        en_page = self.create_page(language="en", slug="rules", content="english text")
        self.make_superuser()
        self.client.force_login(self.user)

        response = self.client.post("/ru/wiki/rules/create/", {"title": "Правила", "content": "русский текст"})

        self.assertRedirects(response, "/ru/wiki/rules/", fetch_redirect_response=False)
        ru_page = Page.objects.get(language="ru", slug="rules")
        self.assertEqual(list(ru_page.revisions.values_list("number", "title")), [(1, "Правила")])
        self.assertEqual(list(en_page.revisions.values_list("number", "content")), [(1, "english text")])

    def test_edit_from_two_tabs_expect_conflict_then_deliberate_overwrite(self):
        page = self.create_page(language="en", slug="rules", content="original")
        self.client.force_login(self.user)

        first = self.client.post("/en/wiki/rules/edit/", {"title": "Rules", "content": "first tab", "base_number": 1})
        second = self.client.post("/en/wiki/rules/edit/", {"title": "Rules", "content": "second tab", "base_number": 1})

        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 409)
        self.assertContains(second, "second tab", status_code=409)

        resubmitted_form = second.context["form"]
        self.assertEqual(resubmitted_form["base_number"].value(), 2)
        third = self.client.post("/en/wiki/rules/edit/", resubmitted_form.data)

        self.assertEqual(third.status_code, 302)
        self.assertEqual(
            list(page.revisions.values_list("number", "content")),
            [(3, "second tab"), (2, "first tab"), (1, "original")],
        )

    def test_anonymous_create_and_edit_expect_login_redirect(self):
        self.create_page(language="en", slug="rules", content="text")

        create_response = self.client.post("/en/wiki/new/", {"slug": "other", "title": "Other", "content": "text"})
        edit_response = self.client.post("/en/wiki/rules/edit/", {"title": "Rules", "content": "x", "base_number": 1})

        self.assertEqual(create_response.status_code, 302)
        self.assertTrue(create_response.url.startswith("/account/login/"))
        self.assertEqual(edit_response.status_code, 302)
        self.assertTrue(edit_response.url.startswith("/account/login/"))
        self.assertFalse(Page.objects.filter(slug="other").exists())

    def test_revert_to_first_revision_expect_new_revision_with_its_content(self):
        page = self.create_page(language="en", slug="rules", content="original")
        PageRevision.objects.create(page=page, number=2, title="Changed", content="changed", author=self.user)
        reverter = User.objects.create_user(
            username="reverter@example.com", email="reverter@example.com", password=None
        )
        self.client.force_login(reverter)

        response = self.client.post("/en/wiki/rules/revert/1/", {"base_number": 2})

        self.assertRedirects(response, "/en/wiki/rules/", fetch_redirect_response=False)
        latest = page.latest_revision()
        self.assertEqual(
            (latest.number, latest.title, latest.content, latest.author), (3, "Rules", "original", reverter)
        )

    def test_revert_with_stale_base_number_expect_409_and_no_new_revision(self):
        page = self.create_page(language="en", slug="rules", content="original")
        PageRevision.objects.create(page=page, number=2, title="Changed", content="changed", author=self.user)
        self.client.force_login(self.user)

        response = self.client.post("/en/wiki/rules/revert/1/", {"base_number": 1})

        self.assertEqual(response.status_code, 409)
        self.assertEqual(page.revisions.count(), 2)

    def test_history_anonymous_expect_author_names_without_emails(self):
        page = self.create_page(language="en", slug="rules", content="original")
        player = Player.objects.create(first_name="Ivan", last_name="Petrov", slug="ivan-petrov")
        player_user = User.objects.create_user(
            username="ivan@example.com", email="ivan@example.com", password=None, attached_player=player
        )
        PageRevision.objects.create(page=page, number=2, title="Rules", content="changed", author=player_user)

        response = self.client.get("/en/wiki/rules/history/")

        self.assertContains(response, player.full_name)
        self.assertContains(response, f"User #{self.user.id}")
        self.assertNotContains(response, "ivan@example.com")
        self.assertNotContains(response, "editor@example.com")

    def test_diff_expect_added_and_removed_lines(self):
        page = self.create_page(language="en", slug="rules", content="kept\nold line")
        PageRevision.objects.create(page=page, number=2, title="Rules", content="kept\nnew line", author=self.user)

        response = self.client.get("/en/wiki/rules/diff/2/")

        self.assertContains(response, '<span class="diff-removed">-old line</span>')
        self.assertContains(response, '<span class="diff-added">+new line</span>')

    def test_build_diff_with_title_change_and_markdown_rule_lines_expect_classified_by_first_character(self):
        page = self.create_page(language="en", slug="rules", content="text\n---\nmore")
        new = PageRevision.objects.create(
            page=page, number=2, title="Laws", content="text\n+++\nmore", author=self.user
        )

        lines = build_diff(page.revisions.get(number=1), new)

        self.assertEqual(
            lines,
            [
                ("meta", "Title: Rules → Laws"),
                ("meta", "@@ -1,3 +1,3 @@"),
                ("context", " text"),
                ("removed", "----"),
                ("added", "++++"),
                ("context", " more"),
            ],
        )


@override_settings(STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})
class WikiEditingDisabledTestCase(TestCase):
    def setUp(self) -> None:
        self.admin = User.objects.create_user(username="admin@example.com", email="admin@example.com", password=None)
        self.admin.is_superuser = True
        self.admin.is_staff = True
        self.admin.save()
        self.page = Page.objects.create(language="en", slug="rules")
        PageRevision.objects.create(page=self.page, number=1, title="Rules", content="first", author=self.admin)
        PageRevision.objects.create(page=self.page, number=2, title="Rules", content="second", author=self.admin)
        self.client.force_login(self.admin)

    def disable_editing(self) -> None:
        WikiSettings.objects.update(editing_enabled=False)

    def test_default_settings_expect_editing_enabled_and_edit_link_shown(self):
        response = self.client.get("/en/wiki/rules/")

        self.assertEqual(list(WikiSettings.objects.values_list("editing_enabled", flat=True)), [True])
        self.assertContains(response, 'href="/en/wiki/rules/edit/"', count=1)
        self.assertNotContains(response, "Wiki editing is temporarily disabled")

    def test_no_settings_row_expect_editing_enabled(self):
        WikiSettings.objects.all().delete()

        self.assertTrue(WikiSettings.is_editing_enabled())

    def test_disabled_expect_superuser_writes_refused_and_nothing_saved(self):
        self.disable_editing()

        responses = [
            self.client.get("/en/wiki/rules/edit/"),
            self.client.post("/en/wiki/rules/edit/", {"title": "Rules", "content": "changed", "base_number": 2}),
            self.client.get("/en/wiki/new/"),
            self.client.post("/en/wiki/new/", {"slug": "other", "title": "Other", "content": "text"}),
            self.client.post("/en/wiki/other/create/", {"title": "Other", "content": "text"}),
            self.client.post("/en/wiki/rules/revert/1/", {"base_number": 2}),
            self.client.post("/en/wiki/rules/delete/", {"base_number": 2}),
        ]

        self.assertEqual([response.status_code for response in responses], [403] * 7)
        self.assertTemplateUsed(responses[0], "wiki/editing_disabled.html")
        self.assertContains(responses[0], "Wiki editing is temporarily disabled", count=2, status_code=403)
        self.assertEqual(list(self.page.revisions.values_list("number", "content")), [(2, "second"), (1, "first")])
        self.assertEqual(list(Page.objects.filter(language="en").values_list("slug", flat=True)), ["home", "rules"])

    def test_disabled_expect_edit_controls_hidden_and_notice_shown(self):
        self.disable_editing()

        detail = self.client.get("/en/wiki/rules/")
        history = self.client.get("/en/wiki/rules/history/")
        missing = self.client.get("/en/wiki/other/")

        self.assertContains(detail, "Wiki editing is temporarily disabled", count=1)
        self.assertNotContains(detail, "/en/wiki/rules/edit/")
        self.assertNotContains(detail, "/en/wiki/rules/delete/")
        self.assertNotContains(detail, "/en/wiki/new/")
        self.assertNotContains(history, "/en/wiki/rules/revert/")
        self.assertNotContains(missing, "/en/wiki/other/create/", status_code=404)

    def test_disabled_anonymous_reader_expect_page_without_notice(self):
        self.disable_editing()
        self.client.logout()

        response = self.client.get("/en/wiki/rules/")

        self.assertContains(response, "second")
        self.assertNotContains(response, "Wiki editing is temporarily disabled")

    def test_admin_expect_toggle_saved_and_no_add_or_delete(self):
        settings_row = WikiSettings.objects.get()

        changelist = self.client.get("/admin/wiki/wikisettings/")
        response = self.client.post(f"/admin/wiki/wikisettings/{settings_row.pk}/change/", {})
        add = self.client.get("/admin/wiki/wikisettings/add/")
        delete = self.client.get(f"/admin/wiki/wikisettings/{settings_row.pk}/delete/")

        self.assertEqual(changelist.status_code, 200)
        self.assertNotContains(changelist, "/admin/wiki/wikisettings/add/")
        self.assertEqual(response.status_code, 302)
        self.assertFalse(WikiSettings.is_editing_enabled())
        self.assertEqual(add.status_code, 403)
        self.assertEqual(delete.status_code, 403)


@override_settings(STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})
class WikiHierarchyTestCase(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(username="editor@example.com", email="editor@example.com", password=None)
        self.rules = self.create_page(slug="rules", title="Rules", parent=None)
        self.yaku = self.create_page(slug="yaku", title="Yaku", parent=self.rules)
        self.tanyao = self.create_page(slug="tanyao", title="Tanyao", parent=self.yaku)

    def create_page(self, slug: str, title: str, parent: Page | None) -> Page:
        page = Page.objects.create(language="en", slug=slug, parent=parent)
        PageRevision.objects.create(page=page, number=1, title=title, content="text", author=self.user, parent=parent)
        return page

    def make_admin(self) -> User:
        admin = User.objects.create_user(username="admin@example.com", email="admin@example.com", password=None)
        admin.is_superuser = True
        admin.save()
        return admin

    def test_page_detail_expect_full_path_in_crumbs_and_section_sidebar(self):
        other = self.create_page(slug="strategy", title="Strategy", parent=None)
        self.create_page(slug="defense", title="Defense", parent=other)

        response = self.client.get("/en/wiki/tanyao/")

        self.assertEqual(
            [(crumb.title, crumb.url) for crumb in response.context["crumbs"]],
            [("Wiki", "/en/wiki/"), ("Rules", "/en/wiki/rules/"), ("Yaku", "/en/wiki/yaku/")],
        )
        self.assertEqual(
            [(item.page.slug, item.expanded, item.current) for item in response.context["tree_items"]],
            [("yaku", True, False), ("tanyao", False, True)],
        )
        self.assertNotContains(response, "/en/wiki/defense/")
        self.assertNotContains(response, "/en/wiki/strategy/")

    def test_home_expect_sections_only_in_directory(self):
        self.create_page(slug="strategy", title="Strategy", parent=None)

        response = self.client.get("/en/wiki/")
        section_page = self.client.get("/en/wiki/strategy/")

        self.assertEqual(response.context["tree_items"], [])
        self.assertEqual(
            [
                (page.slug, [child.slug for child in children])
                for page, children in response.context["directory"].sections
            ],
            [("rules", ["yaku"]), ("strategy", [])],
        )
        self.assertNotContains(response, "/en/wiki/tanyao/")
        self.assertIsNone(section_page.context["directory"])

    def test_siblings_expect_position_first_then_title(self):
        self.create_page(slug="pinfu", title="Pinfu", parent=self.yaku)
        self.create_page(slug="chiitoitsu", title="Chiitoitsu", parent=self.yaku)
        Page.objects.filter(slug="tanyao").update(position=2)
        Page.objects.filter(slug="pinfu").update(position=1)

        response = self.client.get("/en/wiki/yaku/")

        self.assertEqual(
            [page.slug for page, _count in response.context["subpages"]], ["pinfu", "tanyao", "chiitoitsu"]
        )
        self.assertContains(response, "Pages in this section")

    def test_edit_form_expect_parent_choices_without_home_self_and_descendants(self):
        self.client.force_login(self.user)

        response = self.client.get("/en/wiki/yaku/edit/")

        choices = [value for value, _label in response.context["form"].fields["parent"].choices]
        self.assertEqual(choices, ["", "rules"])

    def test_edit_with_new_parent_expect_page_moved_and_revision_saved(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/en/wiki/tanyao/edit/",
            {"parent": "rules", "position": 4, "title": "Tanyao", "content": "text", "base_number": 1},
        )

        self.assertEqual(response.status_code, 302)
        self.tanyao.refresh_from_db()
        self.assertEqual((self.tanyao.parent, self.tanyao.position), (self.rules, 4))
        latest = self.tanyao.latest_revision()
        self.assertEqual((latest.number, latest.parent, latest.position), (2, self.rules, 4))
        history = self.client.get("/en/wiki/tanyao/history/")
        self.assertEqual(history.context["moved_numbers"], {2})
        diff = self.client.get("/en/wiki/tanyao/diff/2/")
        self.assertContains(diff, "<dd>Yaku → Rules</dd>", html=True)
        self.assertContains(diff, "<dd>— → 4</dd>", html=True)

    def test_edit_with_blank_content_expect_allowed_only_for_page_with_subpages(self):
        self.client.force_login(self.user)

        group = self.client.post(
            "/en/wiki/yaku/edit/", {"parent": "rules", "title": "Yaku", "content": "", "base_number": 1}
        )
        leaf = self.client.post(
            "/en/wiki/tanyao/edit/", {"parent": "yaku", "title": "Tanyao", "content": "", "base_number": 1}
        )

        self.assertEqual(group.status_code, 302)
        self.assertEqual(self.yaku.latest_revision().content, "")
        self.assertEqual(leaf.status_code, 200)
        self.assertIn("content", leaf.context["form"].errors)
        self.assertEqual(self.tanyao.latest_revision().number, 1)

    def test_regular_user_edit_section_expect_no_parent_field_and_placement_kept(self):
        self.client.force_login(self.user)

        form = self.client.get("/en/wiki/rules/edit/").context["form"]
        response = self.client.post(
            "/en/wiki/rules/edit/", {"parent": "yaku", "title": "Rules", "content": "new", "base_number": 1}
        )

        self.assertNotIn("parent", form.fields)
        self.assertEqual(response.status_code, 302)
        self.rules.refresh_from_db()
        self.assertIsNone(self.rules.parent)
        self.assertEqual(self.rules.latest_revision().content, "new")

    def test_regular_user_move_page_to_top_level_expect_rejected(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/en/wiki/yaku/edit/", {"parent": "", "title": "Yaku", "content": "text", "base_number": 1}
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("parent", response.context["form"].errors)
        self.yaku.refresh_from_db()
        self.assertEqual(self.yaku.parent, self.rules)

    def test_create_page_at_top_level_expect_only_superuser_allowed(self):
        self.client.force_login(self.user)
        regular = self.client.post("/en/wiki/new/", {"slug": "strategy", "parent": "", "title": "S", "content": "x"})
        self.client.force_login(self.make_admin())
        admin = self.client.post("/en/wiki/new/", {"slug": "strategy", "parent": "", "title": "S", "content": "x"})

        self.assertEqual(regular.status_code, 200)
        self.assertIn("parent", regular.context["form"].errors)
        self.assertRedirects(admin, "/en/wiki/strategy/", fetch_redirect_response=False)
        self.assertIsNone(Page.objects.get(language="en", slug="strategy").parent)

    def test_edit_with_descendant_as_parent_expect_rejected(self):
        self.client.force_login(self.make_admin())

        response = self.client.post(
            "/en/wiki/rules/edit/", {"parent": "tanyao", "title": "Rules", "content": "text", "base_number": 1}
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("parent", response.context["form"].errors)
        self.rules.refresh_from_db()
        self.assertIsNone(self.rules.parent)

    def test_create_page_with_parent_expect_parent_set(self):
        self.client.force_login(self.user)

        self.client.post("/en/wiki/new/", {"slug": "pinfu", "parent": "yaku", "title": "Pinfu", "content": "x"})

        self.assertEqual(Page.objects.get(language="en", slug="pinfu").parent, self.yaku)

    def test_revert_after_move_expect_current_placement_kept(self):
        from wiki.services import save_revision

        save_revision(
            page=self.tanyao,
            base_number=1,
            title="Tanyao",
            content="new",
            comment="",
            author=self.user,
            parent=self.rules,
            position=4,
        )
        self.client.force_login(self.user)

        self.client.post("/en/wiki/tanyao/revert/1/", {"base_number": 2})

        self.tanyao.refresh_from_db()
        latest = self.tanyao.latest_revision()
        self.assertEqual((self.tanyao.parent, self.tanyao.position), (self.rules, 4))
        self.assertEqual((latest.number, latest.content, latest.parent, latest.position), (3, "text", self.rules, 4))

    def test_create_home_with_parent_expect_root_page(self):
        Page.objects.filter(slug="home").delete()
        self.client.force_login(self.user)

        self.client.post("/en/wiki/new/", {"slug": "home", "parent": "rules", "title": "Wiki", "content": "x"})

        self.assertIsNone(Page.objects.get(language="en", slug="home").parent)

    def test_superuser_delete_leaf_expect_deleted_revision_and_hidden_page(self):
        admin = self.make_admin()
        self.client.force_login(admin)

        response = self.client.post("/en/wiki/tanyao/delete/", {"base_number": 1})

        self.assertRedirects(response, "/en/wiki/", fetch_redirect_response=False)
        latest = self.tanyao.latest_revision()
        self.assertEqual((latest.number, latest.deleted, latest.content, latest.author), (2, True, "text", admin))
        detail = self.client.get("/en/wiki/tanyao/")
        self.assertEqual(detail.status_code, 404)
        parent = self.client.get("/en/wiki/yaku/")
        self.assertNotContains(parent, "/en/wiki/tanyao/")

    def test_superuser_delete_page_with_subpages_expect_refused(self):
        self.client.force_login(self.make_admin())

        confirm = self.client.get("/en/wiki/yaku/delete/")
        response = self.client.post("/en/wiki/yaku/delete/", {"base_number": 1})

        self.assertContains(confirm, "/en/wiki/tanyao/edit/")
        self.assertNotContains(confirm, 'name="base_number"')
        self.assertRedirects(response, "/en/wiki/yaku/delete/", fetch_redirect_response=False)
        self.assertEqual(self.yaku.revisions.count(), 1)
        self.tanyao.refresh_from_db()
        self.assertEqual(self.tanyao.parent, self.yaku)

    def test_revert_deleted_page_under_deleted_parent_expect_409_and_page_stays_deleted(self):
        PageRevision.objects.create(page=self.tanyao, number=2, title="Tanyao", content="x", deleted=True)
        PageRevision.objects.create(page=self.yaku, number=2, title="Yaku", content="x", deleted=True)
        self.client.force_login(self.make_admin())

        response = self.client.post("/en/wiki/tanyao/revert/1/", {"base_number": 2})

        self.assertContains(response, "The parent page was deleted", status_code=409)
        self.assertTrue(self.tanyao.latest_revision().deleted)

    def test_all_pages_expect_every_live_page_expanded(self):
        response = self.client.get("/en/wiki/pages/")

        sections = response.context["all_sections"]
        self.assertEqual([section.slug for section, _items in sections], ["rules"])
        self.assertEqual(
            [(item.page.slug, item.expanded) for item in sections[0][1]], [("yaku", True), ("tanyao", False)]
        )
        self.assertEqual(response.context["page_count"], 3)

    def test_save_revision_with_descendant_parent_expect_invalid_placement(self):
        from wiki.services import InvalidPlacement, save_revision

        with self.assertRaises(InvalidPlacement):
            save_revision(
                page=self.rules,
                base_number=1,
                title="Rules",
                content="text",
                comment="",
                author=self.user,
                parent=self.tanyao,
                position=None,
            )

        self.assertEqual(self.rules.revisions.count(), 1)

    def test_read_views_expect_query_count_independent_of_page_count(self):
        urls = [
            "/en/wiki/",
            "/en/wiki/yaku/",
            "/en/wiki/tanyao/",
            "/en/wiki/tanyao/history/",
            "/en/wiki/tanyao/diff/1/",
            "/en/wiki/pages/",
            "/en/wiki/search/?q=text",
            "/en/wiki/changes/",
            "/en/wiki/missing/",
        ]

        def count_queries() -> list[int]:
            counts = []
            for url in urls:
                with CaptureQueriesContext(connection) as queries:
                    self.client.get(url)
                counts.append(len(queries))
            return counts

        before = count_queries()
        for index in range(5):
            self.create_page(slug=f"extra-{index}", title=f"Extra {index}", parent=self.yaku)
            self.create_page(slug=f"other-{index}", title=f"Other {index}", parent=self.rules)
        after = count_queries()

        self.assertEqual(before, after)

    def save_content(self, page: Page, content: str) -> None:
        from wiki.services import save_revision

        latest = page.latest_revision()
        save_revision(
            page=page,
            base_number=latest.number,
            title=latest.title,
            content=content,
            comment="",
            author=self.user,
            parent=page.parent,
            position=page.position,
        )

    def test_search_expect_title_hits_first_then_content_hits_with_clean_snippet(self):
        self.save_content(self.rules, "All about [tanyao](/en/wiki/tanyao/) hands {{t:234m}}")

        response = self.client.get("/en/wiki/search/", {"q": "tanyao"})

        results = list(response.context["results"])
        self.assertEqual([result.page.slug for result in results], ["tanyao", "rules"])
        self.assertEqual(results[1].snippet, Snippet(before="All about ", match="tanyao", after=" hands 234m"))
        self.assertContains(response, "All about <mark>tanyao</mark> hands 234m")
        self.assertContains(response, "2 pages found")
        self.assertContains(response, 'type="search"', count=1)
        self.assertContains(response, 'name="q" value="tanyao"', count=1)

    def test_search_with_other_case_cyrillic_and_yo_expect_match(self):
        ru_page = Page.objects.create(language="ru", slug="glossary")
        PageRevision.objects.create(page=ru_page, number=1, title="Словарь", content="x")
        self.save_content(ru_page, "| Анкан | закрытый кан |\n\nЁлка")

        upper = self.client.get("/ru/wiki/search/", {"q": "АНКАН"}).context["results"]
        yo = self.client.get("/ru/wiki/search/", {"q": "елка"}).context["results"]

        self.assertEqual([result.page.slug for result in upper], ["glossary"])
        self.assertEqual([result.page.slug for result in yo], ["glossary"])

    def test_page_with_three_headings_expect_table_of_contents(self):
        content = "## One\n\ntext\n\n### Two\n\n## Three"
        PageRevision.objects.create(page=self.tanyao, number=2, title="Tanyao", content=content)

        response = self.client.get("/en/wiki/tanyao/")
        short = self.client.get("/en/wiki/yaku/")

        self.assertEqual(
            [(entry.heading.anchor, [h.anchor for h in entry.children]) for entry in response.context["toc"]],
            [("one", ["two"]), ("three", [])],
        )
        self.assertContains(response, '<a href="#two">Two</a>', html=True)
        self.assertEqual(short.context["toc"], [])

    def test_render_page_with_heading_like_row_id_expect_unique_ids(self):
        from wiki.rendering import render_page

        rendered = render_page("## Term Foo\n\n## Wiki nav body\n\n| Term |\n|---|\n| Foo |")

        self.assertEqual(
            [heading.anchor for heading in rendered.headings], ["section-term-foo", "section-wiki-nav-body"]
        )
        self.assertEqual(rendered.html.count('id="term-foo"'), 1)

    def test_search_expect_visible_text_matched_and_link_targets_ignored(self):
        self.save_content(self.rules, "See [this page](/en/wiki/other-article/) and **red** five.")

        hidden = self.client.get("/en/wiki/search/", {"q": "other-article"}).context["results"]
        visible = self.client.get("/en/wiki/search/", {"q": "red  five"}).context["results"]

        self.assertEqual(list(hidden), [])
        self.assertEqual(list(self.client.get("/en/wiki/search/", {"q": "rules see"}).context["results"]), [])
        self.assertEqual(
            [(result.page.slug, str(result.snippet)) for result in visible], [("rules", "See this page and red five.")]
        )

    def test_superuser_edit_deleted_page_expect_restored(self):
        PageRevision.objects.create(page=self.yaku, number=2, title="Yaku", content="text", deleted=True)
        self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)

        self.client.post("/en/wiki/yaku/edit/", {"title": "Yaku", "content": "back", "base_number": 2})

        self.assertFalse(self.yaku.latest_revision().deleted)
        self.assertEqual(self.client.get("/en/wiki/yaku/").status_code, 200)

    def test_regular_user_restore_deleted_page_expect_403_and_page_stays_deleted(self):
        PageRevision.objects.create(page=self.yaku, number=2, title="Yaku", content="text", deleted=True)
        self.client.force_login(self.user)

        edit_form = self.client.get("/en/wiki/yaku/edit/")
        edit = self.client.post("/en/wiki/yaku/edit/", {"title": "Yaku", "content": "back", "base_number": 2})
        revert = self.client.post("/en/wiki/yaku/revert/1/", {"base_number": 2})

        self.assertEqual(edit_form.status_code, 403)
        self.assertEqual(edit.status_code, 403)
        self.assertEqual(revert.status_code, 403)
        self.assertEqual(self.yaku.revisions.count(), 2)
        self.assertNotContains(self.client.get("/en/wiki/yaku/"), "/en/wiki/yaku/edit/", status_code=404)
        self.assertNotContains(self.client.get("/en/wiki/yaku/history/"), "/en/wiki/yaku/revert/")

    def test_regular_user_delete_expect_redirect_and_page_kept(self):
        self.client.force_login(self.user)

        detail = self.client.get("/en/wiki/yaku/")
        response = self.client.post("/en/wiki/yaku/delete/", {"base_number": 1})

        self.assertNotContains(detail, "/en/wiki/yaku/delete/")
        self.assertRedirects(response, "/account/login/?next=/en/wiki/yaku/delete/", fetch_redirect_response=False)
        latest = self.yaku.latest_revision()
        self.assertEqual((latest.number, latest.deleted), (1, False))

    def test_superuser_delete_with_stale_base_number_expect_back_to_confirmation_and_page_kept(self):
        self.client.force_login(self.make_admin())
        PageRevision.objects.create(page=self.tanyao, number=2, title="Tanyao", content="restored", author=self.user)

        response = self.client.post("/en/wiki/tanyao/delete/", {"base_number": 1})

        self.assertRedirects(response, "/en/wiki/tanyao/delete/", fetch_redirect_response=False)
        self.assertFalse(self.tanyao.latest_revision().deleted)

    def test_superuser_delete_home_expect_404_and_no_delete_button(self):
        admin = User.objects.create_user(username="admin@example.com", email="admin@example.com", password=None)
        admin.is_superuser = True
        admin.save()
        self.client.force_login(admin)
        home = Page.objects.get(language="en", slug="home")

        detail = self.client.get("/en/wiki/")
        response = self.client.post("/en/wiki/home/delete/", {"base_number": 1})

        self.assertNotContains(detail, "/en/wiki/home/delete/")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(home.revisions.filter(deleted=True).count(), 0)

    def test_all_changes_anonymous_expect_revisions_of_current_language_newest_first(self):
        PageRevision.objects.create(page=self.yaku, number=2, title="Yaku list", content="new", author=self.user)
        ru_page = Page.objects.create(language="ru", slug="pravila")
        PageRevision.objects.create(page=ru_page, number=1, title="Правила", content="x", author=self.user)

        response = self.client.get("/en/wiki/changes/")

        self.assertEqual(response.status_code, 200)
        revisions = [(revision.page.slug, revision.number) for revision in response.context["page_obj"]]
        self.assertEqual(revisions[0], ("yaku", 2))
        self.assertNotIn(("pravila", 1), revisions)
        self.assertContains(response, "/en/wiki/yaku/diff/2/")
        self.assertNotContains(response, "editor@example.com")

    def test_preview_expect_same_sanitized_html_as_page_and_login_required(self):
        anonymous = self.client.post("/en/wiki/preview/", {"content": "**bold**"})
        self.client.force_login(self.user)

        response = self.client.post("/en/wiki/preview/", {"content": "**bold**\n<script>alert(1)</script>"})

        self.assertEqual(anonymous.status_code, 302)
        self.assertContains(response, "<strong>bold</strong>")
        self.assertNotContains(response, "<script>")
        self.assertEqual(self.client.get("/en/wiki/preview/").status_code, 405)

    def test_create_page_without_slug_expect_slug_from_transliterated_title(self):
        self.client.force_login(self.make_admin())

        response = self.client.post("/ru/wiki/new/", {"slug": "", "title": "Подсчет очков!", "content": "x"})

        self.assertRedirects(response, "/ru/wiki/podschet-ochkov/", fetch_redirect_response=False)

    def test_slug_from_title_expect_browser_rules(self):
        from wiki.forms import slug_from_title

        cases = {
            "Café": "cafe",
            "résumé": "resume",
            "red_five": "red-five",
            "Pre.view": "pre-view",
            "Pre—view": "pre-view",
            "Подсчет очков!": "podschet-ochkov",
        }

        self.assertEqual({title: slug_from_title(title) for title in cases}, cases)

    def test_move_page_expect_query_count_independent_of_depth(self):
        from wiki.services import save_revision

        deep = self.tanyao
        for depth in range(6):
            deep = self.create_page(slug=f"chain-{depth}", title=f"Chain {depth}", parent=deep)
        mover = self.create_page(slug="mover", title="Mover", parent=self.rules)

        counts = []
        for number, parent in [(1, self.yaku), (2, deep)]:
            with CaptureQueriesContext(connection) as queries:
                save_revision(
                    page=mover,
                    base_number=number,
                    title="Mover",
                    content="text",
                    comment="",
                    author=self.user,
                    parent=parent,
                    position=None,
                )
            counts.append(len(queries))

        self.assertEqual(counts[0], counts[1])
        self.assertEqual(Page.objects.get(pk=mover.pk).parent_id, deep.pk)


@skipUnless(connection.vendor == "postgresql", "row locks need PostgreSQL")
class WikiConcurrentPlacementTestCase(TransactionTestCase):
    def setUp(self) -> None:
        from wiki.services import create_page

        self.create_page = create_page
        Page.objects.get_or_create(language="en", slug="home")
        self.section = create_page(
            language="en", slug="rules", title="Rules", content="x", comment="", author=None, parent=None, position=None
        )

    def run_together(self, *actions: object) -> list[str]:
        barrier = threading.Barrier(len(actions))
        outcomes: list[str] = []

        def run(action: object) -> None:
            barrier.wait()
            try:
                action()
                outcomes.append("ok")
            except Exception as error:
                outcomes.append(type(error).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=(action,)) for action in actions]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return sorted(outcomes)

    def move(self, slug: str, parent_slug: str) -> None:
        from wiki.services import save_revision

        page = Page.objects.get(language="en", slug=slug)
        save_revision(
            page=page,
            base_number=page.latest_revision().number,
            title=slug,
            content="x",
            comment="",
            author=None,
            parent=Page.objects.get(language="en", slug=parent_slug),
            position=None,
        )

    def add_page(self, slug: str, parent: Page) -> Page:
        return self.create_page(
            language="en", slug=slug, title=slug, content="x", comment="", author=None, parent=parent, position=None
        )

    def delete(self, page: Page) -> None:
        from wiki.services import save_revision

        save_revision(
            page=page,
            base_number=1,
            title=page.slug,
            content="x",
            comment="",
            author=None,
            parent=page.parent,
            position=None,
            deleted=True,
        )

    def test_reciprocal_moves_expect_one_refused_and_no_cycle(self):
        for attempt in range(5):
            first = self.add_page(slug=f"a{attempt}", parent=self.section).slug
            second = self.add_page(slug=f"b{attempt}", parent=self.section).slug

            outcomes = self.run_together(partial(self.move, first, second), partial(self.move, second, first))

            self.assertEqual(outcomes, ["InvalidPlacement", "ok"])
            parents = dict(Page.objects.filter(slug__in=[first, second]).values_list("slug", "parent__slug"))
            self.assertNotEqual((parents[first], parents[second]), (second, first))

    def test_create_child_while_deleting_parent_expect_never_both(self):
        for attempt in range(5):
            parent = self.add_page(slug=f"p{attempt}", parent=self.section)

            outcomes = self.run_together(partial(self.delete, parent), partial(self.add_page, f"c{attempt}", parent))

            self.assertIn(outcomes, [["HasChildren", "ok"], ["InvalidPlacement", "ok"]])
