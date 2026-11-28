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
    # Home Assistant 2025 rejects the c-ares thread name. 2026 allows that name.
    from homeassistant.const import MAJOR_VERSION

    if MAJOR_VERSION >= 2026:
        return
    import threading

    for thread in threading.enumerate():
        if "_run_safe_shutdown_loop" in thread.name:
            thread.name = "waitpid-ares"
