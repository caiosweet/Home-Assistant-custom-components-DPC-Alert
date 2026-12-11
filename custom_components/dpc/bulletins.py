"""The latest DPC bulletins of every place, downloaded once for all of them.

The bulletins are read at every place when DPC publishes them, and kept as
their sketches (``aiodpc.sketches``), about 2 MB each rather than 20, to draw
the maps of the places and of the map cards when asked.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
import datetime as dt
import math
import time
from typing import Any

from aiodpc import (
    BulletinKind,
    CriticalityBulletin,
    CriticalityMap,
    CriticalitySketch,
    DpcClient,
    DpcLocationError,
    Location,
    MapDrawing,
    MapFrame,
    VigilanceBulletin,
    VigilanceMap,
    VigilanceSketch,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_RADIUS, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.hass_dict import HassKey

from .const import (
    CONF_MAP_FRAME,
    CONF_MAP_HEIGHT,
    CONF_MAP_LEGEND,
    CONF_MAP_LEGEND_ENTITY,
    CONF_MAP_RADIUS,
    CONF_MUNICIPALITY,
    DEFAULT_MAP_FRAME,
    DEFAULT_MAP_HEIGHT,
    DEFAULT_MAP_LEGEND,
    DEFAULT_MAP_LEGEND_ENTITY,
    DEFAULT_MAP_RADIUS,
    DEFAULT_RADIUS,
    DOMAIN,
    DRAWINGS_KEPT,
    LATEST_ID_CHECK_INTERVAL,
    LOGGER,
    PREVIEWS_KEPT,
    MapSource,
    map_source,
    platform_shown,
)


@dataclass(frozen=True, slots=True)
class MapStyle:
    """How the maps of a place are shown, as its options choose."""

    source: MapSource = MapSource.DPC
    """Where its maps come from; drawn, the rest says how."""
    frame: MapFrame = DEFAULT_MAP_FRAME
    legend: bool = DEFAULT_MAP_LEGEND
    """Whether a drawn map has its legend below it."""
    legend_entity: bool = DEFAULT_MAP_LEGEND_ENTITY
    """Whether the legend of a drawn map is an entity of its own too."""
    radius: bool = DEFAULT_MAP_RADIUS
    """Whether a drawn vigilance map shows the radius of the phenomena."""
    height: int = DEFAULT_MAP_HEIGHT
    """The height a drawn map opens at, at most, in pixels."""

    @classmethod
    def of(cls, options: Mapping[str, Any]) -> MapStyle:
        """Return the maps of a place, by its options."""
        return cls(
            source=map_source(options)
            if platform_shown(options, Platform.IMAGE)
            # A place without maps has none to draw
            else MapSource.DPC,
            frame=MapFrame(options.get(CONF_MAP_FRAME, DEFAULT_MAP_FRAME)),
            legend=options.get(CONF_MAP_LEGEND, DEFAULT_MAP_LEGEND),
            legend_entity=options.get(
                CONF_MAP_LEGEND_ENTITY, DEFAULT_MAP_LEGEND_ENTITY
            ),
            radius=options.get(CONF_MAP_RADIUS, DEFAULT_MAP_RADIUS),
            height=int(options.get(CONF_MAP_HEIGHT, DEFAULT_MAP_HEIGHT)),
        )

    @property
    def drawn(self) -> bool:
        """Return whether the maps are drawn for the place."""
        return self.source is MapSource.DRAWN


@dataclass(frozen=True, slots=True)
class Place:
    """A place to read the bulletins at, as configured in a config entry."""

    location: Location
    phenomena_within_km: float
    maps: MapStyle = MapStyle()

    @classmethod
    def of(cls, entry: ConfigEntry) -> Place:
        """Return the place of a config entry."""
        return cls(
            location=Location(
                entry.data[CONF_LATITUDE],
                entry.data[CONF_LONGITUDE],
                municipality=entry.options.get(CONF_MUNICIPALITY) or None,
            ),
            phenomena_within_km=max(
                float(entry.options.get(CONF_RADIUS, DEFAULT_RADIUS)), 0.0
            ),
            maps=MapStyle.of(entry.options),
        )

    @property
    def radius_km(self) -> float | None:
        """Return the radius its drawn vigilance maps show, if any."""
        if self.maps.radius and self.phenomena_within_km > 0:
            return self.phenomena_within_km
        return None


@dataclass(frozen=True, slots=True)
class DrawnMap:
    """What a drawn map shows: the day of a bulletin, framed around a place."""

    kind: BulletinKind
    day: dt.date
    location: Location
    frame: MapFrame
    radius_km: float | None = None
    """The radius of the phenomena, on a vigilance map."""


@dataclass(frozen=True, slots=True)
class _Preview:
    """The preview of a map, as last downloaded."""

    image: bytes | None
    """The map; None while DPC publishes it blank."""
    checked_at: float
    """When it was downloaded, by the monotonic clock."""


class DpcBulletins:
    """The latest DPC bulletins of every configured place.

    The config entries share it. A bulletin is the same file for the whole of
    Italy, so when DPC publishes a new one it is downloaded once and read at
    every place, in an executor because reading it takes some CPU time. So is
    the map of a day, the same for every place.
    """

    def __init__(self, hass: HomeAssistant, client: DpcClient) -> None:
        """Initialize the bulletins, downloaded with the client."""
        self._hass = hass
        self._client = client
        self._places: dict[str, Place] = {}
        self._previews: dict[str, _Preview] = {}
        self._previews_lock = asyncio.Lock()
        self._drawings: dict[tuple[str, DrawnMap], MapDrawing | None] = {}
        """The maps drawn last, by bulletin, the most recent last."""
        self._drawing: dict[tuple[str, DrawnMap], asyncio.Task[MapDrawing | None]] = {}
        """The maps being drawn, which other requests of them wait for."""
        self._criticality = _SharedBulletin[
            CriticalityMap, CriticalityBulletin, CriticalitySketch
        ](
            hass,
            client,
            BulletinKind.CRITICALITY,
            self._places,
            get_map=lambda bulletin_id: client.get_criticality_map(
                bulletin_id=bulletin_id
            ),
            read=lambda criticality, place: criticality.at(place.location),
            sketch=lambda criticality: criticality.sketch(),
        )
        self._vigilance = _SharedBulletin[
            VigilanceMap, VigilanceBulletin, VigilanceSketch
        ](
            hass,
            client,
            BulletinKind.VIGILANCE,
            self._places,
            get_map=lambda bulletin_id: client.get_vigilance_map(
                bulletin_id=bulletin_id
            ),
            read=lambda vigilance, place: vigilance.at(
                place.location, phenomena_within_km=place.phenomena_within_km
            ),
            sketch=lambda vigilance: vigilance.sketch(),
        )

    def add_place(self, entry_id: str, place: Place) -> None:
        """Add the place of a config entry."""
        self._places[entry_id] = place

    def remove_place(self, entry_id: str) -> None:
        """Remove the place of a config entry, with its readings."""
        self._places.pop(entry_id, None)
        self._criticality.forget(entry_id)
        self._vigilance.forget(entry_id)

    async def criticality(self, entry_id: str) -> CriticalityBulletin:
        """Return the latest criticality bulletin of the place of an entry.

        Raises :class:`aiodpc.DpcError`, e.g. :class:`aiodpc.DpcLocationError`
        when the place is in no alert zone.
        """
        return await self._criticality.reading(entry_id)

    async def vigilance(self, entry_id: str) -> VigilanceBulletin:
        """Return the latest vigilance bulletin of the place of an entry.

        Raises :class:`aiodpc.DpcError`, as :meth:`criticality`.
        """
        return await self._vigilance.reading(entry_id)

    def sketch_id(self, kind: BulletinKind) -> str | None:
        """Return the ID of the bulletin the maps of a kind are drawn from.

        None until a place that draws maps reads one.
        """
        sketch = self._shared(kind).sketch
        return sketch.id if sketch is not None else None

    async def drawing(self, drawn: DrawnMap) -> MapDrawing | None:
        """Return a map drawn from the latest bulletin of its kind.

        Drawn in an executor, once for the places and the cards that ask for
        it at the same time, and kept with the last ones drawn. None when the
        bulletin does not cover the day, no place draws maps, or the frame
        does not hold the place, such as the province of a place at sea.
        """
        sketch = self._shared(drawn.kind).sketch
        if sketch is None:
            return None
        key = (sketch.id, drawn)
        if key in self._drawings:
            # The most recent last: the oldest are forgotten first
            self._drawings[key] = self._drawings.pop(key)
            return self._drawings[key]
        if (pending := self._drawing.get(key)) is None:
            pending = self._hass.async_create_background_task(
                self._draw_and_keep(key, sketch, drawn), f"{DOMAIN} {drawn.kind} map"
            )
            # Started eagerly, it may be drawn already
            if not pending.done():
                self._drawing[key] = pending
        # A request cancelled, such as by a new bulletin, leaves the others the map
        return await asyncio.shield(pending)

    async def _draw_and_keep(
        self,
        key: tuple[str, DrawnMap],
        sketch: CriticalitySketch | VigilanceSketch,
        drawn: DrawnMap,
    ) -> MapDrawing | None:
        """Draw a map in an executor, and keep it with the last ones drawn."""
        try:
            drawing = await self._hass.async_add_executor_job(_draw, sketch, drawn)
        finally:
            self._drawing.pop(key, None)
        self._drawings[key] = drawing
        while len(self._drawings) > DRAWINGS_KEPT:
            del self._drawings[next(iter(self._drawings))]
        return drawing

    def _shared(
        self, kind: BulletinKind
    ) -> (
        _SharedBulletin[CriticalityMap, CriticalityBulletin, CriticalitySketch]
        | _SharedBulletin[VigilanceMap, VigilanceBulletin, VigilanceSketch]
    ):
        """Return the latest bulletin of a kind."""
        if kind is BulletinKind.CRITICALITY:
            return self._criticality
        return self._vigilance

    async def preview(self, url: str) -> bytes | None:
        """Return the map at the address of the preview of a day; None while blank.

        A map is downloaded once for every place. DPC publishes many blank,
        and replaces some later at the same address (``aiodpc.previews``): a
        blank one is downloaded again when asked, once a minute at most, as the
        places update one after the other.

        Raises :class:`aiodpc.DpcConnectionError`.
        """
        async with self._previews_lock:
            preview = self._previews.get(url)
            if preview is not None and (
                preview.image is not None
                or time.monotonic() - preview.checked_at < LATEST_ID_CHECK_INTERVAL
            ):
                return preview.image
            image = await self._client.get_preview(url)
            # The most recent last: the oldest are forgotten first
            self._previews.pop(url, None)
            self._previews[url] = _Preview(image, time.monotonic())
            while len(self._previews) > PREVIEWS_KEPT:
                del self._previews[next(iter(self._previews))]
            return image


DATA_BULLETINS: HassKey[DpcBulletins] = HassKey(f"{DOMAIN}_bulletins")


@callback
def async_get_bulletins(hass: HomeAssistant) -> DpcBulletins:
    """Return the bulletins shared by the config entries."""
    if (bulletins := hass.data.get(DATA_BULLETINS)) is None:
        client = DpcClient(async_get_clientsession(hass))
        bulletins = hass.data[DATA_BULLETINS] = DpcBulletins(hass, client)
    return bulletins


def _draw(
    sketch: CriticalitySketch | VigilanceSketch, drawn: DrawnMap
) -> MapDrawing | None:
    """Draw a map from the sketch of a bulletin; run in an executor."""
    try:
        if isinstance(sketch, CriticalitySketch):
            return sketch.drawing(drawn.day, location=drawn.location, frame=drawn.frame)
        return sketch.drawing(
            drawn.day,
            location=drawn.location,
            frame=drawn.frame,
            radius_km=drawn.radius_km,
        )
    except DpcLocationError as err:
        LOGGER.debug("No %s map of %s: %s", drawn.kind, drawn.location, err)
        return None


class _SharedBulletin[
    MapT: (CriticalityMap, VigilanceMap),
    BulletinT: (CriticalityBulletin, VigilanceBulletin),
    SketchT: (CriticalitySketch, VigilanceSketch),
]:
    """The latest bulletin of a kind, read at every place.

    Its sketch is kept too while a place draws maps: drawing needs the
    shapes of the zones of the bulletin, about 2 MB, while the bulletin, which
    is not kept, takes about 20 MB.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: DpcClient,
        kind: BulletinKind,
        places: dict[str, Place],
        *,
        get_map: Callable[[str], Awaitable[MapT]],
        read: Callable[[MapT, Place], BulletinT],
        sketch: Callable[[MapT], SketchT],
    ) -> None:
        self._hass = hass
        self._client = client
        self._kind = kind
        self._places = places
        self._get_map: Callable[[str], Awaitable[MapT]] = get_map
        self._read: Callable[[MapT, Place], BulletinT] = read
        self._sketch: Callable[[MapT], SketchT] = sketch
        self._lock = asyncio.Lock()
        self._latest_id: str | None = None
        self._checked_at = -math.inf
        self._bulletin_id: str | None = None
        """ID of the bulletin of the readings."""
        self._readings: dict[str, BulletinT | DpcLocationError] = {}
        self.sketch: SketchT | None = None
        """The sketch of the bulletin of the readings, while a place draws maps."""

    def forget(self, entry_id: str) -> None:
        """Forget the reading of a place."""
        self._readings.pop(entry_id, None)

    async def reading(self, entry_id: str) -> BulletinT:
        """Return the latest bulletin at the place of an entry.

        The bulletin is downloaded only when DPC publishes a new one, or when
        a place has not been read yet; it is then read at every place.
        """
        async with self._lock:
            latest_id = await self._latest_id_of_dpc()
            if latest_id != self._bulletin_id or entry_id not in self._readings:
                await self._read_everywhere(latest_id)
        reading = self._readings[entry_id]
        if isinstance(reading, DpcLocationError):
            raise DpcLocationError(*reading.args)
        return reading

    async def _latest_id_of_dpc(self) -> str:
        """Return the ID of the latest bulletin, checked once a minute at most.

        The places update one after the other, so they share the check.
        """
        if self._latest_id is None or (
            time.monotonic() - self._checked_at >= LATEST_ID_CHECK_INTERVAL
        ):
            self._latest_id = await self._client.latest_bulletin_id(self._kind)
            self._checked_at = time.monotonic()
        return self._latest_id

    async def _read_everywhere(self, bulletin_id: str) -> None:
        """Download a bulletin and read it at the places that need it.

        A new bulletin is read at every place; otherwise only the places not
        read yet are. The places are taken once the bulletin is downloaded,
        so that the places added meanwhile, e.g. at startup, are read too.
        """
        LOGGER.debug("Downloading the %s bulletin %s", self._kind, bulletin_id)
        bulletin_map = await self._get_map(bulletin_id)
        is_new = bulletin_id != self._bulletin_id
        places = {
            entry_id: place
            for entry_id, place in self._places.items()
            if is_new or entry_id not in self._readings
        }
        # A place that draws maps needs the sketch of the bulletin it reads
        sketches = any(place.maps.drawn for place in self._places.values()) and (
            is_new or self.sketch is None
        )
        readings, sketch = await self._hass.async_add_executor_job(
            self._read_places, bulletin_map, places, sketches
        )
        if is_new:
            self._readings = readings
            self._bulletin_id = bulletin_id
            self.sketch = sketch
        else:
            self._readings |= readings
            self.sketch = sketch or self.sketch

    def _read_places(
        self, bulletin_map: MapT, places: dict[str, Place], sketch: bool
    ) -> tuple[dict[str, BulletinT | DpcLocationError], SketchT | None]:
        """Read a bulletin at each place, and sketch it; run in an executor."""
        readings: dict[str, BulletinT | DpcLocationError] = {}
        for entry_id, place in places.items():
            try:
                readings[entry_id] = self._read(bulletin_map, place)
            except DpcLocationError as err:
                readings[entry_id] = err
        return readings, self._sketch(bulletin_map) if sketch else None
