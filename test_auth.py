# ============================================================
# test_auth.py — Tests for POST /api/auth
# ============================================================
#
# WHAT WE'RE TESTING:
#   The authentication endpoint is the front door of the API.
#   If auth is broken or bypassable, everything else is compromised.
#
# TESTING PHILOSOPHY — Happy Path vs. Sad Path:
#   ✅ Happy path = valid inputs that SHOULD work
#   ❌ Sad path  = invalid/missing inputs that SHOULD be rejected
#   A good QA suite tests BOTH.
#
# ============================================================

import requests
import pytest
from config import BASE_URL, CANDIDATE_ID
from helpers import extract_token


class TestAuthentication:
    """Group all auth-related tests under one class for organization."""

    # ── HAPPY PATH ────────────────────────────────────────────

    def test_auth_returns_200(self, base_headers):
        """
        Basic smoke test: can we authenticate at all?
        A smoke test is the simplest possible check — if this fails,
        nothing else will work.
        """
        resp = requests.post(f"{BASE_URL}/api/auth", headers=base_headers, json={})
        assert resp.status_code in (200, 201), (
            f"Expected 200/201, got {resp.status_code}. Body: {resp.text}"
        )

    def test_auth_response_contains_token(self, base_headers):
        """
        The response must contain a token field.
        Without it, we can't authenticate future requests.
        """
        resp = requests.post(f"{BASE_URL}/api/auth", headers=base_headers, json={})
        assert resp.status_code in (200, 201)
        data = resp.json()
        token = extract_token(data)  # Will raise if no token found
        assert token, "Token field exists but is empty/None"
        assert len(token) > 10, f"Token suspiciously short: '{token}'"

    def test_auth_response_is_valid_json(self, base_headers):
        """
        The Content-Type header should declare JSON, and the body
        should be parseable as JSON.
        """
        resp = requests.post(f"{BASE_URL}/api/auth", headers=base_headers, json={})
        # This will throw requests.exceptions.JSONDecodeError if body isn't JSON
        data = resp.json()
        assert isinstance(data, dict), f"Expected a JSON object, got: {type(data)}"

    def test_consecutive_auth_tokens_are_different(self, base_headers):
        """
        BUG HUNT: If the server returns the SAME token every time,
        that's a security vulnerability — anyone who intercepts one
        token can reuse it forever.
        Each auth call should produce a fresh, unique token.
        """
        resp1 = requests.post(f"{BASE_URL}/api/auth", headers=base_headers, json={})
        resp2 = requests.post(f"{BASE_URL}/api/auth", headers=base_headers, json={})

        assert resp1.status_code in (200, 201)
        assert resp2.status_code in (200, 201)

        token1 = extract_token(resp1.json())
        token2 = extract_token(resp2.json())

        assert token1 != token2, (
            "BUG FOUND: Server returned identical tokens on consecutive "
            "auth calls. Tokens must be unique per session."
        )

    # ── SAD PATH (Security Tests) ─────────────────────────────

    def test_auth_without_candidate_id_header_fails(self):
        """
        BUG HUNT: The assignment says X-Candidate-ID is MANDATORY.
        A request without it should be rejected (4xx error).
        If the server accepts it anyway, that's a missing validation bug.
        """
        resp = requests.post(
            url=f"{BASE_URL}/api/auth",
            headers={"Content-Type": "application/json"},  # No X-Candidate-ID!
            json={},
        )
        assert resp.status_code in (400, 401, 403, 422), (
            f"BUG FOUND: Request without X-Candidate-ID was accepted "
            f"with status {resp.status_code}. Should be rejected (4xx)."
        )

    def test_auth_with_empty_candidate_id_fails(self):
        """
        BUG HUNT: An empty string as the candidate ID should not be valid.
        """
        resp = requests.post(
            url=f"{BASE_URL}/api/auth",
            headers={"X-Candidate-ID": "", "Content-Type": "application/json"},
            json={},
        )
        assert resp.status_code in (400, 401, 403, 422), (
            f"BUG FOUND: Empty X-Candidate-ID was accepted "
            f"with status {resp.status_code}. Should be rejected."
        )
