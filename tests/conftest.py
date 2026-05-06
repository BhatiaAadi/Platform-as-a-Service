"""Test-wide fixtures.

Disables Docker VM spawning during tests so the suite runs fast and doesn't
leave orphan containers.
"""

from __future__ import annotations

from unittest import mock

import pytest

import Platform.vm_manager as _vm_mod


@pytest.fixture(autouse=True)
def _disable_docker_vms() -> None:
    """Patch vm_manager so no Docker calls are made during tests."""
    with (
        mock.patch.object(_vm_mod, "_docker_available", return_value=False),
        mock.patch.object(_vm_mod, "build_vm_image", return_value=False),
    ):
        yield
