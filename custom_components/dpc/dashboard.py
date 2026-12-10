"""The DPC Alert dashboard and card, offered by the frontend of Home Assistant.

The dashboard is a strategy (frontend/dpc-dashboard.js): a script the frontend
runs to build the dashboard from the DPC entities, with native cards only. The
card (frontend/dpc-card.js) shows the alert and the precipitation of the days
of a place, with the helpers of the strategy. The integration serves both and
has the frontend load them, so the dashboard is listed under Community
dashboards, and the card in the card picker, as soon as the integration is
installed.

The map card shows the previews of DPC with their legend, which DPC does not
draw: aiodpc draws it, in the language of the user, served here.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Final

from aiodpc import BulletinKind, Language
from aiodpc.drawing import draw_legend
from aiohttp import web
from homeassistant.components import frontend

# Recent versions define it in another module of http and re-export it without
# declaring it; importing it from http works in every supported version
from homeassistant.components.http import (  # type: ignore[attr-defined]
    HomeAssistantView,
    StaticPathConfig,
)
from homeassistant.core import HomeAssistant

from .const import (
    FRONTEND_MODULES,
    FRONTEND_URL,
    LEGEND_MAX_AGE,
    LEGEND_URL,
    LEGEND_WIDTH,
)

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
    hass.http.register_view(DpcLegendView())
    for module in FRONTEND_MODULES:
        frontend.add_extra_js_url(hass, f"{FRONTEND_URL}/{module}")


@cache
def legend(kind: BulletinKind, language: Language) -> bytes:
    """Return the legend of the map of a bulletin in a language, as SVG.

    Drawn once: a few kilobytes, two kinds in the languages of aiodpc.
    """
    return draw_legend(kind, language, width=LEGEND_WIDTH).encode()


class DpcLegendView(HomeAssistantView):
    """The legend of the maps of a bulletin, in a language, for the map card.

    Without authentication, as the modules of the frontend: the browser loads
    it as a picture, which carries no token, and it tells nothing of the
    places. A language aiodpc does not speak gives the legend in English.
    """

    url = f"{LEGEND_URL}/{{kind}}/{{language}}.svg"
    name = "api:dpc:legend"
    requires_auth = False

    async def get(self, request: web.Request, kind: str, language: str) -> web.Response:
        """Return the legend of the maps of a bulletin, in a language."""
        try:
            bulletin = BulletinKind(kind)
        except ValueError as err:
            raise web.HTTPNotFound from err
        return web.Response(
            body=legend(bulletin, Language.of(language) or Language.ENGLISH),
            content_type="image/svg+xml",
            headers={"Cache-Control": f"public, max-age={LEGEND_MAX_AGE}, immutable"},
        )
