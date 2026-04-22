"""
test_existing_captions.py

Tests caption-related functionality using already existing videos.

This suite:
1. Fetches all videos from /api/videos
2. Iterates through them
3. Applies validation logic based on each video's status

It does NOT create new videos or trigger processing unless explicitly required.
"""

import time
import logging
import requests
import pytest
from config import BASE_URL

# ------------------------------------------------------------
# Logging configuration
# ------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

logger = logging.getLogger(__name__)


# Static headers (non-fixture usage as requested)
base_headers = {
    "x-candidate-id": "1",
    "Content-Type": "application/json",
}


class TestExistingVideoCaptions:
    """Tests caption behavior against existing videos in the system."""

    def fetch_all_videos(self, headers):
        """
        Fetch all videos from the API.
        """
        logger.info("Fetching all videos from /api/videos")

        resp = requests.get(f"{BASE_URL}/api/videos", headers=headers)

        logger.info(
            "GET /api/videos responded with status=%s body_length=%s",
            resp.status_code,
            len(resp.text),
        )

        assert resp.status_code == 200, (
            f"Failed to fetch videos. Status: {resp.status_code}, Body: {resp.text}"
        )

        videos = resp.json()
        logger.info("Fetched %d videos", len(videos))

        return videos

    def test_captions_based_on_video_status(self, base_headers):
        """
        Validate caption behavior across all existing videos.
        """
        logger.info("Starting caption validation across all videos")

        videos = self.fetch_all_videos(base_headers)

        assert isinstance(videos, list), "Expected list of videos."

        for video in videos:
            video_id = video.get("id")
            status = video.get("status")

            logger.info(
                "Processing video_id=%s status=%s",
                video_id,
                status,
            )

            assert video_id, f"Video missing ID: {video}"

            resp = requests.get(
                f"{BASE_URL}/api/captions",
                headers=base_headers,
                params={"videoId": video_id},
            )

            logger.info(
                "GET /api/captions video_id=%s status=%s",
                video_id,
                resp.status_code,
            )

            if status == "completed":
                assert resp.status_code == 200, (
                    f"Expected 200 for completed video {video_id}, "
                    f"got {resp.status_code}. Body: {resp.text}"
                )

                data = resp.json()

                caption_text = (
                    data.get("captions")
                    or data.get("text")
                    or data.get("content")
                    or data.get("transcript")
                    or ""
                )

                logger.info(
                    "Caption validation for completed video_id=%s text_present=%s",
                    video_id,
                    bool(caption_text),
                )

                assert caption_text, (
                    f"Completed video {video_id} returned empty captions. "
                    f"Response: {data}"
                )

            elif status in ("processing", "pending"):
                assert resp.status_code in (400, 404, 409), (
                    f"Video {video_id} with status '{status}' returned "
                    f"{resp.status_code}. Expected 400/404/409. "
                    f"Body: {resp.text}"
                )

                logger.info(
                    "Correct rejection for video_id=%s status=%s response_code=%s",
                    video_id,
                    status,
                    resp.status_code,
                )

            else:
                logger.warning(
                    "Skipping unknown status video_id=%s status=%s",
                    video_id,
                    status,
                )
                pytest.skip(f"Unknown status '{status}' for video {video_id}")

    def test_processing_videos_eventually_complete(self, base_headers):
        """
        Poll processing videos until terminal state.
        """
        logger.info("Checking processing videos for completion")

        videos = self.fetch_all_videos(base_headers)

        processing_videos = [
            v for v in videos if v.get("status") == "processing"
        ]

        logger.info("Found %d processing videos", len(processing_videos))

        if not processing_videos:
            pytest.skip("No videos in 'processing' state found.")

        for video in processing_videos:
            video_id = video["id"]

            logger.info("Polling video_id=%s until completion", video_id)

            timeout = 60
            interval = 2
            elapsed = 0

            final_status = None

            while elapsed < timeout:
                resp = requests.get(
                    f"{BASE_URL}/api/videos/{video_id}",
                    headers=base_headers,
                )

                assert resp.status_code == 200

                data = resp.json()
                final_status = data.get("status")

                logger.info(
                    "Polling video_id=%s status=%s elapsed=%ss",
                    video_id,
                    final_status,
                    elapsed,
                )

                if final_status in ("completed", "failed", "error"):
                    break

                time.sleep(interval)
                elapsed += interval

            logger.info(
                "Final status for video_id=%s is %s",
                video_id,
                final_status,
            )

            assert final_status in ("completed", "failed", "error"), (
                f"Video {video_id} did not reach a terminal state within timeout. "
                f"Last known status: {final_status}"
            )

    def test_pending_videos_do_not_have_captions(self, base_headers):
        """
        Ensure pending videos do not return captions.
        """
        logger.info("Validating pending videos caption behavior")

        videos = self.fetch_all_videos(base_headers)

        pending_videos = [
            v for v in videos if v.get("status") == "pending"
        ]

        logger.info("Found %d pending videos", len(pending_videos))

        if not pending_videos:
            pytest.skip("No videos in 'pending' state found.")

        for video in pending_videos:
            video_id = video["id"]

            logger.info("Checking captions for pending video_id=%s", video_id)

            resp = requests.get(
                f"{BASE_URL}/api/captions",
                headers=base_headers,
                params={"videoId": video_id},
            )

            logger.info(
                "GET /api/captions video_id=%s status=%s",
                video_id,
                resp.status_code,
            )

            assert resp.status_code in (400, 404, 409), (
                f"Pending video {video_id} returned {resp.status_code}. "
                f"Expected 400/404/409. Body: {resp.text}"
            )