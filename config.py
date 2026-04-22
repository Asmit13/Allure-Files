# ============================================================
# config.py — Central configuration for the entire test suite
# ============================================================
# WHY THIS FILE EXISTS:
#   Instead of scattering the base URL or candidate ID across
#   every test file, we define them ONCE here. If something changes,
#   you update it in ONE place only.
# ============================================================

# The server we are testing against
BASE_URL = "https://qa-testing-navy.vercel.app"

# ⚠️  IMPORTANT: Replace this with YOUR actual Candidate ID.
#    The assignment says every request MUST include this as a header.
#    Think of it like a personal namespace — it keeps your test data
#    separate from other candidates hitting the same sandbox.
# This X-Candidate-ID is already active. Generate a unique ID per test run
import uuid

CANDIDATE_ID = f"test-{uuid.uuid4().hex[:8]}"

# How long (in seconds) we wait for an async caption job to finish
# before we declare it a timeout failure
POLL_TIMEOUT_SECONDS = 90

# How frequently (in seconds) we check the job status while polling
POLL_INTERVAL_SECONDS = 3
