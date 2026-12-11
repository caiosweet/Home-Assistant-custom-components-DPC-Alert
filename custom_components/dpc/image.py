"""Image platform for Dpc: the maps of the bulletins, day by day.

The maps of a place come from where its options choose: the previews DPC
publishes, national maps of today and tomorrow; or the maps aiodpc draws from
the bulletins, framed around the place, for each of its days. Drawn, a map can
have its legend below it, and an entity of its own too.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from aiodpc import BulletinKind, DpcError, Language, MapDrawing, MapFrame
from homeassistant.components.image import Image, ImageEntity, ImageEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .bulletins import DrawnMap, MapStyle, Place, async_get_bulletins
from .const import (
    ATTR_FRAME,
    ATTR_IMAGE_URL,
    ATTR_LEGEND,
    LEGEND_WIDTH,
    LOGGER,
    MAP_DAYS,
    MapSource,
    PlaceDay,
)
from .coordinator import DpcConfigEntry, DpcData, DpcDataUpdateCoordinator
from .entity import DpcEntity

# The coordinator updates the entities: nothing to limit
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class DpcMapEntityDescription(ImageEntityDescription):
    """Description of the map of a bulletin on a day, or of its legend."""

    translation_key: str
    day: PlaceDay
    kind: BulletinKind


def _map_url(data: DpcData, kind: BulletinKind, day: PlaceDay) -> str | None:
    """Return the URL of the preview of a map at DPC, None when there is none."""
    covered = (
        data.criticality_days.get(day)
        if kind is BulletinKind.CRITICALITY
        else data.vigilance_days.get(day)
    )
    return covered.image_url if covered else None


BULLETIN_DAYS: dict[BulletinKind, tuple[PlaceDay, ...]] = {
    BulletinKind.CRITICALITY: (PlaceDay.TODAY, PlaceDay.TOMORROW),
    BulletinKind.VIGILANCE: tuple(PlaceDay),
}
"""The days each bulletin covers: the criticality bulletin two, the vigilance
bulletin three."""

# DPC previews no map of the day after tomorrow
MAP_DESCRIPTIONS = tuple(
    DpcMapEntityDescription(
        key=f"{kind}_map_{day}",
        translation_key=f"{kind}_map",
        day=day,
        kind=kind,
    )
    for kind, days in BULLETIN_DAYS.items()
    for day in days
    if day in MAP_DAYS[MapSource.DPC]
)

# Drawn or previewed, a map has the same unique ID: changing the source keeps
# the entity, and its ID. Its translation key tells the cards it is drawn.
DRAWN_MAP_DESCRIPTIONS = tuple(
    DpcMapEntityDescription(
        key=f"{kind}_map_{day}",
        translation_key=f"{kind}_drawn_map",
        day=day,
        kind=kind,
    )
    for kind, days in BULLETIN_DAYS.items()
    for day in days
)

LEGEND_DESCRIPTIONS = tuple(
    DpcMapEntityDescription(
        key=f"{kind}_legend_{day}",
        translation_key=f"{kind}_legend",
        day=day,
        kind=kind,
    )
    for kind, days in BULLETIN_DAYS.items()
    for day in days
)


async def async_setup_entry(
    hass: HomeAssistant, entry: DpcConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Setup image platform."""
    coordinator = entry.runtime_data
    maps = Place.of(entry).maps
    entities: list[ImageEntity] = []
    if maps.drawn:
        entities.extend(
            DpcDrawnMapImage(hass, coordinator, entry, description)
            for description in DRAWN_MAP_DESCRIPTIONS
            if description.day in coordinator.days
        )
    else:
        entities.extend(
            DpcMapImage(hass, coordinator, entry, description)
            for description in MAP_DESCRIPTIONS
            if description.day in coordinator.days
        )
    if maps.drawn and maps.legend_entity:
        entities.extend(
            DpcLegendImage(hass, coordinator, entry, description)
            for description in LEGEND_DESCRIPTIONS
            if description.day in coordinator.days
        )
    async_remove_images_not_shown(hass, entry, entities)
    async_add_entities(entities)


@callback
def async_remove_images_not_shown(
    hass: HomeAssistant, entry: ConfigEntry, shown: list[ImageEntity]
) -> None:
    """Remove the maps and legends the options no longer show.

    The legends, when they are no longer entities of their own, and the maps
    of the day after tomorrow, which DPC does not preview: they go rather than
    stay unavailable, like the entities of the days no longer shown.
    """
    unique_ids = {entity.unique_id for entity in shown}
    registry = er.async_get(hass)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            registry_entry.domain == Platform.IMAGE
            and registry_entry.unique_id not in unique_ids
        ):
            registry.async_remove(registry_entry.entity_id)


class DpcMapImage(DpcEntity, ImageEntity):
    """The national map of a bulletin on a day, as DPC previews it.

    The map is downloaded as soon as the day has one, once for every place,
    and kept until the map of the day changes: a new bulletin, or the next
    day. DPC often publishes it blank, and sometimes replaces it later at the
    same address: until a map is downloaded that is not blank, the entity is
    unavailable, so that dashboards leave it out, and every update of the place
    tries again.
    """

    entity_description: DpcMapEntityDescription
    # The previews DPC publishes
    _attr_content_type = "image/png"

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: DpcDataUpdateCoordinator,
        entry: ConfigEntry,
        description: DpcMapEntityDescription,
    ) -> None:
        """Initialize the map of a bulletin on a day."""
        DpcEntity.__init__(self, coordinator, entry, description.day)
        ImageEntity.__init__(self, hass)
        self.entity_description = description
        self._attr_unique_id = f"{entry.unique_id}-{description.key}"
        self.suggest_entity_id(Platform.IMAGE, description.translation_key)
        self._download: asyncio.Task[None] | None = None
        self._show_the_map_of_the_day()

    async def async_added_to_hass(self) -> None:
        """Download the map of the day."""
        await super().async_added_to_hass()
        self._download_the_map()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Show the map of the latest bulletin, or try again to download it."""
        self._show_the_map_of_the_day()
        self._download_the_map()
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        """Return whether the map of the day is downloaded, and not blank.

        After midnight, until DPC publishes the next bulletin, tomorrow has
        none; and DPC often publishes a map blank. Unavailable, the map is not
        shown at all, instead of blank or broken.
        """
        return super().available and self._cached_image is not None

    async def async_image(self) -> bytes | None:
        """Return the map of the day, as downloaded; None without one."""
        return self._cached_image.content if self._cached_image else None

    def _show_the_map_of_the_day(self) -> None:
        """Point to the map of the day, and forget the previous one if it changed."""
        description = self.entity_description
        url = _map_url(self.coordinator.data, description.kind, description.day)
        if url == self._attr_image_url:
            return
        self._attr_image_url = url
        # The address of the map at DPC, for cards that link to it
        self._attr_extra_state_attributes = {ATTR_IMAGE_URL: url} if url else {}
        self._attr_image_last_updated = None
        self._cached_image = None
        if self._download is not None:
            self._download.cancel()
            self._download = None

    @callback
    def _download_the_map(self) -> None:
        """Download the map of the day, unless it is shown or being downloaded."""
        url = self._attr_image_url
        if (
            not isinstance(url, str)
            or self._cached_image is not None
            or (self._download is not None and not self._download.done())
        ):
            return
        self._download = self.coordinator.config_entry.async_create_task(
            self.hass, self._async_download(url), f"{self.entity_id} map"
        )

    async def _async_download(self, url: str) -> None:
        """Show the map at an address, unless DPC publishes it blank."""
        try:
            image = await async_get_bulletins(self.hass).preview(url)
        except DpcError as err:
            # Tried again at the next update of the place
            LOGGER.debug("The map %s cannot be downloaded: %s", url, err)
            return
        if image is None:
            LOGGER.debug("The map %s is blank, until DPC replaces it", url)
            return
        self._cached_image = Image(self.content_type, image)
        self._attr_image_last_updated = dt_util.utcnow()
        self.async_write_ha_state()


class _DpcDrawingImage(DpcEntity, ImageEntity):
    """An image of the map of a bulletin on a day, drawn for the place, as SVG.

    Drawn when the place reads a new bulletin or starts a new day, once for
    the map and its legend (see :meth:`DpcBulletins.drawing`), framed as the
    options of the place choose, in the language of Home Assistant.
    Unavailable while the bulletin does not cover the day.
    """

    entity_description: DpcMapEntityDescription
    _attr_content_type = "image/svg+xml"

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: DpcDataUpdateCoordinator,
        entry: ConfigEntry,
        description: DpcMapEntityDescription,
    ) -> None:
        """Initialize the image of a map drawn for the place."""
        DpcEntity.__init__(self, coordinator, entry, description.day)
        ImageEntity.__init__(self, hass)
        self.entity_description = description
        self._attr_unique_id = f"{entry.unique_id}-{description.key}"
        self.suggest_entity_id(Platform.IMAGE, description.translation_key)
        self._place = Place.of(entry)
        # Kept here: the entity has no hass until it is added
        self._bulletins = async_get_bulletins(hass)
        self._language = Language.of(hass.config.language) or Language.ENGLISH
        self._drawn: tuple[str, DrawnMap] | None = None
        """The bulletin and the map the drawing is asked for."""
        self._drawing: MapDrawing | None = None
        self._draw: asyncio.Task[None] | None = None

    async def async_added_to_hass(self) -> None:
        """Draw the map of the day."""
        await super().async_added_to_hass()
        self._draw_the_map_of_the_day()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Draw the map of the latest bulletin, if it changed."""
        self._draw_the_map_of_the_day()
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        """Return whether the bulletin covers the day, and its map is drawn."""
        return super().available and self._drawing is not None

    def drawn_map(self, frame: MapFrame) -> DrawnMap | None:
        """Return the map of the day around the place in a frame; None uncovered."""
        description = self.entity_description
        data = self.coordinator.data
        covered = (
            data.criticality_days.get(description.day)
            if description.kind is BulletinKind.CRITICALITY
            else data.vigilance_days.get(description.day)
        )
        if covered is None:
            return None
        return DrawnMap(
            description.kind,
            covered.date,
            self._place.location,
            frame,
            self._place.radius_km
            if description.kind is BulletinKind.VIGILANCE
            else None,
        )

    @callback
    def _draw_the_map_of_the_day(self) -> None:
        """Ask for the map of the day, unless it is the one drawn or being drawn."""
        kind = self.entity_description.kind
        bulletin_id = self._bulletins.sketch_id(kind)
        drawn_map = self.drawn_map(self._place.maps.frame)
        drawn = (
            (bulletin_id, drawn_map)
            if bulletin_id is not None and drawn_map is not None
            else None
        )
        if drawn == self._drawn:
            return
        self._drawn = drawn
        if self._draw is not None:
            self._draw.cancel()
            self._draw = None
        if drawn is None:
            self._drawing = None
            self._attr_image_last_updated = None
            return
        self._draw = self.coordinator.config_entry.async_create_task(
            self.hass, self._async_draw(drawn[1]), f"{self.entity_id} drawing"
        )

    async def _async_draw(self, drawn_map: DrawnMap) -> None:
        """Show the map drawn from the latest bulletin."""
        self._drawing = await self._bulletins.drawing(drawn_map)
        self._attr_image_last_updated = dt_util.utcnow()
        self.async_write_ha_state()


class DpcDrawnMapImage(_DpcDrawingImage):
    """The map of a bulletin on a day, drawn for the place.

    Framed on Italy, the region, the province or the zone of the bulletin
    around the place, as its options choose, with its marker, its legend if
    they choose it and, on the vigilance map, the radius of the phenomena. The
    map card draws it in another frame or without its legend with
    :meth:`async_image_in`.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: DpcDataUpdateCoordinator,
        entry: ConfigEntry,
        description: DpcMapEntityDescription,
    ) -> None:
        """Initialize the drawn map of a bulletin on a day."""
        super().__init__(hass, coordinator, entry, description)
        # The ID of the preview: the same entity, whichever the source
        self.suggest_entity_id(Platform.IMAGE, f"{description.kind}_map")
        maps = self._place.maps
        # The map card overrides them, and its editor shows them
        self._attr_extra_state_attributes = {
            ATTR_FRAME: str(maps.frame),
            ATTR_LEGEND: maps.legend,
        }

    @property
    def maps(self) -> MapStyle:
        """Return how the place shows its maps, which the map card can override."""
        return self._place.maps

    async def async_image(self) -> bytes | None:
        """Return the map of the day, as SVG; None without one."""
        if self._drawing is None:
            return None
        legend = self._language if self._place.maps.legend else None
        return self._drawing.svg(legend, shown_height=self._place.maps.height).encode()

    async def async_image_in(
        self, frame: MapFrame, legend: Language | None
    ) -> bytes | None:
        """Return the map of the day in a frame, as SVG; None without one.

        For the map card, which can frame it otherwise than the place and
        leave out its legend, or show it in the language of the user.
        """
        if (drawn_map := self.drawn_map(frame)) is None:
            return None
        drawing = await self._bulletins.drawing(drawn_map)
        if drawing is None:
            return None
        return drawing.svg(legend, shown_height=self._place.maps.height).encode()


class DpcLegendImage(_DpcDrawingImage):
    """The legend of the drawn map of a bulletin on a day, as an entity.

    For dashboards that show it apart from the map, in a card of its own. It
    lists only what the map shows; unavailable when the map shows nothing to
    list.
    """

    @property
    def available(self) -> bool:
        """Return whether the map of the day is drawn, with something to list."""
        return super().available and _has_legend(self._drawing)

    async def async_image(self) -> bytes | None:
        """Return the legend of the map of the day, as SVG; None without one."""
        if not _has_legend(self._drawing):
            return None
        assert self._drawing is not None
        return self._drawing.legend_svg(self._language, width=LEGEND_WIDTH).encode()


def _has_legend(drawing: MapDrawing | None) -> bool:
    """Return whether a drawn map shows anything its legend lists."""
    return drawing is not None and any(
        (drawing.levels, drawing.risks, drawing.precipitation, drawing.phenomena)
    )
