# ============================================================
# test_captions.py — Tests for caption processing + async polling
# ============================================================
#
# ENDPOINTS COVERED:
#   POST /api/videos/{id}/process-captions  → Start a caption job
#   GET  /api/captions?videoId={id}         → Fetch completed captions
#
# ============================================================

import time
import requests
import pytest
from config import BASE_URL
from helpers import extract_id, poll_for_status


class TestCaptionProcessing:
    """Tests for POST /api/videos/{id}/process-captions"""

    def test_trigger_processing_returns_accepted(self, auth_headers, created_video):
        """
        Starting a caption job should return 200, 201, or 202.
        202 = "Accepted" — the standard HTTP code for "I received your
        request and queued it, but it's not done yet."
        """
        video_id, _ = created_video
        resp = requests.post(
            url=f"{BASE_URL}/api/videos/{video_id}/process-captions",
            headers=auth_headers,
            json={},
        )
        assert resp.status_code in (200, 201, 202), (
            f"Expected 200/201/202 for trigger, got {resp.status_code}. "
            f"Body: {resp.text}"
        )

    def test_video_status_changes_to_processing_or_completed(self, auth_headers, created_video):
        """
        Immediately after triggering, the video status should change
        from 'pending' to 'processing' or 'completed' (if very fast).
        If it stays 'pending', the job was never started.
        """
        video_id, _ = created_video

        # Trigger processing
        requests.post(
            url=f"{BASE_URL}/api/videos/{video_id}/process-captions",
            headers=auth_headers,
            json={},
        )

        # Give the server a moment to update the status
        time.sleep(1)

        # Check the status
        resp = requests.get(f"{BASE_URL}/api/videos/{video_id}", headers=auth_headers)
        assert resp.status_code == 200
        status = resp.json().get("status", "")

        assert status != "pending", (
            f"After triggering processing, status is still 'pending'. "
            f"The job may not have started."
        )

    def test_caption_job_completes_successfully(self, auth_headers, created_video):
        """
        The full async lifecycle test:
        1. Trigger caption processing
        2. Poll until completed or failed
        3. Assert it completed (not failed)

        This is the most important end-to-end test.
        """
        video_id, _ = created_video

        # Step 1: Trigger
        trigger_resp = requests.post(
            url=f"{BASE_URL}/api/videos/{video_id}/process-captions",
            headers=auth_headers,
            json={},
        )
        assert trigger_resp.status_code in (200, 201, 202)

        # Step 2: Poll until done
        final_state = poll_for_status(
            video_id=video_id,
            headers=auth_headers,
            base_url=BASE_URL,
            target_statuses=["completed", "failed", "error"],
        )

        # Step 3: Assert
        assert final_state.get("status") == "completed", (
            f"Caption processing did not complete successfully. "
            f"Final state: {final_state}"
        )

    def test_process_nonexistent_video_returns_404(self, auth_headers):
        """
        Triggering processing on a video that doesn't exist should return 404.
        NOT 500 (which would be a server crash on invalid input).
        """
        import uuid
        fake_id = f"ghost_{uuid.uuid4().hex}"
        resp = requests.post(
            url=f"{BASE_URL}/api/videos/{fake_id}/process-captions",
            headers=auth_headers,
            json={},
        )
        assert resp.status_code == 404, (
            f"BUG: Processing non-existent video returned {resp.status_code} "
            f"instead of 404. Body: {resp.text}"
        )

    def test_process_without_auth_fails(self, base_headers, created_video):
        """
        BUG HUNT: Unauthenticated access to process-captions must be rejected.
        """
        video_id, _ = created_video
        resp = requests.post(
            url=f"{BASE_URL}/api/videos/{video_id}/process-captions",
            headers=base_headers,   # No auth token
            json={},
        )
        assert resp.status_code in (401, 403), (
            f"BUG FOUND: Unauthenticated processing request accepted "
            f"(status {resp.status_code})."
        )


class TestCaptionFetching:
    """Tests for GET /api/captions?videoId={id}"""

    def test_fetch_captions_for_completed_video(self, auth_headers, processed_video):
        """
        After processing is triggered, poll for completion, then fetch captions.
        This verifies the full pipeline works end-to-end.
        """
        video_id, _ = processed_video

        # Wait for the job to finish
        final_state = poll_for_status(
            video_id=video_id,
            headers=auth_headers,
            base_url=BASE_URL,
            target_statuses=["completed", "failed"],
        )

        if final_state.get("status") != "completed":
            pytest.skip("Processing did not complete; skipping caption fetch test.")

        # Fetch captions
        resp = requests.get(
            url=f"{BASE_URL}/api/captions",
            headers=auth_headers,
            params={"videoId": video_id},
        )
        assert resp.status_code == 200, (
            f"Expected 200 for completed video captions, "
            f"got {resp.status_code}. Body: {resp.text}"
        )

    def test_captions_response_contains_text(self, auth_headers, processed_video):
        """
        The captions response should contain actual text content,
        not just an empty object or null.
        """
        video_id, _ = processed_video

        final_state = poll_for_status(
            video_id=video_id,
            headers=auth_headers,
            base_url=BASE_URL,
            target_statuses=["completed", "failed"],
        )
        if final_state.get("status") != "completed":
            pytest.skip("Processing failed; cannot verify caption text.")

        resp = requests.get(
            url=f"{BASE_URL}/api/captions",
            headers=auth_headers,
            params={"videoId": video_id},
        )
        assert resp.status_code == 200
        data = resp.json()

        # The captions should have some text content
        caption_text = (
            data.get("captions") or
            data.get("text") or
            data.get("content") or
            data.get("transcript") or
            ""
        )
        assert caption_text, (
            f"Captions endpoint returned an empty/missing text field. "
            f"Full response: {data}"
        )

    def test_fetch_captions_before_processing_returns_appropriate_status(
        self, auth_headers, created_video
    ):
        """
        BUG HUNT: What happens if you ask for captions BEFORE processing?
        Expected: 404 (no captions yet) or 400 (bad request).
        Bug: 200 with empty/null content, or 500 (crash).
        """
        video_id, _ = created_video  # Not processed yet

        resp = requests.get(
            url=f"{BASE_URL}/api/captions",
            headers=auth_headers,
            params={"videoId": video_id},
        )
        assert resp.status_code in (400, 404, 409), (
            f"BUG FOUND: Fetching captions for an unprocessed video "
            f"returned {resp.status_code}. Expected 400/404/409. "
            f"Body: {resp.text}"
        )

    def test_fetch_captions_without_video_id_fails(self, auth_headers):
        """
        BUG HUNT: GET /api/captions without a videoId query param should
        return 400, not 200 or 500.
        """
        resp = requests.get(
            url=f"{BASE_URL}/api/captions",
            headers=auth_headers,
            # No params at all
        )
        assert resp.status_code in (400, 422), (
            f"BUG: Missing videoId param returned {resp.status_code}. "
            f"Expected 400/422. Body: {resp.text}"
        )

    def test_fetch_captions_for_nonexistent_video_returns_404(self, auth_headers):
        """Requesting captions for a video that doesn't exist → 404."""
        import uuid
        resp = requests.get(
            url=f"{BASE_URL}/api/captions",
            headers=auth_headers,
            params={"videoId": f"ghost_{uuid.uuid4().hex}"},
        )
        assert resp.status_code == 404, (
            f"Expected 404 for non-existent video captions, "
            f"got {resp.status_code}. Body: {resp.text}"
        )
