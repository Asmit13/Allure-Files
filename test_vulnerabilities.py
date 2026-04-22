# ============================================================
# test_vulnerabilities.py — Active Bug & Vulnerability Hunting
# ============================================================
#
# This file is dedicated to BREAKING the API on purpose.
# The assignment says there are 5 critical bugs + bonus ones.
# A great QA engineer doesn't just test the happy path —
# they think like an attacker.
#
# BUGS WE'RE HUNTING:
#   Bug 1 — Double Processing / Idempotency Violation
#   Bug 2 — Processing a Deleted Video (Ghost State)
#   Bug 3 — IDOR (Insecure Direct Object Reference)
#   Bug 4 — Race Condition (Process + Delete simultaneously)
#   Bug 5 — Non-Repeatable Tests (the "re-run trap")
#   Bonus — SQL/NoSQL Injection in ID fields
#   Bonus — Negative/Invalid limit parameter
#   Bonus — Caption data integrity (wrong captions for wrong video)
#
# ============================================================

import uuid
import time
import threading
import requests
import pytest
from config import BASE_URL
from helpers import extract_id, poll_for_status


class TestBug1_DoubleProcessing:
    """
    BUG 1: What happens when you call process-captions TWICE on the same video?

    EXPECTED BEHAVIOR (correct):
        - First call: 200/202 ✅
        - Second call: 409 Conflict ("already processing" or "already completed") ❌ or idempotent 200

    BUG BEHAVIOR (wrong):
        - Both calls succeed (200/202), creating duplicate jobs, corrupted state,
          or double-charged resources.
    """

    def test_double_processing_is_rejected_or_idempotent(self, auth_headers, created_video):
        """
        Trigger caption processing twice on the same video.
        The second call should either:
          (a) Be rejected with 409 Conflict, OR
          (b) Be idempotent (returns same result, no side effects)
        It must NOT create a duplicate processing job.
        """
        video_id, _ = created_video

        # First trigger
        resp1 = requests.post(
            url=f"{BASE_URL}/api/videos/{video_id}/process-captions",
            headers=auth_headers,
            json={},
        )
        assert resp1.status_code in (200, 201, 202), (
            f"First processing trigger failed: {resp1.status_code}"
        )

        # Small pause to let the server register the job
        time.sleep(0.5)

        # Second trigger — this is the trap
        resp2 = requests.post(
            url=f"{BASE_URL}/api/videos/{video_id}/process-captions",
            headers=auth_headers,
            json={},
        )

        # Either 409 (rejected) or a consistent 2xx (idempotent) is acceptable
        # What's NOT acceptable is 500 or creating a duplicate job silently
        acceptable = (200, 201, 202, 409)
        assert resp2.status_code in acceptable, (
            f"BUG 1 FOUND — Double Processing:\n"
            f"  Second call to process-captions returned {resp2.status_code}.\n"
            f"  Body: {resp2.text}\n"
            f"  If 500: server crashed on duplicate trigger.\n"
            f"  If 200 silently: duplicate jobs may be created."
        )

    def test_double_processing_does_not_corrupt_final_status(self, auth_headers, created_video):
        """
        Even if double-processing is allowed, the final video status
        must still be 'completed', not 'processing' stuck forever or 'failed'.
        """
        video_id, _ = created_video

        # Trigger twice in rapid succession
        requests.post(f"{BASE_URL}/api/videos/{video_id}/process-captions",
                      headers=auth_headers, json={})
        requests.post(f"{BASE_URL}/api/videos/{video_id}/process-captions",
                      headers=auth_headers, json={})

        # Now poll and verify it eventually completes
        final = poll_for_status(
            video_id=video_id,
            headers=auth_headers,
            base_url=BASE_URL,
            target_statuses=["completed", "failed"],
        )
        assert final.get("status") == "completed", (
            f"BUG 1 EXTENSION: Double processing led to final status "
            f"'{final.get('status')}' instead of 'completed'. "
            f"The duplicate trigger corrupted the pipeline."
        )


class TestBug2_GhostStateAfterDelete:
    """
    BUG 2: What happens if you trigger processing AFTER the video is deleted?

    The server might retain the video in memory/cache even after DELETE.
    This is called "ghost state" — the resource is deleted from the DB
    but the server still knows about it.

    EXPECTED: 404 (video doesn't exist)
    BUG: 200/202 (server processes a ghost resource) or 500 (crash)
    """

    def test_processing_deleted_video_returns_404(self, auth_headers, unique_video_payload):
        """
        1. Create a video
        2. Delete it
        3. Try to process it → must get 404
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
        assert del_resp.status_code in (200, 204), f"Delete failed: {del_resp.status_code}"

        # Try to process the deleted video
        process_resp = requests.post(
            url=f"{BASE_URL}/api/videos/{video_id}/process-captions",
            headers=auth_headers,
            json={},
        )
        assert process_resp.status_code == 404, (
            f"BUG 2 FOUND — Ghost State:\n"
            f"  Processing a DELETED video returned {process_resp.status_code} "
            f"instead of 404.\n"
            f"  Body: {process_resp.text}\n"
            f"  The server is operating on a resource that no longer exists."
        )


class TestBug3_IDOR:
    """
    BUG 3: IDOR — Insecure Direct Object Reference

    This is one of the most common and dangerous API security vulnerabilities.
    It happens when you can access ANOTHER user's data just by guessing their ID.

    Example:
        YOU have video with ID = "abc123"
        You guess that another user has ID = "abc124"
        You GET /api/videos/abc124 — and the server shows you their private video!

    In this test suite, we simulate it by using a DIFFERENT auth token to
    try to access videos we created with the original token.
    """

    def test_cannot_access_other_users_video_with_different_token(
        self, auth_headers, created_video, base_headers
    ):
        """
        Create a second auth session (simulating a different user).
        That second user should NOT be able to access the first user's video.
        """
        video_id, _ = created_video

        # Get a second, different auth token (different "user")
        second_auth_resp = requests.post(
            url=f"{BASE_URL}/api/auth",
            headers={
                **base_headers,
                "X-Candidate-ID": f"OTHER_CANDIDATE_{uuid.uuid4().hex[:4]}",
            },
            json={},
        )

        if second_auth_resp.status_code not in (200, 201):
            pytest.skip("Could not create second auth session for IDOR test.")

        second_token = None
        for key in ("token", "access_token", "sessionToken"):
            if key in second_auth_resp.json():
                second_token = second_auth_resp.json()[key]
                break

        if not second_token:
            pytest.skip("Could not extract second token.")

        second_headers = {
            **base_headers,
            "X-Candidate-ID": f"OTHER_CANDIDATE_{uuid.uuid4().hex[:4]}",
            "Authorization": f"Bearer {second_token}",
        }

        # Try to access the first user's video with the second user's token
        resp = requests.get(
            url=f"{BASE_URL}/api/videos/{video_id}",
            headers=second_headers,
        )
        assert resp.status_code in (403, 404), (
            f"BUG 3 FOUND — IDOR Vulnerability:\n"
            f"  A different user (different candidate ID) was able to access "
            f"video '{video_id}' with status {resp.status_code}.\n"
            f"  Users must only be able to access their OWN resources."
        )

    def test_cannot_delete_other_users_video(
        self, auth_headers, created_video, base_headers
    ):
        """
        Similarly, a different user must not be able to DELETE another's video.
        """
        video_id, _ = created_video

        second_resp = requests.post(
            url=f"{BASE_URL}/api/auth",
            headers={
                **base_headers,
                "X-Candidate-ID": f"ATTACKER_{uuid.uuid4().hex[:4]}",
            },
            json={},
        )
        if second_resp.status_code not in (200, 201):
            pytest.skip("Could not set up attacker session.")

        second_token = None
        for key in ("token", "access_token", "sessionToken"):
            if key in second_resp.json():
                second_token = second_resp.json()[key]
                break
        if not second_token:
            pytest.skip("No attacker token.")

        attacker_headers = {
            **base_headers,
            "X-Candidate-ID": f"ATTACKER_{uuid.uuid4().hex[:4]}",
            "Authorization": f"Bearer {second_token}",
        }

        # Attacker tries to delete victim's video
        del_resp = requests.delete(
            url=f"{BASE_URL}/api/videos/{video_id}",
            headers=attacker_headers,
        )
        assert del_resp.status_code in (403, 404), (
            f"BUG 3 EXTENSION — IDOR Delete:\n"
            f"  Different user could DELETE video '{video_id}' "
            f"(status {del_resp.status_code})."
        )


class TestBug4_RaceCondition:
    """
    BUG 4: Race Condition — Process and Delete simultaneously

    A race condition happens when two operations happen at the same time
    and the server doesn't handle the conflict safely.

    Scenario:
        Thread A: POST /api/videos/{id}/process-captions  ← starts job
        Thread B: DELETE /api/videos/{id}                  ← deletes video
        (both happen at the same time)

    Expected: One of them wins gracefully. No crashes (500), no corrupted state.
    Bug: Server returns 500, or the video gets stuck in "processing" forever
         because the job references a deleted resource.
    """

    def test_concurrent_process_and_delete_does_not_crash(
        self, auth_headers, unique_video_payload
    ):
        """
        Fire process-captions and delete simultaneously via threads.
        Assert no 500 errors occur (server should not crash).
        """
        # Create a video to attack
        create_resp = requests.post(
            url=f"{BASE_URL}/api/videos",
            headers=auth_headers,
            json=unique_video_payload,
        )
        assert create_resp.status_code in (200, 201)
        video_id = extract_id(create_resp.json())

        results = {}  # store responses from both threads

        def trigger_process():
            resp = requests.post(
                url=f"{BASE_URL}/api/videos/{video_id}/process-captions",
                headers=auth_headers,
                json={},
            )
            results["process"] = resp.status_code

        def trigger_delete():
            resp = requests.delete(
                url=f"{BASE_URL}/api/videos/{video_id}",
                headers=auth_headers,
            )
            results["delete"] = resp.status_code

        # Launch both threads at the same time
        t1 = threading.Thread(target=trigger_process)
        t2 = threading.Thread(target=trigger_delete)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        process_code = results.get("process", 0)
        delete_code = results.get("delete", 0)

        # Neither operation should cause a 500 Internal Server Error
        assert process_code != 500, (
            f"BUG 4 FOUND — Race Condition:\n"
            f"  process-captions returned 500 during concurrent delete.\n"
            f"  The server crashed under concurrent load."
        )
        assert delete_code != 500, (
            f"BUG 4 FOUND — Race Condition:\n"
            f"  DELETE returned 500 during concurrent process trigger.\n"
            f"  The server crashed under concurrent load."
        )

        print(f"\n  [race condition] process={process_code}, delete={delete_code}")


class TestBug5_Repeatability:
    """
    BUG 5: The Re-Run Trap (Non-Repeatable Tests)

    The assignment specifically hints: "If your script passes on the first
    run but fails on the second run, you have fallen into one of the traps."

    This is usually caused by:
    (a) Hardcoded unique fields — e.g., title="Test Video" fails on re-run
        because a video with that title already exists.
    (b) Tests that don't clean up — leftover data from run 1 conflicts in run 2.
    (c) Counters/sequences that reset — the server resets IDs, causing collisions.

    These tests VERIFY that our suite itself is repeatable.
    """

    def test_creating_same_title_twice_fails_gracefully(self, auth_headers):
        """
        Verify behavior when the same title is used twice.
        The server should either:
          (a) Allow it (titles are not unique) → fine
          (b) Reject the second one with 409 Conflict → fine

        What's NOT fine: returning 500 (server crash).
        This test also REVEALS the uniqueness constraint so we know to use UUIDs.
        """
        payload = {"title": "REPEATABILITY_TEST_FIXED_TITLE",
                   "url": "https://example.com/repeat.mp4"}

        resp1 = requests.post(f"{BASE_URL}/api/videos", headers=auth_headers, json=payload)
        id1 = extract_id(resp1.json()) if resp1.status_code in (200, 201) else None

        resp2 = requests.post(f"{BASE_URL}/api/videos", headers=auth_headers, json=payload)

        # Cleanup whatever was created
        for vid_id in [id1]:
            if vid_id:
                requests.delete(f"{BASE_URL}/api/videos/{vid_id}", headers=auth_headers)

        # Neither should be a 500
        assert resp1.status_code not in (500,), f"First creation returned 500: {resp1.text}"
        assert resp2.status_code not in (500,), f"Second creation returned 500: {resp2.text}"

        # If second is 409 = uniqueness enforced (titles must be unique)
        # If second is 200/201 = duplicate titles allowed
        # Both are valid behaviors, but we now KNOW which it is
        print(
            f"\n  [repeatability] Duplicate title behavior: "
            f"status={resp2.status_code} → "
            f"{'UNIQUE constraint enforced (use UUID in titles!)' if resp2.status_code == 409 else 'Duplicates allowed'}"
        )

    def test_uuid_based_titles_always_succeed(self, auth_headers):
        """
        Confirm that UUID-suffixed titles NEVER conflict, making tests repeatable.
        This is our defense against Bug 5.
        """
        payloads = [
            {"title": f"Repeat Test {uuid.uuid4().hex}", "url": "https://example.com/a.mp4"},
            {"title": f"Repeat Test {uuid.uuid4().hex}", "url": "https://example.com/b.mp4"},
        ]
        ids = []
        for p in payloads:
            resp = requests.post(f"{BASE_URL}/api/videos", headers=auth_headers, json=p)
            assert resp.status_code in (200, 201), (
                f"UUID-based title creation failed: {resp.status_code}. Body: {resp.text}"
            )
            ids.append(extract_id(resp.json()))

        # Cleanup
        for vid_id in ids:
            requests.delete(f"{BASE_URL}/api/videos/{vid_id}", headers=auth_headers)

        assert len(ids) == 2, "Both UUID-title videos should have been created."


class TestBonusVulnerabilities:
    """
    Bonus bug hunting — edge cases beyond the 5 main ones.
    """

    def test_invalid_limit_parameter(self, auth_headers):
        """
        BONUS: What happens with a negative or non-numeric limit?
        GET /api/videos?limit=-1 or ?limit=abc
        Expected: 400 (bad request) or graceful fallback.
        Bug: 500 crash, or returning ALL records (limit ignored).
        """
        for bad_limit in ["-1", "0", "abc", "99999999"]:
            resp = requests.get(
                url=f"{BASE_URL}/api/videos",
                headers=auth_headers,
                params={"limit": bad_limit},
            )
            assert resp.status_code != 500, (
                f"BONUS BUG: limit={bad_limit} caused a 500 server crash."
            )
            print(f"  [limit test] limit={bad_limit} → {resp.status_code}")

    def test_sql_injection_in_video_id(self, auth_headers):
        """
        BONUS: Classic injection attack. If video IDs are passed directly into
        a database query without sanitization, special characters can manipulate
        the query.

        Examples of injection strings:
            "1' OR '1'='1"   → SQL injection
            "{'$gt': ''}"    → MongoDB NoSQL injection
            "<script>alert(1)</script>" → Stored XSS

        Expected: 400 or 404 (graceful rejection).
        Bug: 500 (crash revealing DB info) or 200 (injection succeeded).
        """
        injection_ids = [
            "1' OR '1'='1",
            "' DROP TABLE videos; --",
            "{'$gt': ''}",
            "<script>alert(1)</script>",
            "../../../etc/passwd",
        ]
        for injection in injection_ids:
            resp = requests.get(
                url=f"{BASE_URL}/api/videos/{injection}",
                headers=auth_headers,
            )
            assert resp.status_code not in (200, 500), (
                f"BONUS BUG: Injection string '{injection}' returned "
                f"{resp.status_code}. "
                f"200 = injection may have succeeded. "
                f"500 = server crashed on malformed input."
            )
            print(f"  [injection] '{injection[:30]}' → {resp.status_code}")

    def test_caption_data_belongs_to_correct_video(self, auth_headers):
        """
        BONUS: Data integrity check — captions fetched for video A must NOT
        contain data from video B.

        This is a subtle but critical bug: if the server has a caching bug
        or query error, it might return captions from the wrong video.
        """
        import uuid

        videos = []
        # Create two distinct videos
        for i in range(2):
            uid = uuid.uuid4().hex[:8]
            resp = requests.post(
                url=f"{BASE_URL}/api/videos",
                headers=auth_headers,
                json={
                    "title": f"DataIntegrity Video {i} {uid}",
                    "url": f"https://example.com/integrity_{uid}.mp4",
                },
            )
            if resp.status_code in (200, 201):
                videos.append(extract_id(resp.json()))

        if len(videos) < 2:
            pytest.skip("Could not create 2 videos for data integrity test.")

        try:
            # Process both
            for vid_id in videos:
                requests.post(
                    f"{BASE_URL}/api/videos/{vid_id}/process-captions",
                    headers=auth_headers,
                    json={},
                )

            # Poll both to completion
            results = {}
            for vid_id in videos:
                try:
                    final = poll_for_status(
                        vid_id, auth_headers, BASE_URL, ["completed", "failed"], timeout=60
                    )
                    results[vid_id] = final
                except TimeoutError:
                    pass

            # Fetch captions for each and verify the videoId in the response matches
            for vid_id in videos:
                if results.get(vid_id, {}).get("status") == "completed":
                    cap_resp = requests.get(
                        url=f"{BASE_URL}/api/captions",
                        headers=auth_headers,
                        params={"videoId": vid_id},
                    )
                    if cap_resp.status_code == 200:
                        cap_data = cap_resp.json()
                        returned_vid_id = (
                            cap_data.get("videoId") or
                            cap_data.get("video_id") or
                            cap_data.get("id")
                        )
                        if returned_vid_id:
                            assert str(returned_vid_id) == str(vid_id), (
                                f"BONUS BUG — Data Integrity:\n"
                                f"  Requested captions for video '{vid_id}' "
                                f"but response contains videoId='{returned_vid_id}'.\n"
                                f"  This is a data cross-contamination bug."
                            )
        finally:
            # Always clean up both videos
            for vid_id in videos:
                requests.delete(f"{BASE_URL}/api/videos/{vid_id}", headers=auth_headers)
