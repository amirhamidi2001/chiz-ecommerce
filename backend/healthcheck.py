"""Container healthcheck for a backend replica (python:slim has no curl)."""

import os
import urllib.request

# Django rejects a Host that is not in ALLOWED_HOSTS, so send the first allowed one.
host = os.environ.get("ALLOWED_HOSTS", "").split(",")[0].strip().lstrip(".")
if host in ("", "*"):
    host = "localhost"

request = urllib.request.Request(
    "http://127.0.0.1:8000/api/health/ready/", headers={"Host": host}
)
urllib.request.urlopen(request, timeout=4)  # raises (exit code 1) unless it gets a 2xx
