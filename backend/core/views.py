from django.core.cache import cache
from django.http import JsonResponse
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core import schema
from core.health import check_database, run_health_checks


def readiness(request):
    """
    GET /api/health/ready/: can THIS process serve requests (database and Redis)?

    Used by the container healthcheck during rolling deploys. Unlike HealthCheckView it
    does not wait on a Celery task (a stopped worker must not mark every web replica
    unready) and it is a plain Django view, so DRF throttling never rejects a probe.
    """
    ready = check_database()
    try:
        cache.get("readiness")
    except Exception:
        ready = False
    return JsonResponse({"ready": ready}, status=200 if ready else 503)


@schema.health
class HealthCheckView(APIView):
    """
    GET /api/health/ — reports database and Celery pipeline health.

    The Celery check genuinely exercises the pipeline end-to-end
    (queues a task, blocks briefly for a real worker to complete it)
    rather than just confirming the Celery app object is importable —
    see core/health.py for why that distinction matters.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        result = run_health_checks()
        http_status = (
            status.HTTP_200_OK
            if result["status"] == "healthy"
            else status.HTTP_503_SERVICE_UNAVAILABLE
        )
        return Response(result, status=http_status)
