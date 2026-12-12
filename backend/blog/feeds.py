"""
RSS feed of the latest published blog posts (``GET /api/blog/feed/``).

Same domain principle as the sitemap (see ``core/sitemaps.py``): this project is
decoupled, so Django serves the feed but the pages it describes live on the SPA at
``settings.FRONTEND_URL``. Django's syndication framework would otherwise build every
relative URL against the request host (the API), so the channel ``<link>`` and every item
``<link>``/``<guid>`` are written out as absolute FRONTEND URLs here. Only the feed's own
``atom:link rel="self"`` points at the backend, which is correct: that is where the feed
is served from.

Item URLs are the SPA's canonical ``/blog/<slug>`` (no trailing slash), exactly as
``BlogSitemap`` lists them.
"""

import html
import re

from django.contrib.syndication.views import Feed
from django.db.models.functions import Coalesce
from django.utils.feedgenerator import Rss201rev2Feed
from django.utils.html import strip_tags
from django.utils.text import Truncator

from core.sitemaps import frontend_base_url, frontend_slug
from shop.social_preview import STORE_NAME  # the brand name, "Chiz"

from .models import Post

FEED_ITEM_LIMIT = 20
DESCRIPTION_MAX_CHARS = 300


# <script>/<style> bodies are code, not prose: strip_tags() drops the tags but KEEPS what
# is inside them, which would put JavaScript or CSS into a reader's summary.
_CODE_BLOCKS = re.compile(
    r"<(script|style)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL
)


def plain_text(value):
    """
    HTML (or plain text) -> single-spaced plain text with entities decoded.

    The result is XML-escaped by the feed writer, so it must not be escaped here (that
    would show readers a literal "&amp;"). A space is put before every tag so text on
    either side of a block element ("</p><p>") does not run together.
    """
    value = _CODE_BLOCKS.sub(" ", value or "").replace("<", " <")
    return " ".join(html.unescape(strip_tags(value)).split())


class LatestPostsFeed(Feed):
    feed_type = Rss201rev2Feed
    title = f"{STORE_NAME} | مجله زیبایی"
    description = f"آخرین مقالات و راهنماهای زیبایی و مراقبت از پوست از {STORE_NAME}."
    # Channel <language>. Explicit rather than the default (the request's negotiated
    # language): this is a Persian feed whatever Accept-Language a reader sends.
    language = "fa"

    def link(self):
        # The page this feed describes: the blog LISTING on the SPA.
        return f"{frontend_base_url()}/blog"

    def items(self):
        # A published post can have no published_at (it is only set by hand or by the
        # seeder), and Postgres sorts NULLs FIRST on DESC, which would pin such posts to
        # the top forever. Fall back to created_at, as the SPA does when it shows a date.
        return (
            Post.objects.filter(status=Post.Status.PUBLISHED)
            .exclude(slug="")
            .annotate(feed_date=Coalesce("published_at", "created_at"))
            .select_related("author__profile")
            .order_by("-feed_date", "-id")[:FEED_ITEM_LIMIT]
        )

    def item_title(self, item):
        return item.title

    def item_description(self, item):
        # Plain text: `content` is HTML, and cutting HTML at N characters leaves broken
        # tags in a reader. The excerpt is the editor's own summary and is preferred.
        return Truncator(plain_text(item.excerpt or item.content)).chars(
            DESCRIPTION_MAX_CHARS
        )

    def item_link(self, item):
        return f"{frontend_base_url()}/blog/{frontend_slug(item.slug)}"

    def item_pubdate(self, item):
        return item.feed_date

    def item_author_name(self, item):
        # Profile.get_fullname() returns the placeholder "new user" for a profile with
        # no name, which must never be published as a byline, so read the names directly.
        profile = getattr(item.author, "profile", None)
        name = f"{profile.first_name} {profile.last_name}".strip() if profile else ""
        return name or STORE_NAME
