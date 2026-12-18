# -*- coding: utf-8 -*-

from django.test import TestCase, override_settings

from account.models import User
from player.models import Player
from wiki.diff import build_diff
from wiki.models import Page, PageRevision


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
        self.assertContains(response, "<h1>Heading</h1>")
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

    def test_create_page_expect_page_with_first_revision(self):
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
class WikiHierarchyTestCase(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(username="editor@example.com", email="editor@example.com", password=None)
        self.rules = self.create_page(slug="rules", title="Rules", parent=None)
        self.yaku = self.create_page(slug="yaku", title="Yaku", parent=self.rules)
        self.tanyao = self.create_page(slug="tanyao", title="Tanyao", parent=self.yaku)

    def create_page(self, slug: str, title: str, parent: Page | None) -> Page:
        page = Page.objects.create(language="en", slug=slug, parent=parent)
        PageRevision.objects.create(page=page, number=1, title=title, content="text", author=self.user)
        return page

    def test_page_detail_expect_ancestor_breadcrumbs_and_nested_sidebar(self):
        response = self.client.get("/en/wiki/tanyao/")

        self.assertEqual([page.slug for page in response.context["ancestors"]], ["rules", "yaku"])
        self.assertContains(response, '<a href="/en/wiki/yaku/">Yaku</a>')
        self.assertEqual(
            [(page.slug, depth) for page, depth in response.context["pages"]],
            [("home", 0), ("rules", 0), ("yaku", 1), ("tanyao", 2)],
        )

    def test_edit_form_expect_parent_choices_without_home_self_and_descendants(self):
        self.client.force_login(self.user)

        response = self.client.get("/en/wiki/yaku/edit/")

        choices = [value for value, _label in response.context["form"].fields["parent"].choices]
        self.assertEqual(choices, ["", str(self.rules.pk)])

    def test_edit_with_new_parent_expect_page_moved_and_revision_saved(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/en/wiki/tanyao/edit/", {"parent": self.rules.pk, "title": "Tanyao", "content": "text", "base_number": 1}
        )

        self.assertEqual(response.status_code, 302)
        self.tanyao.refresh_from_db()
        self.assertEqual(self.tanyao.parent, self.rules)
        self.assertEqual(self.tanyao.revisions.count(), 2)

    def test_edit_with_descendant_as_parent_expect_rejected(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/en/wiki/rules/edit/", {"parent": self.tanyao.pk, "title": "Rules", "content": "text", "base_number": 1}
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("parent", response.context["form"].errors)
        self.rules.refresh_from_db()
        self.assertIsNone(self.rules.parent)

    def test_create_page_with_parent_expect_parent_set(self):
        self.client.force_login(self.user)

        self.client.post("/en/wiki/new/", {"slug": "pinfu", "parent": self.yaku.pk, "title": "Pinfu", "content": "x"})

        self.assertEqual(Page.objects.get(language="en", slug="pinfu").parent, self.yaku)

    def test_revert_expect_parent_kept(self):
        PageRevision.objects.create(page=self.tanyao, number=2, title="Tanyao", content="new", author=self.user)
        self.client.force_login(self.user)

        self.client.post("/en/wiki/tanyao/revert/1/", {"base_number": 2})

        self.tanyao.refresh_from_db()
        self.assertEqual(self.tanyao.parent, self.yaku)
        self.assertEqual(self.tanyao.revisions.count(), 3)

    def test_create_home_with_parent_expect_root_page(self):
        Page.objects.filter(slug="home").delete()
        self.client.force_login(self.user)

        self.client.post("/en/wiki/new/", {"slug": "home", "parent": self.rules.pk, "title": "Wiki", "content": "x"})

        self.assertIsNone(Page.objects.get(language="en", slug="home").parent)

    def test_superuser_delete_expect_deleted_revision_hidden_page_and_children_moved_to_root(self):
        admin = User.objects.create_user(username="admin@example.com", email="admin@example.com", password=None)
        admin.is_superuser = True
        admin.save()
        self.client.force_login(admin)

        confirm = self.client.get("/en/wiki/yaku/delete/")
        response = self.client.post("/en/wiki/yaku/delete/", {"base_number": 1})

        self.assertContains(confirm, "Tanyao")
        self.assertRedirects(response, "/en/wiki/", fetch_redirect_response=False)
        latest = self.yaku.latest_revision()
        self.assertEqual((latest.number, latest.deleted, latest.content, latest.author), (2, True, "text", admin))
        self.tanyao.refresh_from_db()
        self.assertIsNone(self.tanyao.parent)
        detail = self.client.get("/en/wiki/yaku/")
        self.assertEqual(detail.status_code, 404)
        self.assertContains(detail, "/en/wiki/yaku/history/", status_code=404)
        self.assertNotIn(self.yaku, [page for page, _depth in detail.context["pages"]])
        changes = self.client.get("/en/wiki/changes/")
        self.assertEqual(changes.context["page_obj"][0], latest)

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
        admin = User.objects.create_user(username="admin@example.com", email="admin@example.com", password=None)
        admin.is_superuser = True
        admin.save()
        self.client.force_login(admin)
        PageRevision.objects.create(page=self.yaku, number=2, title="Yaku", content="restored", author=self.user)

        response = self.client.post("/en/wiki/yaku/delete/", {"base_number": 1})

        self.assertRedirects(response, "/en/wiki/yaku/delete/", fetch_redirect_response=False)
        self.assertFalse(self.yaku.latest_revision().deleted)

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
        self.assertTrue(Page.objects.filter(pk=home.pk).exists())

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
        self.client.force_login(self.user)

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
