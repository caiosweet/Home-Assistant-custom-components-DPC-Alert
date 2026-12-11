"""Tests for the maps the integration draws for a place, and their legends."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import datetime as dt
from http import HTTPStatus
from typing import Any
from unittest.mock import patch
from xml.etree import ElementTree as ET

from aiodpc import (
    BulletinKind,
    CriticalityMap,
    CriticalitySketch,
    DpcLocationError,
    Location,
    MapDrawing,
    MapFrame,
    VigilanceSketch,
)
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.image import ImageEntity
from homeassistant.const import CONF_RADIUS, STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.dpc.bulletins import (
    DpcBulletins,
    DrawnMap,
    MapStyle,
    Place,
    async_get_bulletins,
)
from custom_components.dpc.const import (
    CONF_MAP_FRAME,
    CONF_MAP_HEIGHT,
    CONF_MAP_LEGEND,
    CONF_MAP_LEGEND_ENTITY,
    CONF_MAP_RADIUS,
    CONF_MAP_SOURCE,
    DRAWINGS_KEPT,
    MapSource,
)
from custom_components.dpc.image import DpcDrawnMapImage

from . import LATITUDE, LONGITUDE, UNIQUE_ID, get_entity_id, setup_integration

PLACE = Location(LATITUDE, LONGITUDE)
DRAWN_MAPS = (
    "image.dpc_today_criticality_map",
    "image.dpc_tomorrow_criticality_map",
    "image.dpc_today_vigilance_map",
    "image.dpc_tomorrow_vigilance_map",
    "image.dpc_after_tomorrow_vigilance_map",
)
LEGENDS = tuple(entity_id.replace("_map", "_legend") for entity_id in DRAWN_MAPS)
WITH_LEGENDS = {CONF_MAP_LEGEND_ENTITY: True}
"""The options of a place whose legends are entities too."""
# Drawing as aiodpc does, also once patched
DRAW_CRITICALITY = CriticalitySketch.drawing
# The day of the bulletins of the fixtures, and the next
TODAY = dt.date(2026, 11, 14)
TOMORROW = dt.date(2026, 11, 15)


def image_entity(hass: HomeAssistant, key: str) -> ImageEntity:
    """Return the image entity of a map or a legend, e.g. criticality_map_today."""
    entity_id = get_entity_id(hass, Platform.IMAGE, f"{UNIQUE_ID}-{key}")
    entity = hass.data[Platform.IMAGE].get_entity(entity_id)
    assert isinstance(entity, ImageEntity)
    return entity


async def svg_of(hass: HomeAssistant, key: str) -> str | None:
    """Return the SVG of a map or a legend, e.g. vigilance_map_today."""
    image = await image_entity(hass, key).async_image()
    return image.decode() if image is not None else None


def state_of(hass: HomeAssistant, entity_id: str) -> str:
    """Return the state of an image: when it was drawn, or unavailable."""
    state = hass.states.get(entity_id)
    assert state is not None
    return state.state


async def update(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Update the place, as at its next scan."""
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_drawn_maps_of_the_days(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that each day of each bulletin is drawn for the place, as SVG."""
    with (
        patch.object(
            CriticalitySketch,
            "drawing",
            autospec=True,
            side_effect=CriticalitySketch.drawing,
        ) as criticality,
        patch.object(
            VigilanceSketch,
            "drawing",
            autospec=True,
            side_effect=VigilanceSketch.drawing,
        ) as vigilance,
    ):
        await setup_integration(hass, mock_config_entry)

    # The zone of each bulletin, with the marker of the place
    assert [call.kwargs for call in criticality.call_args_list] == [
        {"location": PLACE, "frame": MapFrame.ZONE}
    ] * 2
    # The radius of the phenomena only if the options choose it
    assert [call.kwargs["radius_km"] for call in vigilance.call_args_list] == [None] * 3
    # The day after tomorrow too, which DPC previews no map of
    for entity_id in DRAWN_MAPS:
        assert state_of(hass, entity_id) == "2026-11-14T14:00:00+00:00"
    state = hass.states.get("image.dpc_today_criticality_map")
    assert state is not None
    # For the map card, which can override them
    assert state.attributes["frame"] == "zone"
    assert state.attributes["legend"] is True
    client = await hass_client()
    response = await client.get(
        "/api/image_proxy/image.dpc_after_tomorrow_vigilance_map"
    )
    assert response.status == HTTPStatus.OK
    assert response.content_type == "image/svg+xml"
    svg = await response.text()
    assert svg.startswith("<svg")
    # With its legend, in the language of Home Assistant
    assert "Precipitation" in svg
    # Drawn once for each bulletin: an update draws nothing again
    with patch.object(CriticalitySketch, "drawing") as drawing:
        await update(hass, mock_config_entry)
    drawing.assert_not_called()
    assert await svg_of(hass, "vigilance_map_aftertomorrow") == svg


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_MAP_FRAME: "region", CONF_MAP_RADIUS: True, CONF_RADIUS: 30}],
)
async def test_drawn_maps_of_the_options(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that the maps show the frame and the radius the options choose."""
    hass.config.language = "it"
    with patch.object(
        VigilanceSketch, "drawing", autospec=True, side_effect=VigilanceSketch.drawing
    ) as vigilance:
        await setup_integration(hass, mock_config_entry)

    assert vigilance.call_args.kwargs == {
        "location": PLACE,
        "frame": MapFrame.REGION,
        "radius_km": 30.0,
    }
    svg = await svg_of(hass, "vigilance_map_today")
    assert svg is not None
    assert "Precipitazioni" in svg


@pytest.mark.parametrize(
    ("entry_options", "height"),
    [
        # As tall as the maps of DPC, 900 pixels, at most
        ({}, 900),
        ({CONF_MAP_HEIGHT: 450}, 450),
    ],
)
async def test_drawn_maps_open_at_the_height_of_the_options(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    height: int,
) -> None:
    """Test that a drawn map is shown no taller than its place chooses."""
    await setup_integration(hass, mock_config_entry)

    svg = await svg_of(hass, "vigilance_map_today")
    assert svg is not None
    root = ET.fromstring(svg)
    width, shown = int(root.get("width", "")), int(root.get("height", ""))
    _, _, pixels_width, pixels_height = map(int, root.get("viewBox", "").split())

    # Its pixels kept, shown at the height chosen or below it
    assert shown == min(height, pixels_height)
    assert width / shown == pytest.approx(pixels_width / pixels_height, abs=0.01)


@pytest.mark.parametrize("entry_options", [{CONF_MAP_LEGEND: False}])
async def test_drawn_maps_without_their_legend(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that the maps leave out their legend when the options choose it."""
    await setup_integration(hass, mock_config_entry)

    svg = await svg_of(hass, "vigilance_map_today")
    assert svg is not None
    assert "Precipitation" not in svg
    state = hass.states.get("image.dpc_today_vigilance_map")
    assert state is not None
    assert state.attributes["legend"] is False


@pytest.mark.parametrize(
    ("options", "place"),
    [
        # A place of this version draws its maps, on the zone of each bulletin
        (
            {},
            Place(
                PLACE,
                50.0,
                MapStyle(
                    source=MapSource.DRAWN,
                    frame=MapFrame.ZONE,
                    legend=True,
                    legend_entity=False,
                    radius=False,
                ),
            ),
        ),
        (
            {
                CONF_MAP_SOURCE: "dpc",
                CONF_MAP_FRAME: "italy",
                CONF_MAP_LEGEND: False,
                CONF_MAP_LEGEND_ENTITY: True,
                CONF_MAP_RADIUS: True,
                CONF_MAP_HEIGHT: 600,
                CONF_RADIUS: 30,
            },
            Place(
                PLACE,
                30.0,
                MapStyle(
                    source=MapSource.DPC,
                    frame=MapFrame.ITALY,
                    legend=False,
                    legend_entity=True,
                    radius=True,
                    height=600,
                ),
            ),
        ),
        # A place without maps has none to draw
        (
            {"image": False, CONF_MAP_SOURCE: "drawn"},
            Place(PLACE, 50.0, MapStyle(source=MapSource.DPC, frame=MapFrame.ZONE)),
        ),
    ],
)
def test_place_of_an_entry(options: dict[str, Any], place: Place) -> None:
    """Test how a place shows its maps, from its options."""
    entry = MockConfigEntry(
        data={"latitude": LATITUDE, "longitude": LONGITUDE}, options=options
    )

    assert Place.of(entry) == place


@pytest.mark.parametrize(
    ("radius", "phenomena_within_km", "radius_km"),
    [(False, 50.0, None), (True, 50.0, 50.0), (True, 0.0, None)],
)
def test_radius_of_the_maps(
    radius: bool, phenomena_within_km: float, radius_km: float | None
) -> None:
    """Test that the maps show the radius of the phenomena when chosen, if any."""
    place = Place(PLACE, phenomena_within_km, MapStyle(radius=radius))

    assert place.radius_km == radius_km


@pytest.mark.parametrize("entry_options", [{"image": False}, {CONF_MAP_SOURCE: "dpc"}])
async def test_bulletins_not_sketched_without_drawn_maps(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that the sketches of the bulletins are kept only to draw maps."""
    with patch.object(CriticalityMap, "sketch") as sketch:
        await setup_integration(hass, mock_config_entry)

    sketch.assert_not_called()
    bulletins = async_get_bulletins(hass)
    assert bulletins.sketch_id(BulletinKind.CRITICALITY) is None
    drawn_map = DrawnMap(BulletinKind.CRITICALITY, TODAY, PLACE, MapFrame.ZONE)
    assert await bulletins.drawing(drawn_map) is None


async def test_drawn_map_of_a_place_outside_its_frame(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that a map that cannot be drawn there is unavailable, not an error."""
    with patch.object(
        VigilanceSketch, "drawing", side_effect=DpcLocationError("not in a region")
    ):
        await setup_integration(hass, mock_config_entry)

    assert state_of(hass, "image.dpc_today_vigilance_map") == STATE_UNAVAILABLE
    assert await svg_of(hass, "vigilance_map_today") is None
    # The criticality maps are drawn
    assert state_of(hass, "image.dpc_today_criticality_map") != STATE_UNAVAILABLE


async def test_drawn_map_of_a_day_not_drawn(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that a day aiodpc draws no map of is unavailable."""
    with patch.object(
        CriticalitySketch,
        "drawing",
        autospec=True,
        side_effect=lambda sketch, day, **kwargs: (
            None if day == TOMORROW else DRAW_CRITICALITY(sketch, day, **kwargs)
        ),
    ):
        await setup_integration(hass, mock_config_entry)

    assert await svg_of(hass, "criticality_map_today") is not None
    assert state_of(hass, "image.dpc_tomorrow_criticality_map") == STATE_UNAVAILABLE


async def test_drawn_maps_change_at_midnight(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that after midnight the map of today is the second day drawn."""
    tomorrow = await svg_of(hass, "criticality_map_tomorrow")

    freezer.move_to("2026-11-15 00:10:00+01:00")
    await update(hass, init_integration)

    assert await svg_of(hass, "criticality_map_today") == tomorrow
    assert state_of(hass, "image.dpc_today_criticality_map") == (
        "2026-11-14T23:10:00+00:00"
    )
    # Until the next bulletins, the last days they cover are the only ones
    for entity_id in (
        "image.dpc_tomorrow_criticality_map",
        "image.dpc_after_tomorrow_vigilance_map",
    ):
        assert state_of(hass, entity_id) == STATE_UNAVAILABLE
    tomorrow_map = image_entity(hass, "criticality_map_tomorrow")
    assert await tomorrow_map.async_image() is None
    # Nor in the frame of a map card
    assert isinstance(tomorrow_map, DpcDrawnMapImage)
    assert await tomorrow_map.async_image_in(MapFrame.ITALY, None) is None


async def test_drawing_of_a_previous_day_is_cancelled(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that a map still being drawn when the day changes is not shown."""
    today = image_entity(hass, "criticality_map_today")
    tomorrow = await svg_of(hass, "criticality_map_tomorrow")
    bulletins = async_get_bulletins(hass)
    drawing = bulletins.drawing
    started, release = asyncio.Event(), asyncio.Event()
    asked: list[dt.date] = []

    async def slow_drawing(drawn_map: DrawnMap) -> MapDrawing | None:
        asked.append(drawn_map.day)
        if drawn_map.day == TODAY:
            started.set()
            await release.wait()
        return await drawing(drawn_map)

    # As a new bulletin would: the map of today is drawn again
    today._drawn = None  # type: ignore[attr-defined]  # what a new bulletin forgets
    with patch.object(bulletins, "drawing", slow_drawing):
        await init_integration.runtime_data.async_refresh()
        await started.wait()
        previous = today._draw  # type: ignore[attr-defined]  # the task drawing it
        freezer.move_to("2026-11-15 00:10:00+01:00")
        await init_integration.runtime_data.async_refresh()
        release.set()
        await hass.async_block_till_done()

    assert previous is not None
    assert previous.cancelled()
    assert asked[0] == TODAY
    assert TOMORROW in asked
    assert await svg_of(hass, "criticality_map_today") == tomorrow


@pytest.mark.parametrize("entry_options", [WITH_LEGENDS])
async def test_legends_of_the_drawn_maps(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that the legend of each drawn map is an entity too, when chosen."""
    await setup_integration(hass, mock_config_entry)

    assert {state.entity_id for state in hass.states.async_all(Platform.IMAGE)} == {
        *DRAWN_MAPS,
        *LEGENDS,
    }
    for entity_id in LEGENDS:
        assert state_of(hass, entity_id) == "2026-11-14T14:00:00+00:00"
    legend = await svg_of(hass, "vigilance_legend_today")
    assert legend is not None
    assert legend.startswith("<svg")
    assert "Precipitation" in legend
    # Only the legend: the map is in its own entity
    map_svg = await svg_of(hass, "vigilance_map_today")
    assert map_svg is not None
    assert len(legend) < len(map_svg)


@pytest.mark.parametrize("entry_options", [WITH_LEGENDS])
async def test_legend_with_nothing_to_list(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that a legend is unavailable when its map shows nothing to list."""
    with patch.object(
        CriticalitySketch,
        "drawing",
        autospec=True,
        side_effect=lambda sketch, day, **kwargs: replace(
            DRAW_CRITICALITY(sketch, day, **kwargs), levels=(), risks=()
        ),
    ):
        await setup_integration(hass, mock_config_entry)

    assert state_of(hass, "image.dpc_today_criticality_legend") == STATE_UNAVAILABLE
    assert await svg_of(hass, "criticality_legend_today") is None
    # The map is drawn
    assert state_of(hass, "image.dpc_today_criticality_map") != STATE_UNAVAILABLE


@pytest.mark.parametrize("entry_options", [WITH_LEGENDS])
async def test_maps_of_another_source_keep_their_entities(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
) -> None:
    """Test that the previews of DPC take the place of the drawn maps.

    The maps keep their entity IDs, and those DPC does not preview go with the
    legends, rather than stay unavailable.
    """
    await setup_integration(hass, mock_config_entry)
    entry = entity_registry.async_get("image.dpc_today_criticality_map")
    assert entry is not None
    assert entry.translation_key == "criticality_drawn_map"

    hass.config_entries.async_update_entry(
        mock_config_entry,
        options={**mock_config_entry.options, CONF_MAP_SOURCE: "dpc"},
    )
    await hass.async_block_till_done()

    images = {
        item.entity_id
        for item in er.async_entries_for_config_entry(
            entity_registry, mock_config_entry.entry_id
        )
        if item.domain == Platform.IMAGE
    }
    assert images == {
        "image.dpc_today_criticality_map",
        "image.dpc_tomorrow_criticality_map",
        "image.dpc_today_vigilance_map",
        "image.dpc_tomorrow_vigilance_map",
    }
    preview = entity_registry.async_get("image.dpc_today_criticality_map")
    assert preview is not None
    assert preview.id == entry.id
    assert preview.translation_key == "criticality_map"
    state = hass.states.get("image.dpc_today_criticality_map")
    assert state is not None
    assert "image_url" in state.attributes
    assert "frame" not in state.attributes


async def test_drawings_are_shared(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Test that a map asked for while it is drawn is drawn once."""
    bulletins = async_get_bulletins(hass)
    drawn_map = DrawnMap(BulletinKind.CRITICALITY, TODAY, PLACE, MapFrame.ITALY)
    started, release = asyncio.Event(), asyncio.Event()
    drawing = CriticalitySketch.drawing

    def slow_drawing(sketch: CriticalitySketch, *args: Any, **kwargs: Any) -> Any:
        hass.loop.call_soon_threadsafe(started.set)
        asyncio.run_coroutine_threadsafe(release.wait(), hass.loop).result()
        return drawing(sketch, *args, **kwargs)

    with patch.object(
        CriticalitySketch, "drawing", autospec=True, side_effect=slow_drawing
    ) as patched:
        first = hass.async_create_task(bulletins.drawing(drawn_map))
        await started.wait()
        second = hass.async_create_task(bulletins.drawing(drawn_map))
        await asyncio.sleep(0)
        # The first that asked for it goes: the other still gets it
        first.cancel()
        release.set()
        result = await second
        # Then kept
        assert await bulletins.drawing(drawn_map) is result

    assert patched.call_count == 1
    assert isinstance(result, MapDrawing)
    assert first.cancelled()


async def test_drawings_kept(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Test that only the latest maps drawn are kept, the oldest forgotten first."""
    bulletins = async_get_bulletins(hass)
    places = [
        DrawnMap(
            BulletinKind.CRITICALITY,
            TODAY,
            Location(LATITUDE, LONGITUDE + number / 1000),
            MapFrame.ITALY,
        )
        for number in range(DRAWINGS_KEPT + 1)
    ]
    with patch.object(
        CriticalitySketch,
        "drawing",
        autospec=True,
        side_effect=CriticalitySketch.drawing,
    ) as drawing:
        for drawn_map in places:
            await bulletins.drawing(drawn_map)
        # The latest is kept, the first was forgotten
        await bulletins.drawing(places[-1])
        assert drawing.call_count == DRAWINGS_KEPT + 1
        await bulletins.drawing(places[0])
        assert drawing.call_count == DRAWINGS_KEPT + 2


async def test_drawing_that_fails_is_not_kept(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Test that a map that fails to draw raises, and is drawn again when asked."""
    bulletins = async_get_bulletins(hass)
    drawn_map = DrawnMap(BulletinKind.VIGILANCE, TODAY, PLACE, MapFrame.ITALY, 30.0)

    with (
        patch.object(VigilanceSketch, "drawing", side_effect=ValueError("radius")),
        pytest.raises(ValueError, match="radius"),
    ):
        await bulletins.drawing(drawn_map)

    assert isinstance(await bulletins.drawing(drawn_map), MapDrawing)


async def test_bulletins_are_shared(hass: HomeAssistant) -> None:
    """Test that the places share the bulletins, and their drawings."""
    assert async_get_bulletins(hass) is async_get_bulletins(hass)
    assert isinstance(async_get_bulletins(hass), DpcBulletins)
