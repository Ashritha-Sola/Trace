"""Test-suite defaults: run offline with an isolated state dir and authentication disabled.

Auth-specific tests (test_auth.py) switch authentication on explicitly for their own app instance.
"""

import os
import tempfile

_STATE = tempfile.mkdtemp(prefix="trace-test-state-")
os.environ.setdefault("TRACE_STATE_DIR", _STATE)
os.environ.setdefault("TRACE_AUTH_ENABLED", "false")
os.environ.setdefault("TRACE_PASSWORD_ITERATIONS", "2000")  # fast hashing in tests only
os.environ.pop("DATABASE_URL", None)  # always SQLite in tests
