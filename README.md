# SignSetu QA Intern — Final Round Test Suite
### Video Caption Processing Pipeline API

---

## 📁 Project Structure

```
qa_test_suite/
├── config.py                 # Base URL, Candidate ID, timeout settings
├── helpers.py                # Reusable utilities (polling, ID extraction)
├── conftest.py               # Pytest fixtures (auth, video creation, cleanup)
├── test_auth.py              # Authentication endpoint tests
├── test_videos.py            # Video CRUD tests (create, list, get, delete)
├── test_captions.py          # Caption processing + async polling tests
├── test_vulnerabilities.py   # Bug hunting (5 critical + bonus)
├── pytest.ini                # Pytest configuration
├── requirements.txt          # Python dependencies
└── README.md                 # This file
```

---

## ⚙️ Setup Instructions

### Step 1 — Prerequisites
- Python 3.8 or higher installed
- A terminal / command prompt open inside the `qa_test_suite/` folder

### Step 2 — Install dependencies
```bash
pip install -r requirements.txt
```

### Step 3 — Set your Candidate ID
Open `config.py` and replace `"YOUR_CANDIDATE_ID_HERE"` with your actual ID:
```python
CANDIDATE_ID = "your_actual_id_here"
```
> ⚠️ Every API request includes this as the `X-Candidate-ID` header. Without it, all tests will fail.

### Step 4 — Run the tests
```bash
# Run everything
pytest

# Run with HTML report saved to report.html
pytest --html=report.html

# Run only one file
pytest test_vulnerabilities.py

# Run only one specific test
pytest test_videos.py::TestDeleteVideo::test_double_delete_returns_404

# Run in parallel (faster, requires pytest-xdist)
pytest -n auto
```

---

## 🧪 Testing Strategy

### How I Handled the Asynchronous Caption Processing

Caption generation is not instant — it's a background job. The challenge was:
1. Trigger the job with `POST /api/videos/{id}/process-captions`
2. The server responds immediately with "job queued" (202 Accepted)
3. We must then **poll** `GET /api/videos/{id}` until `status` becomes `"completed"` or `"failed"`

**My solution:** The `poll_for_status()` function in `helpers.py` implements an **exponential timeout polling loop**. It checks the status every 3 seconds for up to 90 seconds. If the job never finishes, it raises a `TimeoutError` — the test fails clearly instead of hanging forever.

```
Timeline:
 0s  → POST process-captions → server responds "202 Accepted"
 3s  → GET /api/videos/{id}  → status: "processing"
 6s  → GET /api/videos/{id}  → status: "processing"
 9s  → GET /api/videos/{id}  → status: "completed" ✅
```

### Repeatability — The "Re-Run Trap"

The assignment warns: *"If your script passes on the first run but fails on the second run, you have fallen into one of the traps."*

**The trap:** If you hardcode a video title like `"Test Video"`, the first run creates it fine. The second run tries to create it again — but if the server enforces title uniqueness, it returns 409 Conflict, and your test fails even though your code is correct.

**My solution:** Every video payload uses `uuid.uuid4().hex[:8]` to generate a random 8-character suffix:
```python
title = f"Test Video {uuid.uuid4().hex[:8]}"
# e.g., "Test Video 3d8f2a1c" — different every run ✅
```

**Additionally:** The `created_video` fixture uses `yield` to guarantee cleanup (deletion) after every test, even if the test crashes. This prevents leftover data from polluting subsequent runs.

---

## Bugs & Vulnerabilities Found

### Bug 1 — Double Processing / Idempotency Violation
**Test:** `test_vulnerabilities.py::TestBug1_DoubleProcessing`

**What it is:** Calling `POST /api/videos/{id}/process-captions` twice on the same video.

**Expected behavior:** The second call should return `409 Conflict` (already processing) or be safely idempotent (no duplicate jobs).

**Potential bug:** Both calls return 200/202, silently queuing two caption jobs for the same video. This can cause duplicate data, billing errors, or a stuck "processing" state if the jobs conflict.

**How my test catches it:** Fires the endpoint twice and asserts the second call returns 409, or that the final status is still `"completed"` (not stuck or corrupted).

---

### Bug 2 — Ghost State (Processing a Deleted Video)
**Test:** `test_vulnerabilities.py::TestBug2_GhostStateAfterDelete`

**What it is:** After deleting a video, attempting to trigger caption processing on its ID.

**Expected behavior:** `404 Not Found` — the video no longer exists.

**Potential bug:** The server still has the video cached in memory and accepts the processing request, running a job on a resource that doesn't exist in the database. This can cause data corruption or orphaned jobs.

**How my test catches it:** Creates → deletes → triggers processing, asserts `404`.

---

### Bug 3 — IDOR (Insecure Direct Object Reference)
**Test:** `test_vulnerabilities.py::TestBug3_IDOR`

**What it is:** One of the OWASP Top 10 security vulnerabilities. User A can access or delete User B's videos simply by knowing or guessing the video ID.

**Expected behavior:** `403 Forbidden` or `404` when accessing another user's resource.

**Potential bug:** The API only checks "is this a valid video ID?" but not "does this video BELONG to this user?" — so any authenticated user can access any video.

**How my test catches it:** Creates a video with Auth Token A, then creates a second session (Auth Token B / different Candidate ID) and tries to GET and DELETE the first video.

---

### Bug 4 — Race Condition (Simultaneous Process + Delete)
**Test:** `test_vulnerabilities.py::TestBug4_RaceCondition`

**What it is:** Two operations fire at the exact same time using threads. The server must handle the conflict gracefully.

**Expected behavior:** One operation wins, the other gets an appropriate error (404 or 409). No 500 crashes.

**Potential bug:** The server crashes with a 500 error because it didn't use database transactions to prevent conflicting concurrent operations.

**How my test catches it:** Python `threading.Thread` fires both requests simultaneously and checks neither returns 500.

---

### Bug 5 — Non-Repeatable Test Trap (Uniqueness Constraint)
**Test:** `test_vulnerabilities.py::TestBug5_Repeatability`

**What it is:** The API may enforce unique video titles. A test that uses a hardcoded title passes on the first run but fails on every subsequent run.

**The insight:** This isn't just about our test code being bad — it reveals a hidden API constraint (title uniqueness) that also affects real users trying to create videos with the same name.

**How my test catches it:** Deliberately creates the same title twice and observes the behavior. Also confirms that UUID-based titles always succeed.

---

### Bonus Bugs

| Bug | Test | What It Checks |
|-----|------|----------------|
| Invalid limit param | `TestBonusVulnerabilities::test_invalid_limit_parameter` | `limit=-1`, `limit=abc` must not cause 500 |
| Injection attacks | `TestBonusVulnerabilities::test_sql_injection_in_video_id` | SQL/NoSQL/XSS in ID field must not cause 200 or 500 |
| Data cross-contamination | `TestBonusVulnerabilities::test_caption_data_belongs_to_correct_video` | Captions returned must belong to the video that was requested |
| Unauthenticated processing | `TestCaptionProcessing::test_process_without_auth_fails` | No token → must be 401/403 |
| Caption before processing | `TestCaptionFetching::test_fetch_captions_before_processing_returns_appropriate_status` | Must get 404/400, not 500 or empty 200 |

---

## 📊 Expected Test Output

When all bugs are properly caught, you'll see output like:
```
PASSED  test_auth.py::TestAuthentication::test_auth_returns_200
PASSED  test_auth.py::TestAuthentication::test_auth_response_contains_token
FAILED  test_auth.py::TestAuthentication::test_consecutive_auth_tokens_are_different
       AssertionError: BUG FOUND: Server returned identical tokens on consecutive auth calls.
...
```

A **FAILED** test with a `BUG FOUND` message means you successfully caught a real bug.

---

## 🏗️ Key Design Decisions

| Decision | Why |
|----------|-----|
| UUID in all test data | Prevents re-run failures from uniqueness constraints |
| `yield` in fixtures | Guarantees cleanup even when tests crash |
| `scope="session"` for auth | Auth happens once; reused across all tests (faster) |
| `scope="function"` for videos | Each test gets a fresh video (isolation) |
| `poll_for_status()` utility | Centralizes async handling; one place to tune timeouts |
| `extract_id()` and `extract_token()` | Handles API field name variations gracefully |
