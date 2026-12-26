from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view

# The view inherits the default ordering and search backends but is a fixed, sliced list.
related = extend_schema_view(
    get=extend_schema(
        summary="Related posts",
        description="At most 3, newest first, from the same category when it has any.",
        parameters=[
            OpenApiParameter(name, str, OpenApiParameter.QUERY, exclude=True)
            for name in ("ordering", "search")
        ],
    )
)
