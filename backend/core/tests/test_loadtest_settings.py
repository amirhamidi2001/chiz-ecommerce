"""
core.settings.loadtest lifts throttles and stubs payments, so its safety guards are the
point: it must be impossible to select by accident, and it must change exactly what its
docstring says (and nothing else). Settings modules are import-time code, so each case runs
in a fresh interpreter.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2]

BASE_ENV = {
    "SECRET_KEY": "test-secret-key-for-the-loadtest-settings-tests-0123456789",
    "DATABASE_NAME": "chiz_load",
    "DATABASE_USER": "chiz",
    "DATABASE_PASSWORD": "chiz",
    "DATABASE_HOST": "127.0.0.1",
}

PROBE = """
import json
from core.settings import loadtest as s
print(json.dumps({
    "debug": s.DEBUG,
    "rates": s.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
    "gateways": s.PAYMENT_GATEWAY_CLASSES,
    "frontend_url": s.FRONTEND_URL,
    "conn_max_age": s.DATABASES["default"]["CONN_MAX_AGE"],
    "mode": s.LOADTEST_MODE,
    "email": s.EMAIL_BACKEND,
}))
"""


def load_settings(**env):
    """Import core.settings.loadtest in a clean interpreter -> (returncode, stdout, stderr)."""
    clean = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("LOADTEST_", "DB_CONN"))
    }
    clean.pop("DJANGO_SETTINGS_MODULE", None)
    # python-decouple falls back to backend/.env when a variable is absent, and a developer's
    # .env may well contain LOADTEST_ALLOW=true. Pin every switch explicitly (real environment
    # variables win over .env) so these tests mean the same thing on every machine.
    clean.update(
        LOADTEST_ALLOW="false", LOADTEST_KEEP_THROTTLES="false", DB_CONN_MAX_AGE="0"
    )
    proc = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=BACKEND_DIR,
        env={**clean, **BASE_ENV, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )
    return proc.returncode, proc.stdout, proc.stderr


class TestLoadtestSettingsGuards:
    def test_refuses_to_load_without_explicit_opt_in(self):
        code, _, err = load_settings()
        assert code != 0
        assert "LOADTEST_ALLOW=true" in err

    @pytest.mark.parametrize("name", ["chiz_prod", "production_db", "LIVE_shop"])
    def test_refuses_a_database_that_looks_like_production(self, name):
        code, _, err = load_settings(LOADTEST_ALLOW="true", DATABASE_NAME=name)
        assert code != 0
        assert "looks like a production database" in err


class TestLoadtestSettingsContent:
    def settings(self, **env):
        code, out, err = load_settings(LOADTEST_ALLOW="true", **env)
        assert code == 0, err
        return json.loads(out)

    def test_is_production_shaped_with_the_documented_differences(self):
        s = self.settings()
        assert s["debug"] is False  # DEBUG=True would distort every measurement
        assert s["mode"] is True  # what seed_loadtest checks
        assert s["email"].endswith("dummy.EmailBackend")
        assert s[
            "frontend_url"
        ]  # the register view 500s without it (not defined in base.py)
        assert (
            s["conn_max_age"] == 0
        )  # same as production unless an experiment overrides it

    def test_throttle_ceilings_are_lifted_but_every_scope_is_kept(self):
        rates = self.settings()["rates"]
        assert {"anon", "user", "auth_sensitive", "otp_request"} <= set(rates)
        assert all(r == "1000000/min" for r in rates.values())

    def test_all_gateways_point_at_the_stub(self):
        gateways = self.settings()["gateways"]
        assert set(gateways) == {"zarinpal", "zibal", "idpay"}
        assert set(gateways.values()) == {"loadtests.stub_gateway.InstantStubGateway"}

    def test_the_real_throttles_can_be_kept_for_observing_the_limiter(self):
        rates = self.settings(LOADTEST_KEEP_THROTTLES="true")["rates"]
        assert rates["anon"] == "100/min" and rates["auth_sensitive"] == "10/min"

    def test_connection_reuse_is_an_explicit_experiment_knob(self):
        assert self.settings(DB_CONN_MAX_AGE="60")["conn_max_age"] == 60
