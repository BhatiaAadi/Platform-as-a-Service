"""Test-wide fixtures.

Disables Docker VM spawning and MongoDB persistence during tests so the
suite runs fast and doesn't leave orphan containers or require a running
MongoDB instance.
"""

from __future__ import annotations

from unittest import mock

import pytest

import Platform.vm_manager as _vm_mod
import Platform.registry_store as _reg_mod


@pytest.fixture(autouse=True)
def _disable_external_services() -> None:
    """Patch vm_manager and registry_store so no Docker or MongoDB calls are made."""
    with (
        mock.patch.object(_vm_mod, "_docker_available", return_value=False),
        mock.patch.object(_vm_mod, "build_vm_image", return_value=False),
        mock.patch.object(_reg_mod, "_client", side_effect=RuntimeError("MongoDB disabled in tests")),
    ):
        yield
