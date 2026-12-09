"""
core/tests/test_csp.py
──────────────────────
Content-Security-Policy via django-csp 4.x (see the CONTENT_SECURITY_POLICY block in
core/settings/base.py and backend/docs/adr/0005-content-security-policy.md).

What this does and does not prove: it proves the header Django sends on Django-produced responses
(admin, JSON API) and that production's report-only switch behaves. It cannot prove the React
storefront works under a CSP — that document is served by nginx, and the manual browser pass
described in the ADR is the only real check for it.

Directive order in the header is NOT stable (django-csp builds it from a set), so every assertion
parses the header into {directive: sorted sources} rather than comparing strings.
"""

import copy
import importlib
import os
import sys
from unittest import mock

from django.conf import settings
from django.core import checks
from django.test import TestCase, override_settings
from django.urls import reverse

ENFORCING = "Content-Security-Policy"
REPORT_ONLY = "Content-Security-Policy-Report-Only"

# Pinned on purpose: widening the policy should show up as a diff in THIS file during review.
EXPECTED_DIRECTIVES = {
    "default-src": ["'self'"],
    "script-src": ["'self'"],
    "style-src": ["'self'"],
    "img-src": ["'self'", "data:"],
    "font-src": ["'self'"],
    "connect-src": ["'self'"],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    "form-action": ["'self'"],
    "frame-ancestors": ["'none'"],
}

PRODUCTION_ENV = {
    "ALLOWED_HOSTS": "shop.example.test",
    "EMAIL_HOST_USER": "mailer",
    "EMAIL_HOST_PASSWORD": "secret",
    "FRONTEND_URL": "https://shop.example.test",
}


def parse_csp(header_value):
    parsed = {}
    for part in header_value.split(";"):
        part = part.strip()
        if part:
            name, *sources = part.split()
            parsed[name] = sorted(sources)
    return parsed


def load_production_settings(**extra_env):
    """Import core.settings.production fresh under a controlled environment; return its namespace."""
    env = {**PRODUCTION_ENV, **extra_env}
    for key in ("CSP_REPORT_ONLY", "CSP_REPORT_URI"):
        if key not in env:
            os.environ.pop(key, None)  # restored by patch.dict below
    sys.modules.pop("core.settings.production", None)
    try:
        with mock.patch.dict(os.environ, env):
            module = importlib.import_module("core.settings.production")
        return {k: getattr(module, k) for k in dir(module) if k.isupper()}
    finally:
        sys.modules.pop("core.settings.production", None)


class CSPHeaderOnDjangoResponsesTests(TestCase):
    """Default test settings (development.py): the policy is ENFORCED."""

    def test_admin_login_page_carries_the_expected_policy(self):
        response = self.client.get(reverse("admin:login"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(ENFORCING, response)
        self.assertEqual(parse_csp(response[ENFORCING]), EXPECTED_DIRECTIVES)

    def test_json_api_response_carries_the_header_too(self):
        response = self.client.get("/api/blog/tags/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(parse_csp(response[ENFORCING]), EXPECTED_DIRECTIVES)

    def test_nothing_is_enforced_in_report_only_form_by_default(self):
        response = self.client.get(reverse("admin:login"))
        self.assertNotIn(REPORT_ONLY, response)

    def test_policy_never_allows_inline_eval_or_wildcards(self):
        policy = parse_csp(self.client.get(reverse("admin:login"))[ENFORCING])
        for directive, sources in policy.items():
            for forbidden in (
                "'unsafe-inline'",
                "'unsafe-eval'",
                "*",
                "http:",
                "https:",
            ):
                self.assertNotIn(
                    forbidden, sources, f"{forbidden} found in {directive}"
                )

    def test_frame_ancestors_and_x_frame_options_agree(self):
        # Two headers stating the same rule (frame-ancestors for modern browsers, X-Frame-Options
        # for old ones) must not drift apart.
        response = self.client.get(reverse("admin:login"))
        self.assertEqual(parse_csp(response[ENFORCING])["frame-ancestors"], ["'none'"])
        self.assertEqual(response["X-Frame-Options"], "DENY")

    def test_api_docs_are_excluded_and_still_render(self):
        # drf-spectacular's Swagger UI / ReDoc use inline scripts+styles and CDN bundles: a
        # self-only policy would blank them. The exclusion is deliberate (see base.py).
        for name in ("swagger-ui", "redoc"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(ENFORCING, response)
                self.assertNotIn(REPORT_ONLY, response)

    def test_admin_is_not_swept_up_by_the_exclusion(self):
        prefixes = settings.CONTENT_SECURITY_POLICY["EXCLUDE_URL_PREFIXES"]
        self.assertIsInstance(
            prefixes, list
        )  # a bare string would exclude everything (csp.E002)
        self.assertEqual(prefixes, ["/api/schema/"])
        self.assertFalse(reverse("admin:login").startswith(tuple(prefixes)))


class ReportOnlyModeTests(TestCase):
    """django-csp 4.x report-only = a separate setting, not the legacy CSP_REPORT_ONLY flag."""

    def test_report_only_policy_sends_only_the_report_only_header(self):
        policy = copy.deepcopy(settings.CONTENT_SECURITY_POLICY)
        with override_settings(
            CONTENT_SECURITY_POLICY=None, CONTENT_SECURITY_POLICY_REPORT_ONLY=policy
        ):
            response = self.client.get(reverse("admin:login"))
        self.assertIn(REPORT_ONLY, response)
        self.assertNotIn(ENFORCING, response)
        self.assertEqual(parse_csp(response[REPORT_ONLY]), EXPECTED_DIRECTIVES)


class ProductionPolicyRolloutTests(TestCase):
    """production.py: report-only by default, one env flag to enforce, optional report endpoint."""

    def test_defaults_to_report_only_and_enforces_nothing(self):
        prod = load_production_settings()
        self.assertIsNone(prod["CONTENT_SECURITY_POLICY"])
        self.assertEqual(
            parse_csp_directives(prod["CONTENT_SECURITY_POLICY_REPORT_ONLY"]),
            EXPECTED_DIRECTIVES,
        )

    def test_env_flag_false_switches_to_enforcing(self):
        prod = load_production_settings(CSP_REPORT_ONLY="False")
        self.assertNotIn("CONTENT_SECURITY_POLICY_REPORT_ONLY", prod)
        self.assertEqual(
            parse_csp_directives(prod["CONTENT_SECURITY_POLICY"]), EXPECTED_DIRECTIVES
        )

    def test_report_uri_is_optional_and_applies_to_whichever_mode_is_active(self):
        uri = "https://csp.example.test/collect"
        report_only = load_production_settings(CSP_REPORT_URI=uri)
        self.assertEqual(
            report_only["CONTENT_SECURITY_POLICY_REPORT_ONLY"]["DIRECTIVES"][
                "report-uri"
            ],
            [uri],
        )
        enforcing = load_production_settings(
            CSP_REPORT_URI=uri, CSP_REPORT_ONLY="False"
        )
        self.assertEqual(
            enforcing["CONTENT_SECURITY_POLICY"]["DIRECTIVES"]["report-uri"], [uri]
        )
        # ...and it never leaks into the shared base policy.
        self.assertNotIn("report-uri", settings.CONTENT_SECURITY_POLICY["DIRECTIVES"])

    def test_no_legacy_csp_settings_exist(self):
        # django-csp 4.x raises the Error-level check csp.E001 (blocking migrate/runserver) on
        # ANY pre-4.0 CSP_* setting — CSP_REPORT_ONLY included.
        prod = load_production_settings()
        legacy = [k for k in prod if k.startswith("CSP_")]
        self.assertEqual(legacy, [])

    def test_production_values_pass_the_security_system_checks(self):
        prod = load_production_settings()
        with override_settings(
            CONTENT_SECURITY_POLICY=prod["CONTENT_SECURITY_POLICY"],
            CONTENT_SECURITY_POLICY_REPORT_ONLY=prod[
                "CONTENT_SECURITY_POLICY_REPORT_ONLY"
            ],
        ):
            csp_problems = [
                e
                for e in checks.run_checks(tags=["security"])
                if e.id.startswith("csp.")
            ]
        self.assertEqual(csp_problems, [])

    def test_real_response_under_production_values_is_report_only(self):
        prod = load_production_settings()
        with override_settings(
            CONTENT_SECURITY_POLICY=prod["CONTENT_SECURITY_POLICY"],
            CONTENT_SECURITY_POLICY_REPORT_ONLY=prod[
                "CONTENT_SECURITY_POLICY_REPORT_ONLY"
            ],
        ):
            response = self.client.get(reverse("admin:login"))
        self.assertIn(REPORT_ONLY, response)
        self.assertNotIn(ENFORCING, response)

    def test_https_and_hsts_settings_are_untouched_and_do_not_overlap_with_csp(self):
        prod = load_production_settings()
        self.assertTrue(prod["SECURE_SSL_REDIRECT"])
        self.assertEqual(prod["SECURE_HSTS_SECONDS"], 31536000)
        self.assertTrue(prod["SECURE_HSTS_INCLUDE_SUBDOMAINS"])
        self.assertTrue(prod["SECURE_HSTS_PRELOAD"])
        self.assertEqual(prod["X_FRAME_OPTIONS"], "DENY")
        # `upgrade-insecure-requests` is the one CSP directive that could duplicate the HTTPS
        # redirect; it must stay off.
        directives = prod["CONTENT_SECURITY_POLICY_REPORT_ONLY"]["DIRECTIVES"]
        self.assertNotIn("upgrade-insecure-requests", directives)


def parse_csp_directives(config):
    """{directive: sorted sources} from a django-csp 4.x settings dict."""
    return {k: sorted(v) for k, v in config["DIRECTIVES"].items()}
