"""Blog tags: model + slugs, ?tags= filter, GET /api/blog/tags/, serializer output."""

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient, APIRequestFactory

from blog.models import Post, Tag
from blog.serializers import PostDetailSerializer, PostListSerializer
from blog.tests.conftest import (
    CategoryFactory,
    DraftPostFactory,
    PostFactory,
    TagFactory,
)


def url_tags():
    return reverse("blog:tag-list")  # /api/blog/tags/


def url_posts():
    return reverse("blog:post-list")


@pytest.fixture
def client():
    return APIClient()


def tagged(*tags, **kwargs):
    post = PostFactory(**kwargs)
    post.tags.set(tags)
    return post


# ═══════════════════════════════════════════════════════════════════════════════
# Tag model
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
class TestTagModel:

    def test_str_is_name(self):
        assert str(Tag.objects.create(name="Skincare")) == "Skincare"

    def test_persian_name_gets_a_correct_non_empty_slug(self):
        # Direct fix verification, same fixtures as test_persian_slugs.py: the
        # old plain slugify() turned this into "".
        tag = Tag.objects.create(name="ضدآفتاب")
        assert tag.slug == "zdaftab"

    def test_mixed_script_name(self):
        assert Tag.objects.create(name="ویتامین C").slug == "vitamin-c"

    def test_two_persian_tags_do_not_collapse_to_empty_slugs(self):
        Tag.objects.create(name="مقالات")
        Tag.objects.create(name="اخبار")  # unique slug clash with "" if broken
        assert Tag.objects.filter(slug="").count() == 0

    def test_names_that_transliterate_alike_get_distinct_slugs(self):
        a = Tag.objects.create(name="Skincare")
        b = Tag.objects.create(name="skincare")  # distinct name, same slug base
        assert (a.slug, b.slug) == ("skincare", "skincare-1")

    def test_fallback_slug_when_nothing_usable(self):
        assert Tag.objects.create(name="!!!").slug == "tag"

    def test_explicit_slug_is_kept(self):
        assert Tag.objects.create(name="Makeup", slug="mine").slug == "mine"

    def test_slug_is_stable_across_resave(self):
        tag = Tag.objects.create(name="Makeup")
        tag.save()
        assert tag.slug == "makeup"

    def test_name_is_unique(self):
        Tag.objects.create(name="Makeup")
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Tag.objects.create(name="Makeup")

    def test_ordering_is_by_name(self):
        for name in ("pear", "apple", "mango"):
            Tag.objects.create(name=name)
        assert [t.name for t in Tag.objects.all()] == ["apple", "mango", "pear"]

    def test_post_can_have_many_tags_and_reverse_relation_works(self):
        a, b = TagFactory(), TagFactory()
        post = tagged(a, b)
        assert set(post.tags.all()) == {a, b}
        assert list(a.posts.all()) == [post]


# ═══════════════════════════════════════════════════════════════════════════════
# ?tags= filter
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
class TestPostTagsFilter:

    @pytest.fixture
    def world(self):
        skincare = Tag.objects.create(name="skincare")
        makeup = Tag.objects.create(name="makeup")
        other = Tag.objects.create(name="other")
        return {
            "skincare": skincare,
            "makeup": makeup,
            "p_skin": tagged(skincare),
            "p_make": tagged(makeup),
            "p_both": tagged(skincare, makeup),  # matches BOTH requested tags
            "p_other": tagged(other),
            "p_none": tagged(),
        }

    def slugs(self, response):
        return [p["slug"] for p in response.data["results"]]

    def test_either_tag_matches_with_no_duplicate_rows(self, client, world):
        response = client.get(url_posts(), {"tags": "skincare,makeup"})
        slugs = self.slugs(response)
        assert sorted(slugs) == sorted(
            [world[k].slug for k in ("p_skin", "p_make", "p_both")]
        )
        # p_both matches two requested tags: it must still appear exactly once,
        # both in the rows and in the paginator's count.
        assert len(slugs) == len(set(slugs)) == 3
        assert response.data["count"] == 3

    def test_single_tag(self, client, world):
        slugs = self.slugs(client.get(url_posts(), {"tags": "skincare"}))
        assert sorted(slugs) == sorted([world["p_skin"].slug, world["p_both"].slug])

    def test_whitespace_around_slugs_is_ignored(self, client, world):
        response = client.get(url_posts(), {"tags": " skincare , makeup "})
        assert response.data["count"] == 3

    def test_unknown_tag_matches_nothing(self, client, world):
        response = client.get(url_posts(), {"tags": "nope"})
        assert response.data["count"] == 0

    def test_known_and_unknown_tag_still_matches_the_known_one(self, client, world):
        response = client.get(url_posts(), {"tags": "nope,makeup"})
        assert response.data["count"] == 2

    def test_blank_value_is_no_filter(self, client, world):
        # Same as ProductFilter: "?tags=" / "?tags=," carries no usable slug.
        assert client.get(url_posts(), {"tags": ","}).data["count"] == 5
        assert client.get(url_posts(), {"tags": ""}).data["count"] == 5

    def test_draft_posts_never_leak_through_the_filter(self, client, world):
        draft = DraftPostFactory()
        draft.tags.set([world["skincare"]])
        response = client.get(url_posts(), {"tags": "skincare"})
        assert draft.slug not in self.slugs(response)

    def test_combines_with_category_filter(self, client, world):
        cat = CategoryFactory()
        Post.objects.filter(pk=world["p_skin"].pk).update(category=cat)
        response = client.get(url_posts(), {"tags": "skincare", "category": cat.slug})
        assert self.slugs(response) == [world["p_skin"].slug]

    def test_works_with_ordering(self, client, world):
        response = client.get(
            url_posts(), {"tags": "skincare,makeup", "ordering": "-views_count"}
        )
        assert response.status_code == 200
        assert response.data["count"] == 3

    def test_persian_tag_slug_can_be_used_to_filter(self, client):
        tag = Tag.objects.create(name="ضدآفتاب")
        post = tagged(tag)
        tagged()  # unrelated post
        response = client.get(url_posts(), {"tags": tag.slug})
        assert self.slugs(response) == [post.slug]


# ═══════════════════════════════════════════════════════════════════════════════
# GET /api/blog/tags/
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
class TestTagListView:

    def test_returns_200_unauthenticated(self, client):
        assert client.get(url_tags()).status_code == 200

    def test_only_tags_with_a_published_post_are_listed(self, client):
        used = TagFactory(name="used")
        TagFactory(name="orphan")  # no posts at all
        draft_only = TagFactory(name="draft-only")
        tagged(used)
        draft = DraftPostFactory()
        draft.tags.set([draft_only])

        names = [t["name"] for t in client.get(url_tags()).data]
        assert names == ["used"]

    def test_post_count_counts_published_posts_only(self, client):
        tag = TagFactory(name="skincare")
        tagged(tag)
        tagged(tag)
        draft = DraftPostFactory()
        draft.tags.set([tag])

        (row,) = client.get(url_tags()).data
        assert row["post_count"] == 2

    def test_post_with_several_tags_counts_once_per_tag(self, client):
        a, b = TagFactory(name="a"), TagFactory(name="b")
        tagged(a, b)
        counts = {t["name"]: t["post_count"] for t in client.get(url_tags()).data}
        assert counts == {"a": 1, "b": 1}

    def test_ordered_by_name_and_not_paginated(self, client):
        for name in ("pear", "apple", "mango"):
            tagged(TagFactory(name=name))
        data = client.get(url_tags()).data
        assert isinstance(data, list)  # plain list, no pagination envelope
        assert [t["name"] for t in data] == ["apple", "mango", "pear"]

    def test_exposes_expected_fields(self, client):
        tagged(TagFactory(name="skincare"))
        (row,) = client.get(url_tags()).data
        assert set(row) == {"id", "name", "slug", "post_count"}
        assert row["slug"] == "skincare"

    def test_empty_when_nothing_is_tagged(self, client):
        assert client.get(url_tags()).data == []


# ═══════════════════════════════════════════════════════════════════════════════
# Serializer / endpoint output
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.django_db
class TestPostTagsOutput:

    def test_list_serializer_includes_tags(self):
        b, a = TagFactory(name="b-tag"), TagFactory(name="a-tag")
        post = tagged(b, a)
        data = PostListSerializer(post).data
        # Exactly {id, name, slug}, ordered by name (Tag.Meta.ordering).
        assert data["tags"] == [
            {"id": a.pk, "name": "a-tag", "slug": "a-tag"},
            {"id": b.pk, "name": "b-tag", "slug": "b-tag"},
        ]

    def test_detail_serializer_includes_tags(self):
        tag = TagFactory(name="skincare")
        post = tagged(tag)
        data = PostDetailSerializer(post).data
        assert data["tags"] == [{"id": tag.pk, "name": "skincare", "slug": "skincare"}]

    def test_untagged_post_has_empty_list(self):
        post = tagged()
        assert PostListSerializer(post).data["tags"] == []
        assert PostDetailSerializer(post).data["tags"] == []

    def test_tags_appear_in_list_and_detail_endpoints(self, client):
        tag = TagFactory(name="skincare")
        post = tagged(tag)
        listed = client.get(url_posts()).data["results"][0]
        detail = client.get(reverse("blog:post-detail", kwargs={"slug": post.slug}))
        expected = [{"id": tag.pk, "name": "skincare", "slug": "skincare"}]
        assert listed["tags"] == expected
        assert detail.data["tags"] == expected

    def test_related_posts_include_tags(self, client):
        cat = CategoryFactory()
        main = PostFactory(category=cat)
        other = PostFactory(category=cat)
        other.tags.set([TagFactory(name="skincare")])
        response = client.get(reverse("blog:post-related", kwargs={"slug": main.slug}))
        assert [t["name"] for t in response.data[0]["tags"]] == ["skincare"]
        assert response.data[0]["slug"] == other.slug

    def test_list_query_count_does_not_grow_with_number_of_posts(self, client):
        def make(n):
            for _ in range(n):
                tagged(TagFactory(), TagFactory())

        make(2)
        with CaptureQueriesContext(connection) as small:
            assert len(client.get(url_posts()).data["results"]) == 2
        make(3)  # 5 posts now (page size is 6)
        with CaptureQueriesContext(connection) as large:
            assert len(client.get(url_posts()).data["results"]) == 5
        # Tags are prefetched: no per-post tag query.
        assert len(large) == len(small)
