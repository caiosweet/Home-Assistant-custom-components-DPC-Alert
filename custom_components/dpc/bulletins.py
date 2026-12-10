"""The latest DPC bulletins of every place, downloaded once for all of them."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import datetime as dt
import math
import time

from aiodpc import (
    BulletinKind,
    CriticalityBulletin,
    CriticalityMap,
    DpcClient,
    DpcLocationError,
    Language,
    Location,
    MapFrame,
    VigilanceBulletin,
    VigilanceMap,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_RADIUS, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.hass_dict import HassKey

from .const import (
    CONF_MAP_FRAME,
    CONF_MAP_RADIUS,
    CONF_MUNICIPALITY,
    DEFAULT_MAP_FRAME,
    DEFAULT_MAP_RADIUS,
    DEFAULT_RADIUS,
    DOMAIN,
    LATEST_ID_CHECK_INTERVAL,
    LOGGER,
    PREVIEWS_KEPT,
    platform_shown,
)


@dataclass(frozen=True, slots=True)
class Place:
    """A place to read the bulletins at, as configured in a config entry."""

    location: Location
    phenomena_within_km: float
    draws_maps: bool = False
    """Whether the place shows maps, which are then drawn for it."""
    map_frame: MapFrame = DEFAULT_MAP_FRAME
    map_radius: bool = DEFAULT_MAP_RADIUS
    """Whether its vigilance maps show the circle of ``phenomena_within_km``."""
    language: Language = Language.ENGLISH
    """The language of the legends of its maps."""

    @classmethod
    def of(cls, entry: ConfigEntry, language: str) -> Place:
        """Return the place of a config entry, its maps in a language of Home Assistant.

        A language aiodpc does not speak gives legends in English.
        """
        return cls(
            location=Location(
                entry.data[CONF_LATITUDE],
                entry.data[CONF_LONGITUDE],
                municipality=entry.options.get(CONF_MUNICIPALITY) or None,
            ),
            phenomena_within_km=max(
                float(entry.options.get(CONF_RADIUS, DEFAULT_RADIUS)), 0.0
            ),
            draws_maps=platform_shown(entry.options, Platform.IMAGE),
            map_frame=MapFrame(entry.options.get(CONF_MAP_FRAME, DEFAULT_MAP_FRAME)),
            map_radius=entry.options.get(CONF_MAP_RADIUS, DEFAULT_MAP_RADIUS),
            language=Language.of(language) or Language.ENGLISH,
        )

    @property
    def radius_km(self) -> float | None:
        """Return the radius its vigilance maps draw, if any."""
        if self.map_radius and self.phenomena_within_km > 0:
            return self.phenomena_within_km
        return None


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
        self._client = client
        self._places: dict[str, Place] = {}
        self._previews: dict[str, _Preview] = {}
        self._previews_lock = asyncio.Lock()
        self._criticality = _SharedBulletin[CriticalityMap, CriticalityBulletin](
            hass,
            client,
            BulletinKind.CRITICALITY,
            self._places,
            get_map=lambda bulletin_id: client.get_criticality_map(
                bulletin_id=bulletin_id
            ),
            read=lambda criticality, place: criticality.at(place.location),
            draw=lambda criticality, place, day: criticality.draw(
                day,
                location=place.location,
                frame=place.map_frame,
                legend=place.language,
            ),
        )
        self._vigilance = _SharedBulletin[VigilanceMap, VigilanceBulletin](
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
            draw=lambda vigilance, place, day: vigilance.draw(
                day,
                location=place.location,
                frame=place.map_frame,
                radius_km=place.radius_km,
                legend=place.language,
            ),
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

    def drawn_map(self, kind: BulletinKind, entry_id: str, day: dt.date) -> str | None:
        """Return the map of a day drawn for the place of an entry, as SVG.

        None when the latest bulletin read there does not cover the day, or
        the place does not show maps.
        """
        bulletin = (
            self._criticality if kind is BulletinKind.CRITICALITY else self._vigilance
        )
        return bulletin.drawn_map(entry_id, day)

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


class _SharedBulletin[MapT, BulletinT: (CriticalityBulletin, VigilanceBulletin)]:
    """The latest bulletin of a kind, read at every place.

    Each day of it is drawn too, for the places that show maps: drawing needs
    the whole bulletin, which is not kept (about 20 MB a day), while a drawn
    map is about 100 kB.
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
        draw: Callable[[MapT, Place, dt.date], str | None],
    ) -> None:
        self._hass = hass
        self._client = client
        self._kind = kind
        self._places = places
        self._get_map = get_map
        self._read: Callable[[MapT, Place], BulletinT] = read
        self._draw: Callable[[MapT, Place, dt.date], str | None] = draw
        self._lock = asyncio.Lock()
        self._latest_id: str | None = None
        self._checked_at = -math.inf
        self._bulletin_id: str | None = None
        """ID of the bulletin of the readings."""
        self._readings: dict[str, BulletinT | DpcLocationError] = {}
        self._drawings: dict[str, dict[dt.date, str]] = {}
        """The maps of each day drawn for each place, of the same bulletin."""

    def forget(self, entry_id: str) -> None:
        """Forget the reading of a place, and its maps."""
        self._readings.pop(entry_id, None)
        self._drawings.pop(entry_id, None)

    def drawn_map(self, entry_id: str, day: dt.date) -> str | None:
        """Return the map of a day drawn for a place, None without one."""
        return self._drawings.get(entry_id, {}).get(day)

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
        readings, drawings = await self._hass.async_add_executor_job(
            self._read_places, bulletin_map, places
        )
        if is_new:
            self._readings = readings
            self._drawings = drawings
            self._bulletin_id = bulletin_id
        else:
            self._readings |= readings
            self._drawings |= drawings

    def _read_places(
        self, bulletin_map: MapT, places: dict[str, Place]
    ) -> tuple[dict[str, BulletinT | DpcLocationError], dict[str, dict[dt.date, str]]]:
        """Read a bulletin at each place, and draw its days; run in an executor."""
        readings: dict[str, BulletinT | DpcLocationError] = {}
        drawings: dict[str, dict[dt.date, str]] = {}
        for entry_id, place in places.items():
            try:
                reading = readings[entry_id] = self._read(bulletin_map, place)
            except DpcLocationError as err:
                readings[entry_id] = err
                continue
            if place.draws_maps:
                drawings[entry_id] = self._draw_days(bulletin_map, place, reading)
        return readings, drawings

    def _draw_days(
        self, bulletin_map: MapT, place: Place, reading: BulletinT
    ) -> dict[dt.date, str]:
        """Draw each day of a bulletin for a place.

        A frame the place is not in, such as the province of a place at sea,
        draws nothing: its maps stay unavailable.
        """
        drawings: dict[dt.date, str] = {}
        for day in reading.days:
            try:
                drawn = self._draw(bulletin_map, place, day.date)
            except DpcLocationError as err:
                LOGGER.debug("No %s map of %s: %s", self._kind, place.location, err)
                return {}
            if drawn is not None:
                drawings[day.date] = drawn
        return drawings
