from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _
from imagekit.models import ImageSpecField
from imagekit.processors import ResizeToFill, ResizeToFit

from core.images import WebPConversionMixin
from shop.text_utils import persian_slugify, slug_base_length, unique_slug


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)

    class Meta:
        verbose_name_plural = _("categories")
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(
                Category,
                persian_slugify(self.name, max_length=slug_base_length(Category))
                or "category",
                pk=self.pk,
            )
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Tag(models.Model):
    """
    Fine-grained, multi-valued label on a post. Complements Category, which is
    the single coarse classification (Post.category FK).
    """

    name = models.CharField(max_length=50, unique=True)
    slug = models.SlugField(max_length=60, unique=True, blank=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            # Same slug path as Category/Post (ADR 0002). The collision loop is
            # kept even though `name` is unique: two different names can still
            # transliterate to the same slug (e.g. "Skincare" / "skincare",
            # or Persian spellings that differ only by normalised characters).
            self.slug = unique_slug(
                Tag,
                persian_slugify(self.name, max_length=slug_base_length(Tag)) or "tag",
                pk=self.pk,
            )
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Post(WebPConversionMixin, models.Model):
    webp_fields = ("cover_image",)

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        PUBLISHED = "published", _("Published")

    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=280, unique=True, blank=True)
    excerpt = models.TextField(max_length=500, blank=True)
    content = models.TextField()
    cover_image = models.ImageField(upload_to="blog/covers/", blank=True, null=True)
    # List/card tile (blog listing, related posts, sidebar) and the detail-page
    # hero. The hero only FITS (object-cover in the page does the final crop).
    cover_image_thumbnail = ImageSpecField(
        source="cover_image",
        processors=[ResizeToFill(600, 400, upscale=False)],
        format="WEBP",
        options={"quality": 80},
    )
    cover_image_hero = ImageSpecField(
        source="cover_image",
        processors=[ResizeToFit(1200, 1200, upscale=False)],
        format="WEBP",
        options={"quality": 88},
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="blog_posts",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="posts",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    is_featured = models.BooleanField(default=False, db_index=True)
    # "Shop this look": products featured in the post, with per-link order and
    # note stored on the explicit through model. `through` is a string because
    # PostProductTag is defined below (it needs Post for its own FK).
    # NOTE: `post.products.all()` is ordered by Product's Meta.ordering, NOT by
    # the through model's. Anything that renders the curated list must read
    # `post.product_tags` (ordered by `order`), never `post.products`.
    products = models.ManyToManyField(
        "shop.Product",
        through="PostProductTag",
        related_name="tagged_in_posts",
        blank=True,
    )
    # Plain M2M (no through model): tags carry no per-link order or metadata,
    # unlike products (PostProductTag).
    tags = models.ManyToManyField(Tag, related_name="posts", blank=True)
    views_count = models.PositiveIntegerField(default=0)
    # Auto-calculated on save, ~200 words/min
    read_time = models.PositiveSmallIntegerField(
        default=1, help_text=_("Estimated reading time in minutes")
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(
                Post,
                persian_slugify(self.title, max_length=slug_base_length(Post))
                or "post",
                pk=self.pk,
            )
        # Auto-calculate read time based on content word count (~200 wpm)
        word_count = len(self.content.split())
        self.read_time = max(1, round(word_count / 200))
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class PostProductTag(models.Model):
    """
    A product featured in a post, with its position and an optional caption
    ("Step 1: Cleanser"). Explicit through model for Post.products so the
    curated list keeps its order and can carry per-link metadata.
    """

    post = models.ForeignKey(
        Post, on_delete=models.CASCADE, related_name="product_tags"
    )
    product = models.ForeignKey(
        "shop.Product", on_delete=models.CASCADE, related_name="blog_mentions"
    )
    order = models.PositiveSmallIntegerField(default=0)
    note = models.CharField(
        max_length=200,
        blank=True,
        help_text=_(
            "Optional short annotation, e.g. 'Step 1: Cleanser' or "
            "'Featured shade: 320'."
        ),
    )

    class Meta:
        # `id` is the tiebreaker: `order` defaults to 0, so an editor who never
        # sets it would otherwise get an arbitrary (and unstable) order from
        # Postgres for rows with equal `order`.
        ordering = ["order", "id"]
        unique_together = ("post", "product")

    def __str__(self):
        return f"{self.post.title} → {self.product.name}"


class Comment(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="comments")
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="replies",
    )
    name = models.CharField(max_length=100)
    email = models.EmailField()
    website = models.URLField(blank=True)
    body = models.TextField()
    is_approved = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Comment by {self.name} on «{self.post.title}»"
