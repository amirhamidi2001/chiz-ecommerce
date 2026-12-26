from django.utils.translation import gettext as _
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers

from core.images import image_variant_url

from .models import Category, Comment, Post, PostProductTag, Tag

# ─── Category ─────────────────────────────────────────────────────────────────


@extend_schema_serializer(component_name="PublicBlogCategory")
class CategorySerializer(serializers.ModelSerializer):
    post_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "post_count"]


# ─── Tags ─────────────────────────────────────────────────────────────────────


class TagSerializer(serializers.ModelSerializer):
    """Nested representation of a tag on a post."""

    class Meta:
        model = Tag
        fields = ["id", "name", "slug"]


class TagWithCountSerializer(TagSerializer):
    """Tag-browsing representation; `post_count` comes from the view annotation."""

    post_count = serializers.IntegerField(read_only=True)

    class Meta(TagSerializer.Meta):
        fields = TagSerializer.Meta.fields + ["post_count"]


# ─── Comments ─────────────────────────────────────────────────────────────────


class ReplySerializer(serializers.ModelSerializer):
    """Flat representation of a single reply (no further nesting)."""

    class Meta:
        model = Comment
        fields = ["id", "name", "body", "created_at"]


class CommentSerializer(serializers.ModelSerializer):
    """Top-level comment with nested replies."""

    replies = ReplySerializer(many=True, read_only=True)

    class Meta:
        model = Comment
        fields = ["id", "name", "body", "created_at", "replies"]


class CommentCreateSerializer(serializers.ModelSerializer):
    """
    Serializer used when a visitor submits a comment.
    `post` is injected by the view (not from the request body).
    `parent` is optional — pass a comment PK to reply to an existing comment.
    """

    class Meta:
        model = Comment
        fields = ["id", "name", "email", "website", "body", "parent"]

    def validate_parent(self, value):
        if value is None:
            return value
        # The view injects `post` into self.context during perform_create
        post = self.context.get("post")
        if post and value.post_id != post.pk:
            raise serializers.ValidationError(
                _("Parent comment does not belong to this post.")
            )
        return value


# ─── Posts ────────────────────────────────────────────────────────────────────


class PostListSerializer(serializers.ModelSerializer):
    """
    Lightweight serializer for list views — omits full content and comments
    to keep list payloads small.
    """

    category = CategorySerializer(read_only=True, allow_null=True)
    tags = TagSerializer(many=True, read_only=True)
    cover_image_url = serializers.SerializerMethodField()
    # Both cover sizes (600w card / 1200w hero) so the frontend can build a
    # srcset; `cover_image_url` stays the single-URL field (card on lists, hero
    # on the detail page).
    cover_image_thumbnail_url = serializers.SerializerMethodField()
    cover_image_hero_url = serializers.SerializerMethodField()

    class Meta:
        model = Post
        fields = [
            "id",
            "title",
            "slug",
            "excerpt",
            "cover_image_url",
            "cover_image_thumbnail_url",
            "cover_image_hero_url",
            "category",
            "tags",
            "is_featured",
            "views_count",
            "read_time",
            "created_at",
            "published_at",
        ]

    # Which ImageSpecField feeds `cover_image_url`. List/card context by
    # default; PostDetailSerializer overrides it with the hero variant.
    cover_image_variant = "cover_image_thumbnail"

    def get_cover_image_url(self, obj) -> str | None:
        return image_variant_url(
            obj,
            self.cover_image_variant,
            "cover_image",
            self.context.get("request"),
        )

    def get_cover_image_thumbnail_url(self, obj) -> str | None:
        return image_variant_url(
            obj, "cover_image_thumbnail", "cover_image", self.context.get("request")
        )

    def get_cover_image_hero_url(self, obj) -> str | None:
        return image_variant_url(
            obj, "cover_image_hero", "cover_image", self.context.get("request")
        )


class PostProductTagSerializer(serializers.ModelSerializer):
    """One entry of a post's curated "shop this look" product list."""

    product_id = serializers.IntegerField(source="product.id", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    product_slug = serializers.CharField(source="product.slug", read_only=True)
    product_thumbnail = serializers.SerializerMethodField()
    product_price = serializers.SerializerMethodField()

    class Meta:
        model = PostProductTag
        fields = [
            "product_id",
            "product_name",
            "product_slug",
            "product_thumbnail",
            "product_price",
            "note",
            "order",
        ]

    def get_product_thumbnail(self, obj) -> str | None:
        # "Shop this look" cards are grid-sized -> MEDIUM variant.
        request = self.context.get("request")
        if not request:
            return None
        return image_variant_url(obj.product, "thumbnail_medium", "thumbnail", request)

    def get_product_price(self, obj) -> int | None:
        # The storefront's "starting at" price (cheapest ACTIVE variant, Rial),
        # or None when there is no active variant. Product.lowest_active_price
        # reads the prefetched `variants`; a `.filter(is_active=True)` here would
        # bypass the prefetch cache and cost one query per tagged product.
        return obj.product.lowest_active_price


class PostDetailSerializer(PostListSerializer):
    """
    Full serializer for the post detail endpoint — includes content and comments.
    """

    # Detail page: the larger hero variant instead of the list-card thumbnail.
    cover_image_variant = "cover_image_hero"

    comments = serializers.SerializerMethodField()
    comments_count = serializers.SerializerMethodField()
    # Ordered by PostProductTag.Meta.ordering; always a list ([] when none).
    product_tags = PostProductTagSerializer(many=True, read_only=True)

    class Meta(PostListSerializer.Meta):
        fields = PostListSerializer.Meta.fields + [
            "content",
            "comments_count",
            "comments",
            "product_tags",
        ]

    @extend_schema_field(CommentSerializer(many=True))
    def get_comments(self, obj):
        top_level = obj.comments.filter(is_approved=True, parent__isnull=True)
        return CommentSerializer(top_level, many=True, context=self.context).data

    def get_comments_count(self, obj) -> int:
        return obj.comments.filter(is_approved=True).count()
