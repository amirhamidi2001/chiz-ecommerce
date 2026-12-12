"""
LatestPostsFeed (GET /api/blog/feed/): valid RSS, published posts only, FRONTEND domain
links (the same principle as the sitemap, see core/sitemaps.py), newest first, capped at 20.
"""

import re
from datetime import timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from blog.feeds import FEED_ITEM_LIMIT, LatestPostsFeed, plain_text
from blog.models import Post
from blog.tests.conftest import DraftPostFactory, PostFactory, UserFactory
from core.tests.sitemap_helpers import BACKEND_HOST
from shop.social_preview import STORE_NAME

FRONTEND_URL = "https://chiz.example"
FRONTEND = urlparse(FRONTEND_URL)
DC = "{http://purl.org/dc/elements/1.1/}"


@pytest.fixture(autouse=True)
def frontend_settings(settings):
    """A frontend origin that differs from the backend host the request arrives on."""
    settings.FRONTEND_URL = FRONTEND_URL
    settings.ALLOWED_HOSTS = [BACKEND_HOST, "testserver"]


def url():
    return reverse("blog:blog-rss-feed")


def get_feed(client, **extra):
    """Fetch the feed as a reader would; returns (response, parsed <rss> root)."""
    response = client.get(url(), HTTP_HOST=BACKEND_HOST, **extra)
    assert response.status_code == 200
    return response, ET.fromstring(response.content)  # ParseError if not well-formed


def items_of(root):
    return root.findall("channel/item")


def titles(root):
    return [item.findtext("title") for item in items_of(root)]


def make_post(days_ago, **kwargs):
    kwargs.setdefault("title", f"Post {days_ago} days ago")
    return PostFactory(
        published_at=timezone.now() - timedelta(days=days_ago, minutes=1), **kwargs
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Valid RSS
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
class TestFeedDocument:

    def test_public_url(self):
        assert url() == "/api/blog/feed/"

    def test_returns_200_rss_content_type_and_parseable_xml(self, client):
        PostFactory.create_batch(2)

        response = client.get(url(), HTTP_HOST=BACKEND_HOST)  # anonymous reader

        assert response.status_code == 200
        assert response["Content-Type"].startswith("application/rss+xml")
        root = ET.fromstring(response.content)  # raises ParseError if malformed
        assert root.tag == "rss"
        assert root.get("version") == "2.0"
        assert root.find("channel") is not None

    def test_channel_metadata(self, client):
        _, root = get_feed(client)
        channel = root.find("channel")

        assert STORE_NAME in channel.findtext("title")
        assert channel.findtext("description")
        assert channel.findtext("language") == "fa"
        # The page this feed describes: the blog listing on the SPA, NOT the API host.
        assert channel.findtext("link") == f"{FRONTEND_URL}/blog"

    def test_language_is_persian_whatever_the_reader_asks_for(self, client):
        _, root = get_feed(client, HTTP_ACCEPT_LANGUAGE="en")
        assert root.findtext("channel/language") == "fa"

    def test_no_posts_is_a_valid_empty_feed(self, client):
        _, root = get_feed(client)
        assert items_of(root) == []

    def test_persian_text_round_trips_through_the_xml(self, client):
        PostFactory(title="راهنمای خرید ضدآفتاب", excerpt="خلاصه‌ی مقاله")

        _, root = get_feed(client)

        (item,) = items_of(root)
        assert item.findtext("title") == "راهنمای خرید ضدآفتاب"
        assert item.findtext("description") == "خلاصه‌ی مقاله"


# ═══════════════════════════════════════════════════════════════════════════════
# Published only
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
def test_only_published_posts_appear(client):
    PostFactory(title="Live post")
    DraftPostFactory(title="Secret draft")

    response, root = get_feed(client)

    assert titles(root) == ["Live post"]
    assert "Secret draft" not in response.content.decode()


# ═══════════════════════════════════════════════════════════════════════════════
# FRONTEND domain (regression test for the sitemap's domain-resolution bug class)
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
class TestFrontendDomain:

    def test_every_item_link_and_guid_uses_the_frontend_domain(self, client):
        PostFactory.create_batch(3)

        response, root = get_feed(client)

        items = items_of(root)
        assert len(items) == 3
        for item in items:
            for tag in ("link", "guid"):
                parsed = urlparse(item.findtext(tag))
                assert parsed.netloc == FRONTEND.netloc, item.findtext(tag)
                assert parsed.scheme == FRONTEND.scheme, item.findtext(tag)
        # Nothing the reader can click names the API host. (The ONLY backend URL in the
        # document is atom:link rel="self", the feed's own address.)
        clickable = [root.findtext("channel/link")] + [
            item.findtext(tag) for item in items for tag in ("link", "guid")
        ]
        for value in clickable:
            assert BACKEND_HOST not in value and "testserver" not in value, value

    def test_item_link_is_the_spas_canonical_blog_route(self, client):
        PostFactory(title="Hello", slug="hello-world")

        _, root = get_feed(client)

        (item,) = items_of(root)
        # SPA route /blog/:slug: no /api, no trailing slash — as in BlogSitemap.
        assert item.findtext("link") == f"{FRONTEND_URL}/blog/hello-world"
        assert item.findtext("guid") == f"{FRONTEND_URL}/blog/hello-world"

    def test_persian_titled_post_links_to_its_transliterated_slug(self, client):
        post = PostFactory(title="راهنمای خرید ضدآفتاب", slug="")
        post.refresh_from_db()
        assert post.slug and post.slug.isascii()

        _, root = get_feed(client)

        (item,) = items_of(root)
        assert item.findtext("link") == f"{FRONTEND_URL}/blog/{post.slug}"

    def test_a_frontend_path_prefix_is_honoured(self, client, settings):
        settings.FRONTEND_URL = "https://chiz.example/shop/"
        PostFactory(slug="hello-world")

        _, root = get_feed(client)

        assert root.findtext("channel/link") == "https://chiz.example/shop/blog"
        assert (
            items_of(root)[0].findtext("link")
            == "https://chiz.example/shop/blog/hello-world"
        )

    def test_the_request_host_does_not_change_item_urls(self, client, settings):
        settings.ALLOWED_HOSTS = [BACKEND_HOST, "other-api.example", "testserver"]
        PostFactory(slug="hello-world")

        response = client.get(url(), HTTP_HOST="other-api.example")
        root = ET.fromstring(response.content)

        assert items_of(root)[0].findtext("link") == f"{FRONTEND_URL}/blog/hello-world"

    @pytest.mark.parametrize(
        "bad", ["", "chiz.example", "/relative", "ftp://x.example"]
    )
    def test_a_misconfigured_frontend_url_fails_loudly(self, client, settings, bad):
        settings.FRONTEND_URL = bad
        PostFactory()
        # Same rule as the sitemaps: never silently publish links to the wrong host.
        with pytest.raises(ImproperlyConfigured, match="FRONTEND_URL"):
            client.get(url(), HTTP_HOST=BACKEND_HOST)


# ═══════════════════════════════════════════════════════════════════════════════
# Order and cap
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
class TestOrderAndCap:

    def test_newest_published_first(self, client):
        # Created out of order on purpose: the feed must follow published_at.
        make_post(3, title="three days ago")
        make_post(1, title="yesterday")
        make_post(10, title="ten days ago")
        make_post(2, title="two days ago")

        _, root = get_feed(client)

        assert titles(root) == [
            "yesterday",
            "two days ago",
            "three days ago",
            "ten days ago",
        ]

    def test_pubdate_is_the_published_at_instant(self, client):
        post = make_post(2)

        _, root = get_feed(client)

        pub = parsedate_to_datetime(items_of(root)[0].findtext("pubDate"))
        assert (
            abs((pub - post.published_at).total_seconds()) < 1
        )  # RSS has 1s resolution

    def test_post_without_published_at_is_dated_by_created_at_not_pinned_first(
        self, client
    ):
        # published_at is optional and never auto-set. Postgres sorts NULL FIRST on DESC,
        # so ordering on the raw column would put this OLD post at the top for good.
        recent = make_post(1, title="recent")
        middle = make_post(10, title="middle")
        undated = PostFactory(title="undated", published_at=None)
        Post.objects.filter(pk=undated.pk).update(
            created_at=timezone.now() - timedelta(days=20)
        )

        _, root = get_feed(client)

        assert titles(root) == ["recent", "middle", "undated"]
        undated_item = items_of(root)[2]
        assert undated_item.findtext("pubDate")  # dated, not missing
        assert recent and middle

    def test_capped_at_20_items_keeping_the_newest(self, client):
        assert FEED_ITEM_LIMIT == 20
        for days_ago in range(1, 26):  # 25 published posts
            make_post(days_ago, title=f"day {days_ago:02d}")

        _, root = get_feed(client)

        got = titles(root)
        assert len(got) == 20
        assert got == [f"day {d:02d}" for d in range(1, 21)]  # newest 20, in order
        assert "day 21" not in got and "day 25" not in got

    def test_exactly_20_posts_are_all_listed(self, client):
        for days_ago in range(1, 21):
            make_post(days_ago)
        _, root = get_feed(client)
        assert len(items_of(root)) == 20


# ═══════════════════════════════════════════════════════════════════════════════
# Item content
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
class TestItemDescription:

    def test_excerpt_is_preferred(self, client):
        PostFactory(excerpt="The editor's summary.", content="<p>Long body</p>")
        _, root = get_feed(client)
        assert items_of(root)[0].findtext("description") == "The editor's summary."

    def test_falls_back_to_content_as_plain_text_without_leaking_markup_or_code(
        self, client
    ):
        PostFactory(
            excerpt="",
            content=(
                "<p>Hello <b>world</b> &amp; friends</p>"
                "<script>stealCookies()</script><style>p{color:red}</style>"
                "<p>Second paragraph</p>"
            ),
        )

        _, root = get_feed(client)

        # ElementTree has already un-escaped the XML: "&" here proves the text was
        # escaped exactly once (a double-escape would read "&amp;").
        assert (
            items_of(root)[0].findtext("description")
            == "Hello world & friends Second paragraph"
        )

    def test_long_content_is_truncated_on_a_word_boundary_not_mid_tag(self, client):
        PostFactory(excerpt="", content="<p>" + " ".join(["lorem"] * 400) + "</p>")

        _, root = get_feed(client)

        text = items_of(root)[0].findtext("description")
        assert len(text) <= 300
        assert text.endswith("…")
        assert "<" not in text and ">" not in text

    def test_plain_text_helper_edge_cases(self):
        assert plain_text(None) == ""
        assert plain_text("a < b and c > d") == "a < b and c > d"
        assert plain_text("  multi \n\t space ") == "multi space"
        assert plain_text("<STYLE type='x'>a{}</STYLE >ok") == "ok"


@pytest.mark.django_db
class TestItemAuthor:

    def test_real_profile_name_is_used(self, client):
        author = UserFactory()
        author.profile.first_name, author.profile.last_name = "سارا", "احمدی"
        author.profile.save()
        PostFactory(author=author)

        _, root = get_feed(client)

        assert items_of(root)[0].findtext(f"{DC}creator") == "سارا احمدی"

    def test_nameless_profile_falls_back_to_the_brand_never_the_placeholder(
        self, client
    ):
        # Profile.get_fullname() returns the placeholder "new user" here.
        author = UserFactory()
        assert author.profile.first_name == "" and author.profile.last_name == ""
        PostFactory(author=author)

        response, root = get_feed(client)

        assert items_of(root)[0].findtext(f"{DC}creator") == STORE_NAME
        body = response.content.decode()
        assert "new user" not in body and "کاربر جدید" not in body

    def test_only_one_name_set_is_used_as_is(self, client):
        author = UserFactory()
        author.profile.first_name = "Sara"
        author.profile.save()
        PostFactory(author=author)

        _, root = get_feed(client)

        assert items_of(root)[0].findtext(f"{DC}creator") == "Sara"

    def test_post_whose_author_was_deleted_still_renders(self, client):
        PostFactory(author=None)

        _, root = get_feed(client)

        assert items_of(root)[0].findtext(f"{DC}creator") == STORE_NAME

    def test_no_email_is_ever_published(self, client):
        author = UserFactory()
        PostFactory(author=author)

        response, root = get_feed(client)

        assert items_of(root)[0].find("author") is None  # RSS <author> carries an email
        assert "@" not in response.content.decode().replace("xmlns", "")


# ═══════════════════════════════════════════════════════════════════════════════
# Efficiency
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
def test_query_count_does_not_grow_with_the_number_of_posts(client):
    for i in range(3):
        make_post(i + 1)
    with CaptureQueriesContext(connection) as few:
        get_feed(client)

    for i in range(3, 15):
        make_post(i + 1)
    with CaptureQueriesContext(connection) as many:
        get_feed(client)

    # Author + profile are select_related: no per-item query for the byline.
    assert len(many) == len(few)


# ═══════════════════════════════════════════════════════════════════════════════
# Drift guard against the frontend's copy (same approach as dashboard's
# test_province_sync.py: parse the JS with a regex rather than run it)
# ═══════════════════════════════════════════════════════════════════════════════

FRONTEND_SRC = Path(__file__).resolve().parents[3] / "frontend" / "src"


class TestFrontendDiscoveryLinkStaysInSync:
    """
    The blog listing page advertises this feed with <link rel="alternate">. It repeats the
    feed's title and builds its URL from the API base; edit either side without the other
    and a reader would see two different feed names, or the link would 404.
    """

    def test_frontend_feed_title_matches_the_channel_title(self):
        source = (FRONTEND_SRC / "constants" / "seo.js").read_text(encoding="utf-8")
        match = re.search(
            r"BLOG_FEED_TITLE\s*=\s*`\$\{STORE_NAME\} \| ([^`]+)`", source
        )
        assert match, "BLOG_FEED_TITLE not found in frontend/src/constants/seo.js"
        assert LatestPostsFeed.title == f"{STORE_NAME} | {match.group(1)}"

    def test_frontend_builds_the_feed_path_the_backend_serves(self):
        # The SPA appends this to VITE_API_BASE_URL, which ends in "/api".
        source = (FRONTEND_SRC / "utils" / "seo.js").read_text(encoding="utf-8")
        match = re.search(r"\}(/blog/feed/)`", source)
        assert match, "blogFeedUrl not found in frontend/src/utils/seo.js"
        assert url() == f"/api{match.group(1)}"
