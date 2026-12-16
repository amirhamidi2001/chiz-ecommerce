"""
What the EXTERNAL uptime monitor depends on (docs/runbooks/uptime-monitoring.md).

The monitor probes /api/health/ready/ every few minutes and /api/health/ less often, matching
a keyword in the body. A change to any of these would break alerting silently (a monitor that
never matches pages someone on every check, or worse is paused and ignored), so they are pinned
here rather than left as an unwritten assumption.
"""

from unittest import mock

import pytest
from django.urls import resolve

from core.views import readiness

READY = "/api/health/ready/"
PIPELINE = "/api/health/"


@pytest.mark.django_db
def test_ready_body_contains_the_keyword_the_monitor_matches(client):
    response = client.get(READY)
    assert response.status_code == 200
    assert b'"ready": true' in response.content


@pytest.mark.django_db
def test_pipeline_body_contains_the_keyword_the_monitor_matches(client):
    with mock.patch("core.health.check_celery", return_value=True):
        response = client.get(PIPELINE)
    assert response.status_code == 200
    assert b'"status":"healthy"' in response.content


def test_ready_is_a_plain_view_so_drf_throttling_cannot_reach_it():
    """
    Why the monitor does not get a DRF "liveness" APIView: DEFAULT_THROTTLE_CLASSES applies
    anon 100/min per client address to every APIView, and a monitor that gets a 429 during a
    traffic spike or abuse would report an outage that is not one.
    """
    assert resolve(READY).func is readiness
    assert not hasattr(
        readiness, "cls"
    )  # DRF's as_view() sets .cls; a plain function has none


@pytest.mark.django_db
def test_ready_answers_far_more_often_than_the_anon_throttle_rate(client):
    assert {client.get(READY).status_code for _ in range(130)} == {200}
