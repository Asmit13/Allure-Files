# ============================================================
# conftest.py — Shared pytest FIXTURES
# ============================================================
#
# WHAT IS A FIXTURE?
#   A fixture is a function that sets up something a test needs
#   (like a logged-in session or a freshly-created video) and,
#   optionally, tears it down afterward.
#
#   Example:
#       @pytest.fixture
#       def coffee_cup():
#           cup = fill_with_coffee()   # SETUP
#           yield cup                  # hand the cup to the test
#           empty_cup(cup)             # TEARDOWN (always runs, even if test fails)
#
# WHY conftest.py SPECIFICALLY?
#   Pytest automatically reads this file. Any fixture defined here
#   is available to ALL test files in this folder without importing.
#
# SCOPES:
#   scope="session"  → runs ONCE for the entire test session (all files)
#   scope="function" → runs fresh for each individual test (default)
#
# ============================================================

import uuid
import pytest
import requests
from config import BASE_URL, CANDIDATE_ID
from helpers import extract_id, extract_token


# ── 1. BASE HEADERS ──────────────────────────────────────────
# Every request we make must carry the X-Candidate-ID header.
# We also set Content-Type so the server knows we're sending JSON.

@pytest.fixture(scope="session")
def base_headers() -> dict:
    """
    Returns the minimum required headers for any API call.
    scope="session" means this dict is created once and reused.
    """
    return {
        "X-Candidate-ID": CANDIDATE_ID,
        "Content-Type": "application/json",
    }


# ── 2. AUTHENTICATION ─────────────────────────────────────────
# Before testing anything else, we need to log in and get a token.
# Think of the token like a wristband at a concert — you get it at
# the entrance and show it at every door inside.

@pytest.fixture(scope="session")
def auth_token(base_headers) -> str:
    """
    Calls POST /api/auth to obtain a session token.
    Runs once per test session.
    """
    response = requests.post(
        url=f"{BASE_URL}/api/auth",
        headers=base_headers,
        json={},           # We'll start with an empty body; the API may or may not need credentials
    )
    assert response.status_code in (200, 201), (
        f"Authentication failed!\n"
        f"Status: {response.status_code}\n"
        f"Body: {response.text}"
    )
    return extract_token(response.json())


@pytest.fixture(scope="session")
def auth_headers(base_headers, auth_token) -> dict:
    """
    Full headers including the Bearer token.
    This is what most protected endpoints require.

    'Bearer' is a standard prefix for JWT tokens — it literally means
    "whoever bears (carries) this token is allowed in."
    """
    return {
        **base_headers,                              # spread base headers in
        "Authorization": f"Bearer {auth_token}",     # add the auth token
    }


# ── 3. UNIQUE VIDEO PAYLOAD ───────────────────────────────────
# ⚠️  CRITICAL FOR REPEATABILITY — This is one of the TRAPS the
# assignment mentions! If you hardcode a video title like "Test Video",
# the FIRST run creates it fine, but the SECOND run may fail because
# that title already exists in the system.
#
# Solution: Use uuid.uuid4() to generate a random suffix every time.
# uuid4() creates a random 128-bit number like: 3d8f2a1c-...
# hex[:8] gives us the first 8 characters, e.g., "3d8f2a1c"

@pytest.fixture
def unique_video_payload() -> dict:
    """
    Generates a fresh, unique video payload for each test.
    Using UUID prevents name-collision failures on repeated runs.
    """
    uid = uuid.uuid4().hex[:8]
    return {
        "title": f"Test Video {uid}",
        "url": f"https://example.com/videos/{uid}.mp4",
        "description": f"Automated QA test video — run id {uid}",
    }


# ── 4. CREATED VIDEO (with auto-cleanup) ─────────────────────
# This fixture creates a real video via the API, hands it to the test,
# and then DELETES it afterward — even if the test crashes.
#
# The `yield` keyword is the dividing line between setup and teardown.

@pytest.fixture
def created_video(auth_headers, unique_video_payload):
    """
    Creates a video, yields (video_id, full_response_json) to the test,
    then deletes the video for cleanup.
    """
    # ── SETUP ──
    response = requests.post(
        url=f"{BASE_URL}/api/videos",
        headers=auth_headers,
        json=unique_video_payload,
    )
    assert response.status_code in (200, 201), (
        f"Video creation failed!\n"
        f"Status: {response.status_code}\n"
        f"Body: {response.text}"
    )
    data = response.json()
    video_id = extract_id(data)

    # ── HAND TO TEST ──
    yield video_id, data

    # ── TEARDOWN (always runs) ──
    requests.delete(
        url=f"{BASE_URL}/api/videos/{video_id}",
        headers=auth_headers,
    )
    print(f"\n  [cleanup] Deleted video {video_id}")


# ── 5. PROCESSED VIDEO (created + captions triggered) ────────
# Some tests need a video that has already gone through the full
# processing pipeline. This fixture builds on `created_video`.

@pytest.fixture
def processed_video(created_video, auth_headers):
    """
    Takes a freshly created video and triggers caption processing on it.
    Yields (video_id, process_response_json).
    Cleanup is handled by the nested `created_video` fixture.
    """
    video_id, _ = created_video

    response = requests.post(
        url=f"{BASE_URL}/api/videos/{video_id}/process-captions",
        headers=auth_headers,
        json={},
    )
    assert response.status_code in (200, 201, 202), (
        f"Caption processing trigger failed!\n"
        f"Status: {response.status_code}\n"
        f"Body: {response.text}"
    )

    yield video_id, response.json()
    # Cleanup: handled automatically by `created_video` fixture above


