"""Fixtures of the visual tests: Home Assistant served to a browser."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from http import HTTPStatus
import logging
import re
import socket
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.http.config import HTTP_STORAGE_SCHEMA
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from playwright.async_api import Browser, async_playwright
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from tests import PUBLICATION_DAY, mock_dpc_responses

LOCALHOST = "127.0.0.1"

STRATEGY = {"strategy": {"type": "custom:dpc-alert"}}
"""The DPC Alert dashboard, as the Add dashboard dialog writes it."""

OPENSTREETMAP = re.compile(r"^https://(vector|tile)\.openstreetmap\.org/")
"""The tiles of the map, which Home Assistant asks for the browser (map_tiles)."""


@pytest.fixture(autouse=True)
def disable_http_server() -> None:
    """Let the server of Home Assistant start: the harness keeps it closed."""


@pytest.fixture
def dashboard() -> dict[str, Any]:
    """Return the configuration of the default dashboard; parametrize it."""
    return STRATEGY


@pytest.fixture
def mock_dpc(
    aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> AiohttpClientMocker:
    """Serve the default DPC bulletins, with the maps DPC published, to see them."""
    freezer.move_to(PUBLICATION_DAY)
    mock_dpc_responses(aioclient_mock, published_maps=True)
    return aioclient_mock


@pytest.fixture
def token(mock_dpc: AiohttpClientMocker, hass_access_token: str) -> str:
    """Return the access token of the browser, created at the frozen time.

    After ``mock_dpc`` moves the clock back to the day of the bulletins: a
    token created before would be issued in the future, and refused.
    """
    return hass_access_token


def free_port() -> int:
    """Return a port of the machine nobody listens on."""
    with socket.socket() as sock:
        sock.bind((LOCALHOST, 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture
async def frontend_url(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    socket_enabled: None,
    dashboard: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    aioclient_mock: AiohttpClientMocker,
) -> str:
    """Serve the frontend of Home Assistant, onboarded, with the dashboard.

    Set up before the integration, which offers its modules only to a
    frontend already set up. The map has no tiles: OpenStreetMap is not
    reached. Return the address of the server.
    """
    aioclient_mock.get(OPENSTREETMAP, status=HTTPStatus.NOT_FOUND)
    # Its time zone of the frozen clock has no offset, and each request logs a
    # traceback
    monkeypatch.setattr(logging.getLogger("aiohttp.access"), "disabled", True)
    port = free_port()
    hass_storage["onboarding"] = {
        "version": 4,
        "minor_version": 1,
        "key": "onboarding",
        "data": {"done": ["user", "core_config", "analytics", "integration"]},
    }
    hass_storage["lovelace"] = {
        "version": 1,
        "minor_version": 1,
        "key": "lovelace",
        "data": {"config": dashboard},
    }
    # The address as already confirmed: a new one would ask to confirm it
    hass_storage["http"] = {
        "version": 2,
        "minor_version": 2,
        "key": "http",
        "data": {
            "stable": HTTP_STORAGE_SCHEMA(
                {"server_host": [LOCALHOST], "server_port": port}
            ),
            "pending": None,
            "yaml_migration_done": True,
        },
    }
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "frontend", {})
    return f"http://{LOCALHOST}:{port}"


@pytest.fixture
async def browser() -> AsyncGenerator[Browser]:
    """Return Chromium, headless."""
    async with async_playwright() as playwright:
        chromium = await playwright.chromium.launch()
        yield chromium
        await chromium.close()
