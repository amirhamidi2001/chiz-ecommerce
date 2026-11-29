import django_filters

from .models import Post


class PostFilter(django_filters.FilterSet):
    """
    Filterset for the public Post list endpoint.

    Supported query params:
      ?category=<slug>          — filter by category slug
      ?is_featured=true|false   — filter featured posts
      ?tags=<slug>[,<slug>...]  — posts having ANY of the given tag slugs
    """

    category = django_filters.CharFilter(
        field_name="category__slug", lookup_expr="exact"
    )
    is_featured = django_filters.BooleanFilter(field_name="is_featured")
    # Comma-separated, e.g. ?tags=skincare,makeup — same split-then-__in pattern
    # as ProductFilter.skin_type/hair_type. Matches posts with ANY listed tag.
    tags = django_filters.CharFilter(method="filter_tags")

    class Meta:
        model = Post
        fields = ["category", "is_featured", "tags"]

    def filter_tags(self, queryset, name, value):
        tag_slugs = [t.strip() for t in value.split(",") if t.strip()]
        if not tag_slugs:
            # "?tags=" / "?tags=," means no usable filter, as in ProductFilter.
            return queryset
        # distinct(): a post carrying several of the requested tags would
        # otherwise appear once per matching tag.
        return queryset.filter(tags__slug__in=tag_slugs).distinct()
