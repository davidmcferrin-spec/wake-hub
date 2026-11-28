"""Home Assistant test fixtures for the Wake Hub integration."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations, verify_cleanup):
    """Load custom_components/wakehub for every test."""
    yield
    # The c-ares resolver starts a daemon thread the Home Assistant test plugin does not expect.
    import threading

    for thread in threading.enumerate():
        if "_run_safe_shutdown_loop" in thread.name:
            thread.name = "waitpid-ares"
