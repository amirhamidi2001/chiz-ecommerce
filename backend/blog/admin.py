from django.contrib import admin
from django.utils.html import format_html

from core.admin_mixins import ContentValidatedImageAdminMixin
from core.validators import BLOG_COVER_MAX_MB

from .models import Category, Comment, Post, PostProductTag, Tag


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "slug"]
    # No prepopulated slug: the admin JS strips every non-ASCII character, so a
    # Persian name would pre-fill "" or a lossy "c". Left blank, save() builds the
    # slug with persian_slugify (ADR 0002).
    search_fields = ["name"]


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ["name", "slug"]
    # No prepopulated slug (same reason as Category): save() builds it with
    # persian_slugify (ADR 0002).
    search_fields = ["name"]


class CommentInline(admin.TabularInline):
    model = Comment
    fk_name = "post"
    extra = 0
    readonly_fields = ["name", "email", "website", "body", "created_at", "parent"]
    fields = ["name", "email", "body", "is_approved", "created_at", "parent"]
    can_delete = True
    show_change_link = True


class PostProductTagInline(admin.TabularInline):
    model = PostProductTag
    extra = 1
    # Needs ProductAdmin.search_fields (set: name, slug, ...).
    autocomplete_fields = ["product"]
    fields = ["product", "order", "note"]


@admin.register(Post)
class PostAdmin(ContentValidatedImageAdminMixin, admin.ModelAdmin):
    image_upload_limits = {"cover_image": BLOG_COVER_MAX_MB}
    list_display = [
        "title",
        "category",
        "status",
        "is_featured",
        "views_count",
        "read_time",
        "created_at",
        "cover_preview",
    ]
    list_filter = ["status", "is_featured", "category", "created_at"]
    search_fields = ["title", "excerpt", "content"]
    # No prepopulated slug: the admin JS strips every non-ASCII character, so a
    # Persian name would pre-fill "" or a lossy "c". Left blank, save() builds the
    # slug with persian_slugify (ADR 0002).
    readonly_fields = [
        "views_count",
        "read_time",
        "created_at",
        "updated_at",
        "cover_preview",
    ]
    date_hierarchy = "created_at"
    ordering = ["-created_at"]
    inlines = [PostProductTagInline, CommentInline]
    filter_horizontal = ("tags",)

    fieldsets = (
        (
            "Content",
            {
                "fields": (
                    "title",
                    "slug",
                    "excerpt",
                    "content",
                    "cover_image",
                    "cover_preview",
                )
            },
        ),
        (
            "Publishing",
            {
                "fields": (
                    "category",
                    "tags",
                    "status",
                    "is_featured",
                    "published_at",
                )
            },
        ),
        (
            "Metadata",
            {
                "fields": (
                    "views_count",
                    "read_time",
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    def cover_preview(self, obj):
        if obj.cover_image:
            return format_html(
                '<img src="{}" style="max-height:80px;border-radius:4px;" />',
                obj.cover_image.url,
            )
        return "—"

    cover_preview.short_description = "Cover"


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ["name", "email", "post", "parent", "is_approved", "created_at"]
    list_filter = ["is_approved", "created_at"]
    search_fields = ["name", "email", "body"]
    readonly_fields = ["created_at"]
    actions = ["approve_comments", "reject_comments"]

    @admin.action(description="Approve selected comments")
    def approve_comments(self, request, queryset):
        queryset.update(is_approved=True)

    @admin.action(description="Reject selected comments")
    def reject_comments(self, request, queryset):
        queryset.update(is_approved=False)
