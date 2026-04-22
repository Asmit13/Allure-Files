# ============================================================
# helpers.py — Reusable utility functions
# ============================================================
# WHY THIS FILE EXISTS:
#   Several tests need to do the same things: wait for a job to
#   finish, extract an ID from a response, etc. Instead of copying
#   that logic into every test, we define it here and import it.
# ============================================================

import time
import requests
from config import POLL_TIMEOUT_SECONDS, POLL_INTERVAL_SECONDS


def extract_id(response_json: dict) -> str:
    """
    Pull the video/resource ID out of an API response.

    WHY: Different APIs use different field names for their IDs.
    Some use "id", some "videoId", some "_id" (MongoDB style).
    This function tries all common variants so our tests don't
    break if the field name is slightly different.

    Returns the ID as a string, or raises AssertionError if not found.
    """
    for key in ("id", "videoId", "video_id", "_id"):
        if key in response_json:
            return str(response_json[key])
    raise AssertionError(
        f"Could not find an ID field in response: {response_json}. "
        f"Tried keys: id, videoId, video_id, _id"
    )


def extract_token(response_json: dict) -> str:
    """
    Pull the auth token out of a login response.

    WHY: Same reasoning as extract_id — APIs vary in naming:
    "token", "access_token", "sessionToken", "jwt", etc.
    """
    for key in ("token", "access_token", "sessionToken", "jwt", "authToken"):
        if key in response_json:
            return str(response_json[key])
    raise AssertionError(
        f"Could not find a token field in response: {response_json}. "
        f"Tried keys: token, access_token, sessionToken, jwt, authToken"
    )


def poll_for_status(
    video_id: str,
    headers: dict,
    base_url: str,
    target_statuses: list,
    timeout: int = POLL_TIMEOUT_SECONDS,
    interval: int = POLL_INTERVAL_SECONDS,
) -> dict:
    """
    Repeatedly GET /api/videos/{id} until the status reaches one of
    the expected values (or we time out).

    WHY THIS IS NEEDED (Async Processing):
        When you call POST /api/videos/{id}/process-captions, the server
        does NOT finish the work immediately. It queues it as a background
        job. The response just says "job started". You then have to POLL
        (keep asking) until the job is done — like tracking a pizza delivery.

        Common statuses you might see:
          "pending"    → job is queued, not started yet
          "processing" → actively being worked on
          "completed"  → done successfully ✅
          "failed"     → something went wrong ❌

    Args:
        video_id:        The ID of the video to check.
        headers:         Auth headers to include in each request.
        base_url:        The API base URL.
        target_statuses: A list of statuses that mean "we're done".
                         E.g., ["completed", "failed"]
        timeout:         Max seconds to wait before giving up.
        interval:        Seconds to wait between each check.

    Returns:
        The final JSON response body when a target status is reached.

    Raises:
        TimeoutError if the status never reaches a target within timeout.
    """
    deadline = time.time() + timeout
    last_status = "unknown"

    while time.time() < deadline:
        resp = requests.get(f"{base_url}/api/videos/{video_id}", headers=headers)

        if resp.status_code == 200:
            data = resp.json()
            last_status = data.get("status", "unknown")
            print(f"  [poll] Video {video_id} status: {last_status}")

            if last_status in target_statuses:
                return data  # ✅ We reached the desired state

        time.sleep(interval)

    raise TimeoutError(
        f"Video {video_id} never reached status in {target_statuses} "
        f"within {timeout}s. Last known status: '{last_status}'"
    )
