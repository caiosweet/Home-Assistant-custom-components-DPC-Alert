"""The DPC Alert dashboard and card, offered by the frontend of Home Assistant.

The dashboard is a strategy (frontend/dpc-dashboard.js): a script the frontend
runs to build the dashboard from the DPC entities, with native cards only. The
card (frontend/dpc-card.js) shows the alert and the precipitation of the days
of a place, with the helpers of the strategy. The integration serves both and
has the frontend load them, so the dashboard is listed under Community
dashboards, and the card in the card picker, as soon as the integration is
installed.

The map card can show a map drawn for a place otherwise than the place does:
in another frame, without its legend, or with it in the language of the user.
Those maps are served here, to whoever may see the map entity.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from aiodpc import Language, MapFrame
from aiohttp import hdrs, web
from homeassistant.components import frontend

# Recent versions define it in another module of http and re-export it without
# declaring it; importing it from http works in every supported version
from homeassistant.components.http import (  # type: ignore[attr-defined]
    KEY_AUTHENTICATED,
    KEY_HASS,
    HomeAssistantView,
    StaticPathConfig,
)
from homeassistant.components.image.const import DATA_COMPONENT
from homeassistant.core import HomeAssistant

from .const import DRAWN_MAP_URL, FRONTEND_MODULES, FRONTEND_URL
from .image import DpcDrawnMapImage

FRONTEND_DIRECTORY: Final = Path(__file__).parent / "frontend"
"""The modules of the frontend: JavaScript without dependencies or build."""


async def async_offer_the_frontend(hass: HomeAssistant) -> None:
    """Serve the dashboard strategy and the card, and have the frontend load them.

    Only when the frontend runs: without it there is nothing to offer.
    """
    if "frontend" not in hass.config.components:
        return
    await hass.http.async_register_static_paths(
        [StaticPathConfig(FRONTEND_URL, str(FRONTEND_DIRECTORY))]
    )
    hass.http.register_view(DpcDrawnMapView())
    for module in FRONTEND_MODULES:
        frontend.add_extra_js_url(hass, f"{FRONTEND_URL}/{module}")


class DpcDrawnMapView(HomeAssistantView):
    """A map drawn for a place, framed and with the legend the map card asks for.

    ``frame`` is a frame of aiodpc, ``legend`` 1 or 0 for with or without
    its legend, and ``language`` the language of the legend; each left out is
    that of the place, or of Home Assistant. As the map entity, with the access
    token of its state when the browser loads it as a picture.
    """

    url = f"{DRAWN_MAP_URL}/{{entity_id}}"
    name = "api:dpc:drawn_map"
    requires_auth = False

    async def get(self, request: web.Request, entity_id: str) -> web.Response:
        """Return the drawn map of a map entity, as SVG."""
        hass = request.app[KEY_HASS]
        component = hass.data.get(DATA_COMPONENT)
        entity = component.get_entity(entity_id) if component is not None else None
        if not isinstance(entity, DpcDrawnMapImage):
            raise (
                web.HTTPNotFound if request[KEY_AUTHENTICATED] else web.HTTPUnauthorized
            )
        if not (
            request[KEY_AUTHENTICATED]
            or request.query.get("token") in entity.access_tokens
        ):
            # As Home Assistant answers for its pictures: only a request with
            # credentials is a failed login, not a picture with an old token
            if hdrs.AUTHORIZATION in request.headers:
                raise web.HTTPUnauthorized
            raise web.HTTPForbidden
        maps = entity.maps
        try:
            frame = MapFrame(request.query.get("frame", maps.frame))
        except ValueError as err:
            raise web.HTTPBadRequest from err
        language = (
            Language.of(request.query.get("language", hass.config.language))
            or Language.ENGLISH
        )
        legend = request.query.get("legend", "1" if maps.legend else "0") == "1"
        image = await entity.async_image_in(frame, language if legend else None)
        if image is None:
            raise web.HTTPNotFound
        return web.Response(
            body=image,
            content_type="image/svg+xml",
            # It changes with each bulletin, and shows where the place is
            headers={hdrs.CACHE_CONTROL: "private, no-cache"},
        )
