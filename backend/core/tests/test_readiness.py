"""GET /api/health/ready/, the probe rolling deploys rely on (docs/deployment.md)."""

from unittest import mock

import pytest
from django.test import override_settings

URL = "/api/health/ready/"


@pytest.mark.django_db
def test_ready_without_a_celery_worker(client):
    with mock.patch("core.health.celery_health_check.apply_async", side_effect=OSError):
        response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == {"ready": True}


@pytest.mark.django_db
def test_not_ready_without_the_database(client):
    with mock.patch("core.views.check_database", return_value=False):
        assert client.get(URL).status_code == 503


@pytest.mark.django_db
def test_not_ready_without_redis(client):
    with mock.patch("core.views.cache.get", side_effect=ConnectionError):
        assert client.get(URL).status_code == 503


@pytest.mark.django_db
@override_settings(
    SECURE_SSL_REDIRECT=True, SECURE_REDIRECT_EXEMPT=[r"^api/health/ready/$"]
)
def test_probe_is_not_redirected_to_https(client):
    assert client.get(URL).status_code == 200
