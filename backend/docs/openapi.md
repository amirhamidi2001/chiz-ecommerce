# OpenAPI schema

drf-spectacular is the only schema generator (`drf-yasg` was installed but unused, and is removed).

| What | Where |
|---|---|
| Raw schema | `/api/schema/` |
| Swagger UI | `/api/schema/swagger/` |
| ReDoc | `/api/schema/redoc/` |
| Settings | `SPECTACULAR_SETTINGS` in `core/settings/base.py` |

```
python manage.py spectacular --file schema.yaml --validate --fail-on-warn
```

`--validate` on its own is not enough: drf-spectacular reports a view it cannot document as an
"Error", skips its bodies, and still exits 0. `--fail-on-warn` makes that fail.
`core/tests/test_schema.py` runs the same check in the test suite.

## Adding or changing an endpoint

* Annotations live in `<app>/schema.py`; the view takes one decorator, `@schema.<name>`.
  Serializers defined there only describe responses. Nothing reads or renders data with them.
* A hand-written response shape can drift from its view. Add the endpoint to
  `ResponseConformanceTests`, which checks real bodies and rejects undocumented fields.
* Type every `SerializerMethodField`, and give nullable nested serializers `allow_null=True`.

## Audit status (2026-12)

Before: 52 views were documented with no request or response bodies. Now generation has no errors
or warnings, and every DRF route under `/api/` is listed.

**Checked against real responses:** about 37 of 163 operations (catalogue reads, guest cart,
checkout, payment start, reorder, main account reads, admin reports and main admin lists), success
responses only.

**Still to do, in priority order:**

1. Conformance checks for auth and OTP, coupon apply, wishlist, reviews, stock alerts, chat, blog.
2. Conformance checks for admin writes, bulk import and export.
3. Error responses. Many are documented only as "an object keyed by field", and 401, 403 and
   throttling responses are mostly not listed.
4. Summaries for plain CRUD operations.
5. Review descriptions that come from view and serializer docstrings. Some contain internal task
   notes, and the schema endpoint is public.

**Deliberately absent:** `/api/health/ready/` (plain Django view), the API root, the RSS feed, the
schema endpoints, the sitemap and `/share/product/<slug>`.

## Open issues found during the audit

* `?ordering=` on `/api/products/{slug}/related/` and `/api/blog/posts/{slug}/related/` returns 500:
  the views inherit the default ordering backend and apply it to a sliced queryset. The schema no
  longer advertises the parameter. Likely fix: `filter_backends = []` on both views.
* `/api/schema/` and both UIs are open to anonymous users and include the admin endpoints. To
  restrict them, set `SERVE_PERMISSIONS`.
