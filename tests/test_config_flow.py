"""Tests for the DPC config flow and options flow."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

from aiodpc import (
    CRITICALITY_PAGE_URL,
    AlertZone,
    DpcConnectionError,
    DpcLocationError,
)
import aiohttp
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import (
    CONF_LATITUDE,
    CONF_LOCATION,
    CONF_LONGITUDE,
    CONF_NAME,
    CONF_RADIUS,
    CONF_SCAN_INTERVAL,
    CONF_ZONE,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult, FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.dpc.config_flow import CONF_ENTITIES
from custom_components.dpc.const import (
    CONF_DAYS,
    CONF_MAP_FRAME,
    CONF_MAP_HEIGHT,
    CONF_MAP_LEGEND,
    CONF_MAP_LEGEND_ENTITY,
    CONF_MAP_RADIUS,
    CONF_MAP_SOURCE,
    CONF_MUNICIPALITY,
    CONF_WARNING_LEVEL,
    DOMAIN,
    MapSource,
    shows_entities,
)

from . import LATITUDE, LONGITUDE, PUBLICATION_DAY, UNIQUE_ID, mock_dpc_responses

MAP_INPUT = {CONF_LOCATION: {CONF_LATITUDE: LATITUDE, CONF_LONGITUDE: LONGITUDE}}
BOLZANO = (46.49, 11.33)
ROME_ZONE = AlertZone("Bacini di Roma", ("Roma", "Fiumicino", "Tivoli"))
BOLZANO_ZONE = AlertZone(
    "Provincia Autonoma di Bolzano", ("Bolzano/Bozen", "Merano/Meran")
)
# A place is named after its alert zone
PLACE = {
    CONF_NAME: "Bacini di Roma",
    CONF_LATITUDE: LATITUDE,
    CONF_LONGITUDE: LONGITUDE,
}
GET_ALERT_ZONE = "custom_components.dpc.config_flow.DpcClient.get_alert_zone"
# What a new place shows and alerts, when the steps keep their defaults: every
# kind of entity but the phenomena
ALL_ENTITIES = ["binary_sensor", "geo_location", "image", "sensor"]
NEW_PLACE_ENTITIES = ["binary_sensor", "image", "sensor"]
NEW_PLACE_OPTIONS = {
    CONF_DAYS: ["today"],
    "binary_sensor": True,
    "sensor": True,
    "image": True,
    "geo_location": False,
    # Drawn, on the zone of each bulletin, with their legend
    CONF_MAP_SOURCE: "drawn",
    CONF_MAP_FRAME: "zone",
    CONF_MAP_LEGEND: True,
    CONF_MAP_LEGEND_ENTITY: False,
    CONF_MAP_RADIUS: False,
    # As tall as the maps of DPC when opened
    CONF_MAP_HEIGHT: 900,
    CONF_WARNING_LEVEL: 2,
    CONF_RADIUS: 50.0,
    CONF_SCAN_INTERVAL: 30,
}

pytestmark = pytest.mark.usefixtures("mock_setup_entry")


def schema_key(result: FlowResult, field: str) -> Any:
    """Return the key of a field of a form, e.g. to know if it is required."""
    return next(key for key in result["data_schema"].schema if key == field)


def selector_config(result: FlowResult, field: str) -> dict[str, Any]:
    """Return the selector configuration of a field of a form."""
    return result["data_schema"].schema[schema_key(result, field)].config


def is_required(result: FlowResult, field: str) -> bool:
    """Return whether a field of a form is required."""
    return type(schema_key(result, field)).__name__ == "Required"


async def start(hass: HomeAssistant, menu_option: str) -> FlowResult:
    """Start a user flow and choose an option of its menu."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["map", "zone"]
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": menu_option}
    )


def map_input(latitude: float, longitude: float) -> dict[str, Any]:
    """Return the input of the map step for a place."""
    return {CONF_LOCATION: {CONF_LATITUDE: latitude, CONF_LONGITUDE: longitude}}


def place_entry(
    zone: str, latitude: float, longitude: float, municipality: str
) -> MockConfigEntry:
    """Return the config entry of a place, named after its alert zone."""
    return MockConfigEntry(
        domain=DOMAIN,
        version=2,
        title=zone,
        data={CONF_NAME: zone, CONF_LATITUDE: latitude, CONF_LONGITUDE: longitude},
        options={CONF_MUNICIPALITY: municipality},
    )


async def with_defaults(flow: Any, result: FlowResult) -> FlowResult:
    """Go through the steps of what to show, of the maps and of the alerts,
    keeping their defaults."""
    assert result["step_id"] == "display"
    result = await flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "maps"
    result = await flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "alerts"
    return await flow.async_configure(result["flow_id"], {})


async def to_municipality(
    hass: HomeAssistant,
    alert_zone: AlertZone = ROME_ZONE,
    at: tuple[float, float] = (LATITUDE, LONGITUDE),
) -> FlowResult:
    """Pick the place on the map, up to the choice of its municipality."""
    result = await start(hass, "map")
    with patch(GET_ALERT_ZONE, return_value=alert_zone):
        return await hass.config_entries.flow.async_configure(
            result["flow_id"], map_input(*at)
        )


async def test_map_flow(hass: HomeAssistant, mock_setup_entry: AsyncMock) -> None:
    """Test a place picked on the map, named after its alert zone."""
    result = await start(hass, "map")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "map"
    assert [str(key) for key in result["data_schema"].schema] == [CONF_LOCATION]

    with patch(GET_ALERT_ZONE, return_value=ROME_ZONE):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], MAP_INPUT
        )

    assert result["step_id"] == "municipality"
    assert result["last_step"] is False
    assert result["description_placeholders"] == {"zone": "Bacini di Roma"}
    assert is_required(result, CONF_MUNICIPALITY)
    assert selector_config(result, CONF_MUNICIPALITY)["options"] == [
        "Fiumicino",
        "Roma",
        "Tivoli",
    ]

    # Typed in the search: saved as DPC lists it
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: " roma "}
    )

    # What to show: today and every kind of entity but the phenomena
    assert result["step_id"] == "display"
    assert result["last_step"] is False
    assert schema_key(result, CONF_DAYS).default() == ["today"]
    assert schema_key(result, CONF_ENTITIES).default() == NEW_PLACE_ENTITIES
    assert selector_config(result, CONF_ENTITIES) == {
        "options": ALL_ENTITIES,
        "multiple": True,
        "translation_key": "entities",
        "mode": "list",
        "custom_value": False,
        "sort": False,
    }
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DAYS: ["today"], CONF_ENTITIES: NEW_PLACE_ENTITIES}
    )

    # The maps: drawn for the place, on the zone of each bulletin, with their legend
    assert result["step_id"] == "maps"
    assert result["last_step"] is False
    assert selector_config(result, CONF_MAP_SOURCE) == {
        "options": ["dpc", "drawn"],
        "multiple": False,
        "translation_key": "map_source",
        "mode": "list",
        "custom_value": False,
        "sort": False,
    }
    assert selector_config(result, CONF_MAP_FRAME) == {
        "options": ["italy", "zone", "province", "region"],
        "multiple": False,
        "translation_key": "map_frame",
        "mode": "dropdown",
        "custom_value": False,
        "sort": False,
    }
    assert {
        field: schema_key(result, field).default()
        for field in (
            CONF_MAP_SOURCE,
            CONF_MAP_FRAME,
            CONF_MAP_LEGEND,
            CONF_MAP_LEGEND_ENTITY,
            CONF_MAP_RADIUS,
            CONF_MAP_HEIGHT,
        )
    } == {
        CONF_MAP_SOURCE: "drawn",
        CONF_MAP_FRAME: "zone",
        CONF_MAP_LEGEND: True,
        CONF_MAP_LEGEND_ENTITY: False,
        CONF_MAP_RADIUS: False,
        CONF_MAP_HEIGHT: 900,
    }
    # In pixels, from a phone to a 4K screen
    assert selector_config(result, CONF_MAP_HEIGHT) == {
        "min": 300,
        "max": 2000,
        "step": 10,
        "unit_of_measurement": "px",
        "mode": "box",
    }
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    # The alerts, the last step: the warning level among the alerts, named as
    # they are
    assert result["step_id"] == "alerts"
    assert result["last_step"] is True
    assert selector_config(result, CONF_WARNING_LEVEL) == {
        "options": ["2", "3", "4"],
        "multiple": False,
        "translation_key": "warning_level",
        "mode": "dropdown",
        "custom_value": False,
        "sort": False,
    }
    assert schema_key(result, CONF_WARNING_LEVEL).default() == "2"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Bacini di Roma"
    assert result["data"] == PLACE
    # A new place shows today; the options add the other days
    assert result["options"] == {CONF_MUNICIPALITY: "Roma", **NEW_PLACE_OPTIONS}
    assert result["result"].unique_id == UNIQUE_ID
    assert (result["result"].version, result["result"].minor_version) == (2, 3)
    assert len(mock_setup_entry.mock_calls) == 1


async def test_map_flow_starts_at_home(hass: HomeAssistant) -> None:
    """Test that the map starts at the home of Home Assistant."""
    result = await start(hass, "map")

    assert schema_key(result, CONF_LOCATION).description["suggested_value"] == {
        CONF_LATITUDE: hass.config.latitude,
        CONF_LONGITUDE: hass.config.longitude,
    }


async def test_zone_flow(hass: HomeAssistant) -> None:
    """Test a place taken from a zone."""
    hass.states.async_set(
        "zone.home",
        "0",
        {"latitude": LATITUDE, "longitude": LONGITUDE, "friendly_name": "Casa"},
    )
    result = await start(hass, "zone")
    assert result["step_id"] == "zone"
    assert [str(key) for key in result["data_schema"].schema] == [CONF_ZONE]

    with patch(GET_ALERT_ZONE, return_value=ROME_ZONE):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ZONE: "zone.home"}
        )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: "Roma"}
    )
    result = await with_defaults(hass.config_entries.flow, result)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Bacini di Roma"
    assert result["data"] == PLACE


async def test_zone_not_found(hass: HomeAssistant) -> None:
    """Test a zone that does not exist anymore."""
    result = await start(hass, "zone")

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ZONE: "zone.removed"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_ZONE: "zone_not_found"}


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        (DpcLocationError, "coordinates_outside"),
        (DpcConnectionError, "cannot_connect"),
    ],
)
async def test_place_errors(
    hass: HomeAssistant, side_effect: type[Exception], error: str
) -> None:
    """Test the errors of a place and that the flow recovers from them."""
    result = await start(hass, "map")

    with patch(GET_ALERT_ZONE, side_effect=side_effect):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], MAP_INPUT
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    with patch(GET_ALERT_ZONE, return_value=ROME_ZONE):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], MAP_INPUT
        )

    assert result["step_id"] == "municipality"


async def test_place_already_configured(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the same place cannot be added twice, without asking DPC."""
    mock_config_entry.add_to_hass(hass)
    result = await start(hass, "map")

    with patch(GET_ALERT_ZONE) as get_alert_zone:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], MAP_INPUT
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    get_alert_zone.assert_not_called()


@pytest.mark.parametrize(
    ("latitude", "longitude", "step_id", "errors"),
    [
        (LATITUDE, LONGITUDE, "municipality", None),
        (48.8566, 2.3522, "map", {"base": "coordinates_outside"}),
    ],
)
async def test_place_checked_with_dpc(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    latitude: float,
    longitude: float,
    step_id: str,
    errors: dict[str, str] | None,
) -> None:
    """Test that the place must be inside a DPC alert zone."""
    freezer.move_to(PUBLICATION_DAY)
    mock_dpc_responses(aioclient_mock)
    result = await start(hass, "map")

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_LOCATION: {CONF_LATITUDE: latitude, CONF_LONGITUDE: longitude}},
    )

    assert result["step_id"] == step_id
    assert (result.get("errors") or None) == errors


async def test_place_when_dpc_is_unreachable(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test that the place cannot be checked when DPC is unreachable."""
    aioclient_mock.get(CRITICALITY_PAGE_URL, exc=aiohttp.ClientError)
    result = await start(hass, "map")

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], MAP_INPUT
    )

    assert result["errors"] == {"base": "cannot_connect"}


async def test_municipality_not_listed(hass: HomeAssistant) -> None:
    """Test that the municipality must be one of the alert zone."""
    result = await to_municipality(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: "Milano"}
    )

    assert result["step_id"] == "municipality"
    assert result["errors"] == {CONF_MUNICIPALITY: "municipality_not_listed"}


@pytest.mark.parametrize("municipality", ["Bolzano/Bozen", "Bozen", "bolzano"])
async def test_municipality_of_another_place(
    hass: HomeAssistant, municipality: str
) -> None:
    """Test that a municipality can be added once, whatever its name."""
    place_entry(
        "Provincia Autonoma di Bolzano", 46.5, 11.35, "Bolzano/Bozen"
    ).add_to_hass(hass)
    result = await to_municipality(hass, BOLZANO_ZONE, at=BOLZANO)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: municipality}
    )

    assert result["errors"] == {CONF_MUNICIPALITY: "municipality_in_use"}
    assert result["description_placeholders"] == {
        "zone": "Provincia Autonoma di Bolzano",
        "municipality": "Bolzano/Bozen",
    }


async def test_homonym_of_another_place(hass: HomeAssistant) -> None:
    """Test that a municipality far away with the same name is another one.

    Peglio is in Lombardy and in the Marche.
    """
    place_entry("Lario e Prealpi occidentali", 46.16, 9.295, "Peglio").add_to_hass(hass)
    result = await to_municipality(
        hass, AlertZone("Marc-1", ("Peglio", "Urbino")), at=(43.696, 12.497)
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: "Peglio"}
    )
    result = await with_defaults(hass.config_entries.flow, result)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert (result["title"], result["options"]) == (
        "Marc-1",
        {CONF_MUNICIPALITY: "Peglio", **NEW_PLACE_OPTIONS},
    )


async def open_options(
    hass: HomeAssistant, entry: MockConfigEntry, step: str, **alert_zone: Any
) -> FlowResult:
    """Open the options of a place and choose a step in their menu.

    alert_zone: how DPC answers for the alert zone (return_value or side_effect).
    """
    options = hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    with patch(GET_ALERT_ZONE, **(alert_zone or {"return_value": ROME_ZONE})):
        return await options.async_configure(result["flow_id"], {"next_step_id": step})


async def test_options_menu(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the options are a menu of the steps of the setup."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)

    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "init"
    assert result["menu_options"] == ["place", "display", "maps", "alerts"]


async def test_options_municipality(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test the municipality, among those of the zone, saved on its own."""
    mock_config_entry.add_to_hass(hass)
    others = dict(mock_config_entry.options)

    result = await open_options(hass, mock_config_entry, "place")

    assert result["step_id"] == "place"
    assert result["last_step"] is True
    assert selector_config(result, CONF_MUNICIPALITY)["options"] == [
        "Fiumicino",
        "Roma",
        "Tivoli",
    ]
    # Required, also for the places added before it was
    assert is_required(result, CONF_MUNICIPALITY)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: "roma"}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {**others, CONF_MUNICIPALITY: "Roma"}


async def test_options_what_to_show(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test the days and the kinds of entities, saved on their own."""
    mock_config_entry.add_to_hass(hass)
    others = dict(mock_config_entry.options)

    result = await open_options(hass, mock_config_entry, "display")

    # Any of the three days and kinds of entities, starting from those of the place
    assert result["step_id"] == "display"
    assert result["last_step"] is True
    assert selector_config(result, CONF_DAYS) == {
        "options": ["today", "tomorrow", "aftertomorrow"],
        "multiple": True,
        "translation_key": "days",
        "mode": "list",
        "custom_value": False,
        "sort": False,
    }
    assert schema_key(result, CONF_DAYS).default() == [
        "today",
        "tomorrow",
        "aftertomorrow",
    ]
    assert schema_key(result, CONF_ENTITIES).default() == ALL_ENTITIES
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_DAYS: ["today", "aftertomorrow"],
            CONF_ENTITIES: ["geo_location", "image", "sensor"],
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {
        **others,
        CONF_DAYS: ["today", "aftertomorrow"],
        # Each kind of entity is the option of its platform, as it has always been
        "binary_sensor": False,
        "sensor": True,
        "image": True,
        "geo_location": True,
    }


async def test_options_maps(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test the source of the maps and how they are drawn, saved on their own."""
    mock_config_entry.add_to_hass(hass)
    others = dict(mock_config_entry.options)

    result = await open_options(hass, mock_config_entry, "maps")

    # Starting from those of the place: drawn, as it is of this version
    assert result["step_id"] == "maps"
    assert result["last_step"] is True
    assert schema_key(result, CONF_MAP_SOURCE).default() == "drawn"
    assert schema_key(result, CONF_MAP_FRAME).default() == "zone"
    maps = {
        CONF_MAP_SOURCE: "dpc",
        CONF_MAP_FRAME: "region",
        CONF_MAP_LEGEND: False,
        CONF_MAP_LEGEND_ENTITY: True,
        CONF_MAP_RADIUS: True,
        CONF_MAP_HEIGHT: 700,
    }
    result = await hass.config_entries.options.async_configure(
        # The selector gives a number; the options keep whole pixels
        result["flow_id"],
        maps | {CONF_MAP_HEIGHT: 700.0},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {**others, **maps}
    assert isinstance(mock_config_entry.options[CONF_MAP_HEIGHT], int)

    # Shown again with the options saved
    result = await open_options(hass, mock_config_entry, "maps")
    assert {key: schema_key(result, key).default() for key in maps} == maps


async def test_flow_skips_the_maps_without_them(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Test that a place without maps is not asked how to show them."""
    result = await to_municipality(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: "Roma"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DAYS: ["today"], CONF_ENTITIES: ["sensor"]}
    )
    assert result["step_id"] == "alerts"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_MAP_SOURCE not in result["options"]


async def test_maps_ask_for_something_to_show(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Test that the maps of DPC alone do not show the day after tomorrow."""
    result = await to_municipality(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: "Roma"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DAYS: ["aftertomorrow"], CONF_ENTITIES: ["image"]}
    )
    assert result["step_id"] == "maps"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAP_SOURCE: "dpc"}
    )

    assert result["step_id"] == "maps"
    assert result["errors"] == {"base": "nothing_shown"}
    # What was chosen is kept
    assert schema_key(result, CONF_MAP_SOURCE).default() == "dpc"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAP_SOURCE: "drawn"}
    )

    assert result["step_id"] == "alerts"


@pytest.mark.parametrize(
    "entry_options",
    [
        {
            CONF_DAYS: ["aftertomorrow"],
            "binary_sensor": False,
            "sensor": False,
            "geo_location": False,
        }
    ],
)
async def test_options_maps_ask_for_something_to_show(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the options keep the maps of a place that shows only them."""
    mock_config_entry.add_to_hass(hass)
    options = dict(mock_config_entry.options)
    result = await open_options(hass, mock_config_entry, "maps")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MAP_SOURCE: "dpc"}
    )

    assert result["step_id"] == "maps"
    assert result["errors"] == {"base": "nothing_shown"}
    assert mock_config_entry.options == options


async def test_flow_asks_for_something_to_show(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Test that a place must show something: without days, only its sensors."""
    result = await to_municipality(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: "Roma"}
    )

    # The phenomena are those of the days: without days, none
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DAYS: [], CONF_ENTITIES: ["geo_location"]}
    )

    assert result["step_id"] == "display"
    assert result["errors"] == {"base": "nothing_shown"}
    # What was chosen is kept
    assert schema_key(result, CONF_DAYS).default() == []
    assert schema_key(result, CONF_ENTITIES).default() == ["geo_location"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DAYS: [], CONF_ENTITIES: ["sensor"]}
    )

    assert result["step_id"] == "alerts"


async def test_options_ask_for_something_to_show(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the options keep a place that shows something."""
    mock_config_entry.add_to_hass(hass)
    options = dict(mock_config_entry.options)
    result = await open_options(hass, mock_config_entry, "display")

    # The day after tomorrow has no risks
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_DAYS: ["aftertomorrow"], CONF_ENTITIES: ["binary_sensor"]},
    )

    assert result["step_id"] == "display"
    assert result["errors"] == {"base": "nothing_shown"}
    assert schema_key(result, CONF_DAYS).default() == ["aftertomorrow"]
    assert schema_key(result, CONF_ENTITIES).default() == ["binary_sensor"]
    assert mock_config_entry.options == options

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DAYS: ["today"], CONF_ENTITIES: []}
    )

    assert result["errors"] == {"base": "nothing_shown"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DAYS: ["today"], CONF_ENTITIES: ["binary_sensor"]}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("days", "platforms", "source", "shown"),
    [
        ([], [], MapSource.DRAWN, False),
        ([], ["binary_sensor", "geo_location", "image"], MapSource.DRAWN, False),
        ([], ["sensor"], MapSource.DRAWN, True),
        (["today"], [], MapSource.DRAWN, False),
        (["today"], ["binary_sensor"], MapSource.DRAWN, True),
        (["aftertomorrow"], ["binary_sensor"], MapSource.DRAWN, False),
        (["aftertomorrow"], ["image"], MapSource.DRAWN, True),
        # DPC publishes no map of the day after tomorrow
        (["aftertomorrow"], ["image"], MapSource.DPC, False),
        (["today"], ["image"], MapSource.DPC, True),
        (["aftertomorrow"], ["geo_location"], MapSource.DPC, True),
    ],
)
def test_shows_entities(
    days: list[str], platforms: list[str], source: MapSource, shown: bool
) -> None:
    """Test which days, kinds of entities and maps give a place entities."""
    assert shows_entities(days, platforms, source) is shown


async def test_options_alerts(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test the warning level, the radius and the updates, saved on their own."""
    mock_config_entry.add_to_hass(hass)
    others = dict(mock_config_entry.options)

    result = await open_options(hass, mock_config_entry, "alerts")

    assert result["step_id"] == "alerts"
    assert result["last_step"] is True
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_WARNING_LEVEL: "3", CONF_RADIUS: 30, CONF_SCAN_INTERVAL: 15},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {
        **others,
        # The warning level is a number, as it has always been
        CONF_WARNING_LEVEL: 3,
        CONF_RADIUS: 30.0,
        CONF_SCAN_INTERVAL: 15,
    }


@pytest.mark.parametrize(
    "entry_options", [{"image": False, CONF_WARNING_LEVEL: 4, CONF_RADIUS: 20.0}]
)
async def test_options_start_from_the_options(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the steps of the options show the options of the place."""
    mock_config_entry.add_to_hass(hass)

    result = await open_options(hass, mock_config_entry, "display")
    assert schema_key(result, CONF_ENTITIES).default() == [
        "binary_sensor",
        "geo_location",
        "sensor",
    ]

    result = await open_options(hass, mock_config_entry, "alerts")
    assert schema_key(result, CONF_WARNING_LEVEL).default() == "4"
    assert schema_key(result, CONF_RADIUS).default() == 20.0


@pytest.mark.parametrize("entry_options", [{CONF_WARNING_LEVEL: 1}])
async def test_options_with_a_level_no_longer_offered(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that a place that chose green, no alert, starts from yellow."""
    mock_config_entry.add_to_hass(hass)

    result = await open_options(hass, mock_config_entry, "alerts")

    assert schema_key(result, CONF_WARNING_LEVEL).default() == "2"


async def test_options_without_days(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that a place can show no day: it keeps its own entities."""
    mock_config_entry.add_to_hass(hass)
    result = await open_options(hass, mock_config_entry, "display")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DAYS: [], CONF_ENTITIES: ALL_ENTITIES}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[CONF_DAYS] == []


@pytest.mark.parametrize(
    ("municipality", "saved"), [("Tivoli", "Tivoli"), ("  ", None)]
)
@pytest.mark.parametrize("entry_options", [{CONF_MUNICIPALITY: "Roma"}])
async def test_options_without_alert_zone(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    municipality: str,
    saved: str | None,
) -> None:
    """Test that any municipality can be typed when DPC is unreachable."""
    mock_config_entry.add_to_hass(hass)

    result = await open_options(
        hass, mock_config_entry, "place", side_effect=DpcConnectionError
    )
    config = selector_config(result, CONF_MUNICIPALITY)
    assert config["options"] == ["Roma"]
    assert config["custom_value"] is True

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: municipality}
    )

    if saved:
        assert mock_config_entry.options[CONF_MUNICIPALITY] == saved
    else:
        assert result["errors"] == {CONF_MUNICIPALITY: "municipality_not_listed"}


@pytest.mark.parametrize(
    ("municipality", "errors"),
    [
        # Not in the alert zone of the place
        ("Milano", {CONF_MUNICIPALITY: "municipality_not_listed"}),
        # The municipality of another place
        ("Tivoli", {CONF_MUNICIPALITY: "municipality_in_use"}),
        # Its own municipality
        ("Roma", None),
    ],
)
@pytest.mark.parametrize("entry_options", [{CONF_MUNICIPALITY: "Roma"}])
async def test_options_check_the_municipality(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    municipality: str,
    errors: dict[str, str] | None,
) -> None:
    """Test that the options check the municipality, keeping what was entered."""
    mock_config_entry.add_to_hass(hass)
    place_entry("Bacini di Roma", 41.96, 12.8, "Tivoli").add_to_hass(hass)
    result = await open_options(hass, mock_config_entry, "place")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MUNICIPALITY: municipality}
    )

    assert (result.get("errors") or None) == errors
    if not errors:
        assert mock_config_entry.options[CONF_MUNICIPALITY] == municipality
        return
    assert result["type"] is FlowResultType.FORM
    key = schema_key(result, CONF_MUNICIPALITY)
    assert key.description["suggested_value"] == municipality
    if errors == {CONF_MUNICIPALITY: "municipality_in_use"}:
        assert result["description_placeholders"] == {"municipality": "Tivoli"}
