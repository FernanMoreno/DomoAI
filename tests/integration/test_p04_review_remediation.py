"""P04 independent review remediation RR-05, RR-06 and RR-07 (2026-11-27)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from domoai.config.settings import Settings
from domoai.mcp.gateway import GatewayApplication, build_gateway
from tests.integration.test_household_consent import _b1_overrides, _b1_provision

pytestmark = pytest.mark.asyncio


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    return Settings(
        database_path=tmp_path / "runtime.sqlite3",
        audit_database_path=tmp_path / "audit.sqlite3",
        commissioning_manifest_path=tmp_path / "commissioning.json",
        connection_master_key_path=tmp_path / "master.key",
        mcp_tenant_id="tenant-a",
        mcp_household_id="home-a",
        mcp_deployment_id="edge",
        mcp_host="127.0.0.1",
        mcp_public_url="http://127.0.0.1:8765",
        **overrides,
    )


async def test_rr05_an_injected_verifier_from_another_file_is_refused(tmp_path: Path) -> None:
    from domoai.mcp.auth import StaticBearerTokenVerifier
    from domoai.mcp.configured import build_configured_server

    files = _b1_provision(tmp_path)
    # A verifier loaded from the resident file is not the configured MCP credential.
    foreign = StaticBearerTokenVerifier.from_file(files["paths"]["resident"])
    with pytest.raises(ValueError, match="token file"):
        await build_configured_server(
            _settings(tmp_path, **_b1_overrides(files)),
            require_configured_adapter=False,
            control_plane_mode=True,
            client_token_verifier=foreign,
        )
    assert not (tmp_path / "runtime.sqlite3").exists(), "rejected before build_runtime"


async def test_rr06_resident_adapter_closes_when_gateway_construction_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import domoai.management.api as management_api

    built: list[Any] = []
    original = GatewayApplication._build_resident_consent

    def capture(self: GatewayApplication, *args: Any) -> Any:
        adapter = original(self, *args)
        built.append(adapter)
        return adapter

    def explode(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("management app construction failed")

    monkeypatch.setattr(GatewayApplication, "_build_resident_consent", capture)
    monkeypatch.setattr(management_api, "create_management_app", explode)
    files = _b1_provision(tmp_path)
    with pytest.raises(RuntimeError, match="management app"):
        await build_gateway(
            _settings(tmp_path, **_b1_overrides(files)),
            require_configured_adapter=False,
            control_plane_mode=True,
        )
    assert built and built[0] is not None
    assert built[0]._closed is True


async def test_rr06_resident_adapter_closes_when_the_lifespan_entry_fails(
    tmp_path: Path,
) -> None:
    files = _b1_provision(tmp_path)
    gateway = await build_gateway(
        _settings(tmp_path, **_b1_overrides(files)),
        require_configured_adapter=False,
        control_plane_mode=True,
    )
    try:
        adapter = gateway._resident_consent
        assert adapter is not None and adapter._closed is False

        @asynccontextmanager
        async def broken_run() -> Any:
            raise RuntimeError("session manager failed to start")
            yield  # pragma: no cover

        gateway.server.session_manager.run = broken_run  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="session manager"):
            async with gateway.app.router.lifespan_context(gateway.app):
                pass  # pragma: no cover
        assert adapter._closed is True
    finally:
        await gateway.close()


async def test_rr07_reload_reports_overlapping_resident_and_mcp_credentials(
    tmp_path: Path,
) -> None:
    from tests.fixtures.household_onboarding import onboarding_gateway

    files = _b1_provision(tmp_path)
    async with onboarding_gateway(tmp_path, **_b1_overrides(files)) as gateway:
        # The resident file now carries the MCP record: hashes overlap after reload.
        files["paths"]["resident"].write_text(
            files["paths"]["mcp"].read_text(encoding="utf-8"), encoding="utf-8"
        )
        with pytest.raises(ValueError, match="separat") as caught:
            gateway.reload_credentials()
        assert str(files["paths"]["resident"]) not in str(caught.value)
        assert files["tokens"]["mcp"] not in str(caught.value)
        assert gateway._resident_consent is not None
        assert gateway._resident_consent._closed is True


async def test_rr11_a_verifier_of_a_replaced_file_is_refused(tmp_path: Path) -> None:
    import os
    import shutil

    from domoai.mcp.auth import StaticBearerTokenVerifier
    from domoai.mcp.configured import build_configured_server

    files = _b1_provision(tmp_path)
    mcp_file = files["paths"]["mcp"]
    stale = StaticBearerTokenVerifier.from_file(mcp_file)
    # Same canonical path, different physical file: the verifier did not load this one.
    replacement = tmp_path / "replacement.json"
    shutil.copy2(mcp_file, replacement)
    os.replace(replacement, mcp_file)
    with pytest.raises(ValueError, match="token file"):
        await build_configured_server(
            _settings(tmp_path, **_b1_overrides(files)),
            require_configured_adapter=False,
            control_plane_mode=True,
            client_token_verifier=stale,
        )


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/resident/decisions/x",
        "/api/v1/resident/decisions/a/b",
        "/api/v1/resident/decisionsx",
        "/api/v1/resident/session",
        "/api/v1/mcp",
    ],
)
async def test_rr14_settings_and_management_share_one_receipt_predicate(path: str) -> None:
    from domoai.config.resident_paths import is_resident_receipt_path
    from domoai.management.auth import is_resident_consent_request

    assert is_resident_consent_request("GET", path) is is_resident_receipt_path(path)
    try:
        Settings(mcp_path=path)
        rejected = False
    except ValueError:
        rejected = True
    reserved_post = is_resident_consent_request("POST", path)
    assert rejected is (is_resident_receipt_path(path) or reserved_post)
