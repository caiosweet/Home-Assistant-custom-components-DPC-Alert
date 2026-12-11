"""Tests for the DPC Alert dashboard and card, served to the frontend."""

from __future__ import annotations

from http import HTTPStatus
from unittest.mock import call, patch

from aiodpc import Language, MapFrame
from homeassistant.components.image.const import DATA_COMPONENT
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.dpc.bulletins import DpcBulletins
from custom_components.dpc.const import (
    CONF_MAP_LEGEND,
    CONF_MAP_SOURCE,
    DRAWN_MAP_URL,
    FRONTEND_URL,
    VERSION,
)
from custom_components.dpc.image import DpcDrawnMapImage

from . import setup_integration

ADD_EXTRA_JS_URL = "custom_components.dpc.dashboard.frontend.add_extra_js_url"


async def test_dashboard_is_offered_with_the_frontend(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that the strategy and the card are served, and loaded by the frontend."""
    assert await async_setup_component(hass, "http", {})
    # The frontend itself needs its package, absent from the tests
    hass.config.components.add("frontend")

    with patch(ADD_EXTRA_JS_URL) as add_extra_js_url:
        await setup_integration(hass, mock_config_entry)

    # The version in the path makes the browsers load them again after an update
    assert FRONTEND_URL == f"/dpc/frontend/{VERSION}"
    assert add_extra_js_url.call_args_list == [
        call(hass, f"{FRONTEND_URL}/dpc-dashboard.js"),
        call(hass, f"{FRONTEND_URL}/dpc-card.js"),
    ]
    client = await hass_client()
    response = await client.get(f"{FRONTEND_URL}/dpc-dashboard.js")
    assert response.status == HTTPStatus.OK
    # Listed in the Add dashboard dialog
    assert "window).customStrategies" in await response.text()
    response = await client.get(f"{FRONTEND_URL}/dpc-card.js")
    assert response.status == HTTPStatus.OK
    # Listed in the card picker, importing the strategy with the same version
    text = await response.text()
    assert "window).customCards" in text
    assert 'from "./dpc-dashboard.js"' in text


async def offer_the_frontend(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up a place with the frontend, which the views are served with."""
    assert await async_setup_component(hass, "http", {})
    hass.config.components.add("frontend")
    with patch(ADD_EXTRA_JS_URL):
        await setup_integration(hass, entry)


def drawn_map_entity(hass: HomeAssistant, entity_id: str) -> DpcDrawnMapImage:
    """Return the entity of a drawn map."""
    entity = hass.data[DATA_COMPONENT].get_entity(entity_id)
    assert isinstance(entity, DpcDrawnMapImage)
    return entity


TODAY_MAP = "image.dpc_today_criticality_map"


async def test_drawn_map_of_the_card(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that the map card has a drawn map in its frame, with its legend."""
    await offer_the_frontend(hass, mock_config_entry)
    entity = drawn_map_entity(hass, TODAY_MAP)
    client = await hass_client()

    # As the place draws it: its zone, with the legend in English
    response = await client.get(f"{DRAWN_MAP_URL}/{TODAY_MAP}")
    assert response.status == HTTPStatus.OK
    assert response.content_type == "image/svg+xml"
    # It shows where the place is, and changes with the bulletins
    assert response.headers["Cache-Control"] == "private, no-cache"
    assert await response.read() == await entity.async_image()

    # Italy, without the legend
    response = await client.get(
        f"{DRAWN_MAP_URL}/{TODAY_MAP}", params={"frame": "italy", "legend": "0"}
    )
    assert await response.read() == await entity.async_image_in(MapFrame.ITALY, None)
    # The legend in the language of the user; English in another
    for language, legend in (("it", Language.ITALIAN), ("ja", Language.ENGLISH)):
        response = await client.get(
            f"{DRAWN_MAP_URL}/{TODAY_MAP}", params={"language": language}
        )
        assert await response.read() == await entity.async_image_in(
            MapFrame.ZONE, legend
        )
    response = await client.get(
        f"{DRAWN_MAP_URL}/{TODAY_MAP}", params={"frame": "world"}
    )
    assert response.status == HTTPStatus.BAD_REQUEST


@pytest.mark.parametrize("entry_options", [{CONF_MAP_LEGEND: False}])
async def test_drawn_map_of_the_card_as_the_place(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that the card shows the map without the legend the place leaves out."""
    await offer_the_frontend(hass, mock_config_entry)
    entity = drawn_map_entity(hass, TODAY_MAP)
    client = await hass_client()

    response = await client.get(f"{DRAWN_MAP_URL}/{TODAY_MAP}")

    assert await response.read() == await entity.async_image_in(MapFrame.ZONE, None)


async def test_drawn_map_of_the_card_with_its_token(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    """Test that the browser loads the map as a picture, with the token of its entity."""
    await offer_the_frontend(hass, mock_config_entry)
    entity = drawn_map_entity(hass, TODAY_MAP)
    client = await hass_client_no_auth()

    response = await client.get(
        f"{DRAWN_MAP_URL}/{TODAY_MAP}", params={"token": entity.access_tokens[-1]}
    )
    assert response.status == HTTPStatus.OK

    # A token that expired: not a failed login
    response = await client.get(
        f"{DRAWN_MAP_URL}/{TODAY_MAP}", params={"token": "expired"}
    )
    assert response.status == HTTPStatus.FORBIDDEN
    # Wrong credentials are
    response = await client.get(
        f"{DRAWN_MAP_URL}/{TODAY_MAP}", headers={"Authorization": "Bearer wrong"}
    )
    assert response.status == HTTPStatus.UNAUTHORIZED
    # Nor does it tell which entities exist
    response = await client.get(f"{DRAWN_MAP_URL}/image.other")
    assert response.status == HTTPStatus.UNAUTHORIZED


@pytest.mark.parametrize("entry_options", [{CONF_MAP_SOURCE: "dpc"}])
async def test_no_drawn_map_of_a_preview(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that only the maps a place draws are drawn again for the card."""
    await offer_the_frontend(hass, mock_config_entry)
    client = await hass_client()

    for entity_id in (TODAY_MAP, "image.other"):
        response = await client.get(f"{DRAWN_MAP_URL}/{entity_id}")
        assert response.status == HTTPStatus.NOT_FOUND


async def test_no_drawn_map_of_a_day_not_covered(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that a map that cannot be drawn is not found."""
    await offer_the_frontend(hass, mock_config_entry)
    client = await hass_client()

    with patch.object(DpcBulletins, "drawing", return_value=None):
        response = await client.get(
            f"{DRAWN_MAP_URL}/{TODAY_MAP}", params={"frame": "italy"}
        )

    assert response.status == HTTPStatus.NOT_FOUND


async def test_no_dashboard_without_the_frontend(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that nothing is served when the frontend does not run."""
    assert await async_setup_component(hass, "http", {})

    with patch(ADD_EXTRA_JS_URL) as add_extra_js_url:
        await setup_integration(hass, mock_config_entry)

    add_extra_js_url.assert_not_called()
    client = await hass_client()
    response = await client.get(f"{FRONTEND_URL}/dpc-dashboard.js")
    assert response.status == HTTPStatus.NOT_FOUND
