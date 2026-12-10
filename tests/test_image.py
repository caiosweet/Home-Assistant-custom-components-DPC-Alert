"""Tests for the maps of the DPC bulletins."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from http import HTTPStatus
from unittest.mock import patch

from aiodpc import (
    BulletinKind,
    CriticalityMap,
    DpcConnectionError,
    DpcLocationError,
    Language,
    Location,
    MapFrame,
    VigilanceMap,
)
from aiodpc.urls import criticality_preview_url, vigilance_preview_url
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.image import ImageEntity
from homeassistant.const import CONF_RADIUS, STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.dpc.bulletins import Place, async_get_bulletins
from custom_components.dpc.const import (
    CONF_DAYS,
    CONF_MAP_FRAME,
    CONF_MAP_RADIUS,
    LATEST_ID_CHECK_INTERVAL,
    PREVIEWS_KEPT,
)

from . import (
    BLANK_MAP,
    CRIT_ID,
    LATITUDE,
    LONGITUDE,
    MAP,
    UNIQUE_ID,
    VIGI_ID,
    get_entity_id,
    mock_dpc_responses,
    setup_integration,
)

TODAY_MAP = criticality_preview_url(CRIT_ID, 0)
# Past the minute during which the places share a check of a blank map
LATER = timedelta(seconds=LATEST_ID_CHECK_INTERVAL + 1)


def map_entity(hass: HomeAssistant, key: str) -> ImageEntity:
    """Return the image entity of a map, e.g. criticality_map_today."""
    entity_id = get_entity_id(hass, Platform.IMAGE, f"{UNIQUE_ID}-{key}")
    entity = hass.data[Platform.IMAGE].get_entity(entity_id)
    assert isinstance(entity, ImageEntity)
    return entity


def map_state(
    hass: HomeAssistant, entity_id: str = "image.dpc_today_criticality_map"
) -> str:
    """Return the state of a map: when it was downloaded, or unavailable."""
    state = hass.states.get(entity_id)
    assert state is not None
    return state.state


def map_requests(aioclient_mock: AiohttpClientMocker, url: str = TODAY_MAP) -> int:
    """Return how many times a map was downloaded."""
    return sum(
        str(requested) == url for _, requested, _, _ in aioclient_mock.mock_calls
    )


def serve_map(aioclient_mock: AiohttpClientMocker, image: bytes | None) -> None:
    """Serve the bulletins with the map of today, or without it (not found)."""
    aioclient_mock.clear_requests()
    if image is None:
        aioclient_mock.get(TODAY_MAP, status=HTTPStatus.NOT_FOUND)
    else:
        aioclient_mock.get(TODAY_MAP, content=image)
    mock_dpc_responses(aioclient_mock)


async def update(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Update the place, as at its next scan."""
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


@pytest.mark.usefixtures("init_integration")
async def test_maps_of_the_days(hass: HomeAssistant) -> None:
    """Test that each map points to the preview of its bulletin and day."""
    assert {
        key: map_entity(hass, key).image_url
        for key in (
            "criticality_map_today",
            "criticality_map_tomorrow",
            "vigilance_map_today",
            "vigilance_map_tomorrow",
        )
    } == {
        "criticality_map_today": criticality_preview_url(CRIT_ID, 0),
        "criticality_map_tomorrow": criticality_preview_url(CRIT_ID, 1),
        "vigilance_map_today": vigilance_preview_url(VIGI_ID, 0),
        "vigilance_map_tomorrow": vigilance_preview_url(VIGI_ID, 1),
    }
    today = hass.states.get("image.dpc_today_criticality_map")
    assert today is not None
    # The state is when the map shown was downloaded: at the setup
    assert today.state == "2026-11-14T14:00:00+00:00"
    # The map at DPC, for cards that link to it
    assert today.attributes["image_url"] == criticality_preview_url(CRIT_ID, 0)


async def test_map_is_downloaded_once(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    # Requested after init_integration, so its access token is issued after the
    # clock is moved to the frozen time and does not expire
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that Home Assistant serves the map downloaded from DPC, kept."""
    client = await hass_client()

    for _ in range(2):
        response = await client.get("/api/image_proxy/image.dpc_today_criticality_map")
        assert response.status == HTTPStatus.OK
        assert response.content_type == "image/png"
        assert await response.read() == MAP
    await update(hass, init_integration)

    # Downloaded at the setup, and kept until it changes
    assert map_requests(mock_dpc) == 1


async def test_blank_map_is_unavailable_until_dpc_replaces_it(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that a map DPC published blank is not shown, and checked again."""
    freezer.move_to("2026-11-14 15:00:00+01:00")
    serve_map(aioclient_mock, BLANK_MAP)
    await setup_integration(hass, mock_config_entry)

    assert map_state(hass) == STATE_UNAVAILABLE
    assert await map_entity(hass, "criticality_map_today").async_image() is None
    # The other maps are shown
    assert map_state(hass, "image.dpc_tomorrow_criticality_map") != STATE_UNAVAILABLE

    # Within the minute, the places share the check: not downloaded again
    await update(hass, mock_config_entry)
    assert map_requests(aioclient_mock) == 1

    # DPC replaces it at the same address
    serve_map(aioclient_mock, MAP)
    freezer.tick(LATER)
    await update(hass, mock_config_entry)

    assert map_state(hass) == "2026-11-14T14:01:01+00:00"
    assert await map_entity(hass, "criticality_map_today").async_image() == MAP


async def test_map_that_cannot_be_downloaded(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that a map that cannot be downloaded is not shown, and tried again."""
    freezer.move_to("2026-11-14 15:00:00+01:00")
    serve_map(aioclient_mock, None)
    await setup_integration(hass, mock_config_entry)

    assert map_state(hass) == STATE_UNAVAILABLE

    serve_map(aioclient_mock, MAP)
    await update(hass, mock_config_entry)

    assert map_state(hass) != STATE_UNAVAILABLE


async def test_map_changes_at_midnight(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that after midnight the map of today is the second day of the bulletin."""
    today = map_entity(hass, "criticality_map_today")

    freezer.move_to("2026-11-15 00:10:00+01:00")
    await update(hass, init_integration)

    assert today.image_url == criticality_preview_url(CRIT_ID, 1)
    assert await today.async_image() == MAP
    assert map_state(hass) == "2026-11-14T23:10:00+00:00"
    # Until the next bulletin there is no map of tomorrow: unavailable, without
    # the access token the frontend would request a broken image with
    assert map_entity(hass, "criticality_map_tomorrow").image_url is None
    tomorrow = hass.states.get("image.dpc_tomorrow_criticality_map")
    assert tomorrow is not None
    assert tomorrow.state == STATE_UNAVAILABLE
    assert "access_token" not in tomorrow.attributes
    assert "image_url" not in tomorrow.attributes


async def test_download_of_a_previous_map_is_cancelled(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that a map still being downloaded when the day changes is not shown."""
    today = map_entity(hass, "criticality_map_today")
    started, release = asyncio.Event(), asyncio.Event()
    downloads: list[str] = []

    async def slow_preview(url: str) -> bytes:
        downloads.append(url)
        started.set()
        await release.wait()
        return MAP

    # As a blank map: downloaded again at the next update
    today._cached_image = None
    with patch.object(async_get_bulletins(hass), "preview", slow_preview):
        await init_integration.runtime_data.async_refresh()
        await started.wait()
        previous = today._download
        # An update while it is downloaded does not download it again
        await init_integration.runtime_data.async_refresh()
        assert downloads == [TODAY_MAP]

        freezer.move_to("2026-11-15 00:10:00+01:00")
        await init_integration.runtime_data.async_refresh()
        release.set()
        await hass.async_block_till_done()

    assert previous is not None
    assert previous.cancelled()
    # The map of the new day was downloaded instead
    criticality = [url for url in downloads if url.startswith(TODAY_MAP[:-8])]
    assert criticality == [
        criticality_preview_url(CRIT_ID, 0),
        criticality_preview_url(CRIT_ID, 1),
    ]
    assert await today.async_image() == MAP
    assert map_state(hass) == "2026-11-14T23:10:00+00:00"


@pytest.mark.usefixtures("init_integration")
async def test_maps_kept(
    hass: HomeAssistant,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that only the latest maps are kept, the oldest forgotten first."""
    bulletins = async_get_bulletins(hass)
    # Other addresses, rather than a query the mock would not tell apart
    others = [
        TODAY_MAP.replace("oggi", f"other{number}") for number in range(PREVIEWS_KEPT)
    ]
    for url in others:
        mock_dpc.get(url, content=MAP)
    for url in others:
        assert await bulletins.preview(url) == MAP

    # The map of today was the oldest: downloaded again
    assert await bulletins.preview(TODAY_MAP) == MAP
    assert map_requests(mock_dpc) == 2
    # The others are kept
    assert await bulletins.preview(others[-1]) == MAP
    assert map_requests(mock_dpc, others[-1]) == 1


@pytest.mark.usefixtures("init_integration")
async def test_preview_raises_when_dpc_is_unreachable(
    hass: HomeAssistant, mock_dpc: AiohttpClientMocker
) -> None:
    """Test that a map that cannot be downloaded raises DpcConnectionError."""
    url = TODAY_MAP.replace("oggi", "gone")
    mock_dpc.get(url, status=HTTPStatus.NOT_FOUND)

    with pytest.raises(DpcConnectionError):
        await async_get_bulletins(hass).preview(url)


@pytest.mark.parametrize("entry_options", [{CONF_DAYS: ["tomorrow"]}])
@pytest.mark.usefixtures("init_integration")
async def test_maps_of_the_days_of_the_place(hass: HomeAssistant) -> None:
    """Test that only the days the place shows have maps."""
    assert {state.entity_id for state in hass.states.async_all(Platform.IMAGE)} == {
        "image.dpc_tomorrow_criticality_map",
        "image.dpc_tomorrow_vigilance_map",
        "image.dpc_tomorrow_criticality_drawn_map",
        "image.dpc_tomorrow_vigilance_drawn_map",
    }


DRAWN_MAPS = (
    "image.dpc_today_criticality_drawn_map",
    "image.dpc_tomorrow_criticality_drawn_map",
    "image.dpc_today_vigilance_drawn_map",
    "image.dpc_tomorrow_vigilance_drawn_map",
    "image.dpc_after_tomorrow_vigilance_drawn_map",
)
PLACE = Location(LATITUDE, LONGITUDE)


async def drawn_map(hass: HomeAssistant, key: str) -> str | None:
    """Return the drawn map of an entity, e.g. vigilance_drawn_map_today."""
    image = await map_entity(hass, key).async_image()
    return image.decode() if image is not None else None


async def test_drawn_maps_of_the_days(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that each day of each bulletin is drawn for the place, as SVG."""
    with (
        patch.object(
            CriticalityMap, "draw", autospec=True, side_effect=CriticalityMap.draw
        ) as draw_criticality,
        patch.object(
            VigilanceMap, "draw", autospec=True, side_effect=VigilanceMap.draw
        ) as draw_vigilance,
    ):
        await setup_integration(hass, mock_config_entry)

    # Its region, with its marker and a legend in the language of Home Assistant
    assert [call.kwargs for call in draw_criticality.call_args_list] == [
        {"location": PLACE, "frame": MapFrame.REGION, "legend": Language.ENGLISH}
    ] * 2
    # The radius of the phenomena only if the options choose it
    assert [call.kwargs["radius_km"] for call in draw_vigilance.call_args_list] == [
        None
    ] * 3
    # The day after tomorrow too, which DPC publishes no map of
    for entity_id in DRAWN_MAPS:
        assert map_state(hass, entity_id) == "2026-11-14T14:00:00+00:00"
    client = await hass_client()
    response = await client.get(
        "/api/image_proxy/image.dpc_after_tomorrow_vigilance_drawn_map"
    )
    assert response.status == HTTPStatus.OK
    assert response.content_type == "image/svg+xml"
    svg = await response.text()
    assert svg.startswith("<svg")
    assert "Precipitation" in svg
    # Drawn once for each bulletin: an update draws nothing again
    with patch.object(CriticalityMap, "draw") as draw:
        await update(hass, mock_config_entry)
    draw.assert_not_called()
    assert await drawn_map(hass, "vigilance_drawn_map_aftertomorrow") == svg


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_MAP_FRAME: "zone", CONF_MAP_RADIUS: True, CONF_RADIUS: 30}],
)
async def test_drawn_maps_of_the_options(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that the maps show the area and the radius the options choose."""
    hass.config.language = "it"
    with patch.object(
        VigilanceMap, "draw", autospec=True, side_effect=VigilanceMap.draw
    ) as draw_vigilance:
        await setup_integration(hass, mock_config_entry)

    assert draw_vigilance.call_args.kwargs == {
        "location": PLACE,
        "frame": MapFrame.ZONE,
        "radius_km": 30.0,
        "legend": Language.ITALIAN,
    }
    svg = await drawn_map(hass, "vigilance_drawn_map_today")
    assert svg is not None
    assert "Precipitazioni" in svg


@pytest.mark.parametrize(
    ("options", "language", "place"),
    [
        (
            {},
            "pt-BR",
            Place(
                PLACE,
                50.0,
                draws_maps=True,
                map_frame=MapFrame.REGION,
                map_radius=False,
                language=Language.BRAZILIAN_PORTUGUESE,
            ),
        ),
        # A language aiodpc does not speak: the legends in English
        (
            {"image": False, CONF_MAP_FRAME: "italy", CONF_MAP_RADIUS: True},
            "ja",
            Place(
                PLACE,
                50.0,
                draws_maps=False,
                map_frame=MapFrame.ITALY,
                map_radius=True,
                language=Language.ENGLISH,
            ),
        ),
    ],
)
def test_place_of_an_entry(
    options: dict[str, object], language: str, place: Place
) -> None:
    """Test how a place draws its maps, from its options."""
    entry = MockConfigEntry(
        data={"latitude": LATITUDE, "longitude": LONGITUDE}, options=options
    )

    assert Place.of(entry, language) == place


@pytest.mark.parametrize(
    ("map_radius", "phenomena_within_km", "radius_km"),
    [(False, 50.0, None), (True, 50.0, 50.0), (True, 0.0, None)],
)
def test_radius_of_the_maps(
    map_radius: bool, phenomena_within_km: float, radius_km: float | None
) -> None:
    """Test that the maps show the radius of the phenomena when chosen, if any."""
    place = Place(PLACE, phenomena_within_km, map_radius=map_radius)

    assert place.radius_km == radius_km


@pytest.mark.parametrize("entry_options", [{"image": False}])
async def test_maps_not_drawn_without_maps(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that a place that shows no maps has none drawn."""
    with patch.object(CriticalityMap, "draw") as draw:
        await setup_integration(hass, mock_config_entry)

    draw.assert_not_called()
    assert hass.states.async_all(Platform.IMAGE) == []


async def test_drawn_map_of_a_place_outside_its_area(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that a map that cannot be drawn there is unavailable, not an error."""
    with patch.object(
        VigilanceMap, "draw", side_effect=DpcLocationError("not in a region")
    ):
        await setup_integration(hass, mock_config_entry)

    assert map_state(hass, "image.dpc_today_vigilance_drawn_map") == STATE_UNAVAILABLE
    assert await drawn_map(hass, "vigilance_drawn_map_today") is None
    # The criticality maps are drawn
    assert map_state(hass, "image.dpc_today_criticality_drawn_map") != (
        STATE_UNAVAILABLE
    )


async def test_drawn_map_of_a_day_not_drawn(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that a day aiodpc draws no map of is unavailable."""
    with patch.object(
        CriticalityMap,
        "draw",
        autospec=True,
        side_effect=lambda bulletin_map, day, **kwargs: (
            None if day.day == 15 else "<svg/>"
        ),
    ):
        await setup_integration(hass, mock_config_entry)

    assert await drawn_map(hass, "criticality_drawn_map_today") == "<svg/>"
    assert map_state(hass, "image.dpc_tomorrow_criticality_drawn_map") == (
        STATE_UNAVAILABLE
    )


async def test_drawn_maps_change_at_midnight(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that after midnight the map of today is the second day drawn."""
    tomorrow = await drawn_map(hass, "criticality_drawn_map_tomorrow")

    freezer.move_to("2026-11-15 00:10:00+01:00")
    await update(hass, init_integration)

    assert await drawn_map(hass, "criticality_drawn_map_today") == tomorrow
    assert map_state(hass, "image.dpc_today_criticality_drawn_map") == (
        "2026-11-14T23:10:00+00:00"
    )
    # Until the next bulletins, the last days they cover are the only ones
    for entity_id in (
        "image.dpc_tomorrow_criticality_drawn_map",
        "image.dpc_after_tomorrow_vigilance_drawn_map",
    ):
        assert map_state(hass, entity_id) == STATE_UNAVAILABLE


async def test_drawn_maps_forgotten_with_the_place(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Test that the maps drawn for a place are dropped when it is unloaded."""
    bulletins = async_get_bulletins(hass)
    today = init_integration.runtime_data.data.vigilance_days
    day = next(iter(today.values())).date

    assert await hass.config_entries.async_unload(init_integration.entry_id)

    assert (
        bulletins.drawn_map(BulletinKind.VIGILANCE, init_integration.entry_id, day)
        is None
    )
