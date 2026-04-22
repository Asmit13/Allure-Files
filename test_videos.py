# ============================================================
# test_videos.py — Tests for video Create, Read, Delete
# ============================================================
#
# CRUD = Create, Read, Update, Delete — the four basic operations
# on any data resource. (This API has no Update, so we test C, R, D.)
#
# ENDPOINTS COVERED:
#   POST   /api/videos          → Create a video
#   GET    /api/videos          → List all videos
#   GET    /api/videos/{id}     → Get one specific video
#   DELETE /api/videos/{id}     → Delete a video
#
# ============================================================

import uuid
import requests
import pytest
from config import BASE_URL
from helpers import extract_id


class TestCreateVideo:
    """Tests for POST /api/videos"""

    def test_create_video_returns_201_or_200(self, auth_headers, unique_video_payload):
        """
        Happy path: creating a video with valid data should succeed.
        201 = "Created" (most correct for a creation endpoint)
        200 = "OK" (also acceptable)
        """
        resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json=unique_video_payload,
        )
        assert resp.status_code in (200, 201), (
            f"Expected 200/201, got {resp.status_code}. Body: {resp.text}"
        )
        # Cleanup
        video_id = extract_id(resp.json())
        requests.delete(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)

    def test_create_video_response_has_id(self, auth_headers, unique_video_payload):
        """
        The response must include an ID so we can reference this video later.
        Without an ID, we can't GET, process, or DELETE it.
        """
        resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json=unique_video_payload,
        )
        assert resp.status_code in (200, 201)
        video_id = extract_id(resp.json())
        assert video_id, "Video ID is empty"
        # Cleanup
        requests.delete(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)

    def test_create_video_response_reflects_title(self, auth_headers, unique_video_payload):
        """
        The API should echo back the data we sent.
        If we send title "X" and get back title "Y", that's a data bug.
        """
        resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json=unique_video_payload,
        )
        assert resp.status_code in (200, 201)
        data = resp.json()
        video_id = extract_id(data)

        returned_title = data.get("title", "")
        assert returned_title == unique_video_payload["title"], (
            f"Title mismatch: sent '{unique_video_payload['title']}', "
            f"got back '{returned_title}'"
        )
        # Cleanup
        requests.delete(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)

    def test_create_video_initial_status_is_pending(self, auth_headers, unique_video_payload):
        """
        A newly created video should NOT be in 'completed' or 'processing' state.
        It hasn't been processed yet! Expected: 'pending' or 'created'.
        """
        resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json=unique_video_payload,
        )
        assert resp.status_code in (200, 201)
        data = resp.json()
        video_id = extract_id(data)

        status = data.get("status", "")
        assert status not in ("completed", "processing", "failed"), (
            f"Suspicious: new video has unexpected status '{status}'. "
            f"Expected 'pending' or 'created'."
        )
        # Cleanup
        requests.delete(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)

    # ── SAD PATH ─────────────────────────────────────────────

    def test_create_video_without_auth_fails(self, base_headers, unique_video_payload):
        """
        BUG HUNT: Without a token, the API should reject the request.
        If it doesn't, any anonymous user can create videos — a security hole.
        """
        resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=base_headers,    # base_headers has no Authorization token
            json=unique_video_payload,
        )
        assert resp.status_code in (401, 403), (
            f"BUG FOUND: Video creation without auth token was accepted "
            f"(status {resp.status_code}). Endpoint must require authentication."
        )

    def test_create_video_with_invalid_token_fails(self, base_headers, unique_video_payload):
        """
        BUG HUNT: A made-up/forged token should be rejected.
        """
        bad_headers = {**base_headers, "Authorization": "Bearer this_is_not_a_real_token_xyz"}
        resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=bad_headers,
            json=unique_video_payload,
        )
        assert resp.status_code in (401, 403), (
            f"BUG FOUND: Forged token was accepted (status {resp.status_code}). "
            f"Server must validate token signatures."
        )

    def test_create_video_without_title_fails(self, auth_headers):
        """
        BUG HUNT: Missing required fields should return 400 (Bad Request),
        not 500 (Internal Server Error — a crash).
        A 500 on bad input is itself a bug — the server shouldn't crash.
        """
        resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json={"url": "https://example.com/video.mp4"},  # no title!
        )
        assert resp.status_code in (400, 422), (
            f"BUG: Missing title returned {resp.status_code} instead of 400/422. "
            f"Body: {resp.text}"
        )

    def test_create_video_with_empty_body_fails(self, auth_headers):
        """
        BUG HUNT: Completely empty request body should be gracefully rejected.
        """
        resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json={},
        )
        assert resp.status_code in (400, 422), (
            f"BUG: Empty body returned {resp.status_code}. Body: {resp.text}"
        )


class TestGetVideo:
    """Tests for GET /api/videos and GET /api/videos/{id}"""

    def test_list_videos_returns_200(self, auth_headers):
        """List endpoint should always return 200 (even if the list is empty)."""
        resp = requests.get(f"{BASE_URL}/api/videos", headers=auth_headers)
        assert resp.status_code == 200, (
            f"Expected 200, got {resp.status_code}. Body: {resp.text}"
        )

    def test_list_videos_returns_array(self, auth_headers):
        """
        The list endpoint should return a JSON array (list).
        If it returns a dict without an array inside, that's an API design issue.
        """
        resp = requests.get(f"{BASE_URL}/api/videos", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        # Handle both: direct array [] OR wrapped {"videos": [...]}
        if isinstance(data, list):
            assert True  # ✅ direct array
        elif isinstance(data, dict):
            # Look for a nested array
            videos = data.get("videos") or data.get("data") or data.get("items")
            assert isinstance(videos, list), (
                f"Expected an array of videos, got: {data}"
            )

    def test_list_videos_limit_parameter(self, auth_headers):
        """
        GET /api/videos?limit=2 should return at most 2 results.
        BUG HUNT: If limit is ignored, the server might return thousands of
        records — a performance/data-leak vulnerability.
        """
        resp = requests.get(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            params={"limit": 2},
        )
        assert resp.status_code == 200
        data = resp.json()
        videos = data if isinstance(data, list) else (data.get("videos") or data.get("data") or [])
        assert len(videos) <= 2, (
            f"BUG FOUND: Requested limit=2 but received {len(videos)} videos. "
            f"The 'limit' parameter is being ignored."
        )

    def test_get_specific_video_returns_correct_id(self, auth_headers, created_video):
        """
        GET /api/videos/{id} should return the video with that exact ID.
        If it returns a DIFFERENT video's data, that's an IDOR bug.
        """
        video_id, _ = created_video
        resp = requests.get(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)
        assert resp.status_code == 200, (
            f"Expected 200 for existing video, got {resp.status_code}. Body: {resp.text}"
        )
        data = resp.json()
        returned_id = extract_id(data)
        assert returned_id == video_id, (
            f"ID mismatch! Requested video '{video_id}' but got back '{returned_id}'"
        )

    def test_get_nonexistent_video_returns_404(self, auth_headers):
        """
        Requesting a video that doesn't exist should return 404 (Not Found),
        NOT 200 with empty data, and NOT 500 (a server crash).
        """
        fake_id = f"nonexistent_{uuid.uuid4().hex}"
        resp = requests.get(f"{BASE_URL}/api/videos/{fake_id}", headers=auth_headers)
        assert resp.status_code == 404, (
            f"BUG: Non-existent video ID returned {resp.status_code} "
            f"instead of 404. Body: {resp.text}"
        )


class TestDeleteVideo:
    """Tests for DELETE /api/videos/{id}"""

    def test_delete_existing_video_succeeds(self, auth_headers, unique_video_payload):
        """
        Creating then immediately deleting a video should work.
        We manage cleanup manually here (no fixture) since delete IS the test.
        """
        # Create
        create_resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json=unique_video_payload,
        )
        assert create_resp.status_code in (200, 201)
        video_id = extract_id(create_resp.json())

        # Delete
        del_resp = requests.delete(
            url=f"{BASE_URL}/api/videos/{video_id}",
            headers=auth_headers,
        )
        assert del_resp.status_code in (200, 204), (
            f"Delete failed with {del_resp.status_code}. Body: {del_resp.text}"
        )

    def test_deleted_video_is_no_longer_accessible(self, auth_headers, unique_video_payload):
        """
        After deletion, GET /api/videos/{id} must return 404.
        If the video is still accessible after DELETE, the delete didn't work.
        """
        # Create
        create_resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json=unique_video_payload,
        )
        assert create_resp.status_code in (200, 201)
        video_id = extract_id(create_resp.json())

        # Delete
        requests.delete(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)

        # Try to get it — should be gone
        get_resp = requests.get(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)
        assert get_resp.status_code == 404, (
            f"BUG FOUND: Deleted video is still accessible! "
            f"GET after DELETE returned {get_resp.status_code}. Body: {get_resp.text}"
        )

    def test_double_delete_returns_404(self, auth_headers, unique_video_payload):
        """
        BUG HUNT: Deleting the same video TWICE should return 404 on the second call.
        If it returns 200 both times, the server has inconsistent state tracking.
        """
        # Create
        create_resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json=unique_video_payload,
        )
        assert create_resp.status_code in (200, 201)
        video_id = extract_id(create_resp.json())

        # First delete
        del1 = requests.delete(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)
        assert del1.status_code in (200, 204), f"First delete failed: {del1.status_code}"

        # Second delete — must be 404
        del2 = requests.delete(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)
        assert del2.status_code == 404, (
            f"BUG FOUND: Second DELETE on an already-deleted video returned "
            f"{del2.status_code} instead of 404. This indicates ghost state."
        )

    def test_delete_without_auth_fails(self, auth_headers, created_video, base_headers):
        """
        BUG HUNT: Unauthenticated DELETE must be rejected.
        Otherwise anyone can delete anyone's videos.
        """
        video_id, _ = created_video
        resp = requests.delete(
            url=f"{BASE_URL}/api/videos/{video_id}",
            headers=base_headers,   # No auth token!
        )
        assert resp.status_code in (401, 403), (
            f"BUG FOUND: Unauthenticated DELETE was accepted "
            f"(status {resp.status_code}). Must require authentication."
        )
