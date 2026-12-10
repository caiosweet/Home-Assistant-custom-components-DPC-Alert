"""The DPC Alert cards, in a browser."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from playwright.async_api import Browser
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.dpc.const import CONF_MUNICIPALITY
from tests import setup_integration
from tests.visual import LAPTOP, PHONE, differs, screenshot

pytestmark = pytest.mark.visual

CARDS_DASHBOARD: dict[str, Any] = {
    "views": [
        {
            "title": "Cards",
            "path": "cards",
            "type": "sections",
            "sections": [
                {"type": "grid", "cards": [{"type": f"custom:{card}"}]}
                for card in ("dpc-card", "dpc-bulletin-card", "dpc-map-card")
            ],
        }
    ]
}
"""A dashboard of the user with each card of the place in a section, their
options left as they are."""


@pytest.mark.parametrize("dashboard", [CARDS_DASHBOARD])
@pytest.mark.parametrize("entry_options", [{CONF_MUNICIPALITY: "Roma"}])
async def test_cards(
    hass: HomeAssistant,
    frontend_url: str,
    browser: Browser,
    token: str,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """The alert, the bulletins and the maps of Roma, each in a section."""
    await setup_integration(hass, mock_config_entry)

    problems = [
        differs(
            f"cards-{width}",
            await screenshot(browser, frontend_url, "/lovelace/cards", token, width),
        )
        for width in (PHONE, LAPTOP)
    ]

    assert not [problem for problem in problems if problem]
