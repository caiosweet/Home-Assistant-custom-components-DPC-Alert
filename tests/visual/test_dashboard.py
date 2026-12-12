"""The DPC Alert dashboard, in a browser."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from playwright.async_api import Browser
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.dpc.const import CONF_DAYS, CONF_MUNICIPALITY
from tests import setup_integration
from tests.visual import IPAD_ZOOMED, LAPTOP, PHONE, UHD, differs, screenshot

pytestmark = pytest.mark.visual

ROMA: dict[str, Any] = {CONF_MUNICIPALITY: "Roma"}
"""The municipality of the place of the fixtures, which names its view."""


@pytest.mark.parametrize("entry_options", [ROMA])
async def test_place(
    hass: HomeAssistant,
    frontend_url: str,
    browser: Browser,
    token: str,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Roma, with every day, its maps and the phenomena nearby.

    On a phone, one column, the place and then each day; on a laptop, the
    place, today and tomorrow side by side, the day after tomorrow below the
    place; on 4K, the same with today across two columns, its maps in the
    first; on an iPad zoomed out, as wide, three columns, today in one.
    """
    await setup_integration(hass, mock_config_entry)

    problems = [
        differs(
            f"dashboard-{width}",
            await screenshot(browser, frontend_url, "/lovelace/roma", token, width),
        )
        for width in (PHONE, LAPTOP, UHD)
    ]
    # An iPad Air zoomed out to 75%, its sidebar collapsed: four columns with a
    # mouse, three on its touch screen
    problems.append(
        differs(
            "dashboard-ipad",
            await screenshot(
                browser,
                frontend_url,
                "/lovelace/roma",
                token,
                IPAD_ZOOMED,
                stored={"dockedSidebar": "auto"},
                touch=True,
            ),
        )
    )

    assert not [problem for problem in problems if problem]


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_MUNICIPALITY: "Roma", CONF_DAYS: ["today", "aftertomorrow"]}],
)
async def test_one_station_ipad(
    hass: HomeAssistant,
    frontend_url: str,
    browser: Browser,
    token: str,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Roma without tomorrow, on an iPad Air zoomed out to 75%."""
    await setup_integration(hass, mock_config_entry)

    image = await screenshot(
        browser,
        frontend_url,
        "/lovelace/roma",
        token,
        IPAD_ZOOMED,
        stored={"dockedSidebar": "auto"},
        touch=True,
    )

    assert differs("dashboard-one-station-ipad", image) is None
