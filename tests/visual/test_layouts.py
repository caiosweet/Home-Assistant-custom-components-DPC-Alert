"""The layout of the dashboard on the screens of phones, tablets and desktops.

For each width of ``devices.py``, each state of the sidebar and each pointer,
the sections of a place must take every column the sections view of Home
Assistant has there, up to four with a mouse and three on a touch screen (a
tablet zoomed out, as wide as a laptop, too), without a hole and without a
section wider than the view, and with today across two columns when the view
has four, or on a three-column touch screen when tomorrow is not shown. The
day after tomorrow joins the place section when today spans two. The tiles,
two by two in a column, may cut their names short, as Home Assistant does.
"""

from __future__ import annotations

from typing import Any, Final

from homeassistant.core import HomeAssistant
from playwright.async_api import Browser, Page
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.dpc.const import CONF_DAYS
from tests import setup_integration
from tests.visual import HEIGHT, IPAD_ZOOMED, opened
from tests.visual.devices import screens
from tests.visual.test_dashboard import ROMA

pytestmark = pytest.mark.visual

SIDEBARS: Final = ["docked", "auto", "always_hidden"]
"""The states of the sidebar (``dockedSidebar``): open, collapsed to its
icons, hidden, as in kiosk mode."""

POINTERS: Final = {"mouse": False, "touch": True}
"""The main pointers of a screen: whether it is a finger (``(pointer: coarse)``)."""

COLUMN_MIN_WIDTH: Final = 320
"""The narrowest column of a sections view (hui-sections-view.ts)."""

COLUMN_GAP: Final = 32
"""The gap between the columns of a sections view, and at its edges."""

NARROW_COLUMN_GAP: Final = 8
"""That gap up to 600 px (hui-sections-view.ts)."""

NARROW_SCREEN: Final = 600
"""The widest screen with the narrow gap."""

MAX_COLUMNS: Final = 4
"""The most columns of the view of a place (``MAX_COLUMNS``)."""

TOUCH_MAX_COLUMNS: Final = 3
"""The most columns on a touch screen (``TOUCH_MAX_COLUMNS``), as the
dashboards of Home Assistant."""

WIDE_DAY_COLUMN_SPAN: Final = 2
"""The columns today takes on a wide screen (``WIDE_DAY_COLUMN_SPAN``)."""

LAYOUT_MS: Final = 300
"""The time the view takes to lay its sections out again after a resize, in
milliseconds: the screen conditions and the columns follow the window."""

MEASURE = """() => {
  const find = (root) => {
    for (const element of root.querySelectorAll("*")) {
      if (element.tagName === "HUI-SECTIONS-VIEW") return element;
      const inside = element.shadowRoot && find(element.shadowRoot);
      if (inside) return inside;
    }
    return null;
  };
  const view = find(document);
  const wrapper = view.shadowRoot.querySelector(".wrapper");
  return {
    width: view.getBoundingClientRect().width,
    spans: view.sections
      .filter((section) => !section.hidden)
      .map((section) => section.config.column_span ?? 1),
    columns: Number(getComputedStyle(wrapper).getPropertyValue("--column-count")),
    overflow: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""
"""Measure the sections view: its width, the columns of its visible sections,
the columns it shows, and how far the page overflows the window."""


def available_columns(width: float, screen: int, most: int) -> int:
    """Return the columns of a sections view of a width, as Home Assistant does."""
    gap = NARROW_COLUMN_GAP if screen <= NARROW_SCREEN else COLUMN_GAP
    columns = int((width - 2 * gap + gap) // (COLUMN_MIN_WIDTH + gap))
    return max(1, min(columns, most))


def problems_of(
    layout: dict[str, Any], screen: int, touch: bool, has_tomorrow: bool = True
) -> list[str]:
    """Return what is wrong with the layout of the sections at a screen width."""
    most = TOUCH_MAX_COLUMNS if touch else MAX_COLUMNS
    available = available_columns(layout["width"], screen, most)
    spans: list[int] = layout["spans"]
    problems = []
    if layout["columns"] != available:
        problems.append(f"{layout['columns']} of {available} columns")
    if any(span > available for span in spans):
        problems.append(f"sections of {spans} columns in {available}")
    wide_day = WIDE_DAY_COLUMN_SPAN in spans
    should_be_wide = (not touch and available == MAX_COLUMNS) or (
        touch and not has_tomorrow and available == TOUCH_MAX_COLUMNS
    )
    if should_be_wide and not wide_day:
        problems.append(f"today in one of {available} columns")
    if not should_be_wide and wide_day:
        problems.append(f"today across two of {available} columns")
    # The sections fill each row in turn: a section that does not fit leaves a
    # hole, and starts the next row
    free = available
    for span in spans:
        if span > free:
            if free:
                problems.append(f"a hole of {free} columns before a section of {span}")
            free = available
        free -= span
    if layout["overflow"] > 0:
        problems.append(f"{layout['overflow']} px wider than the screen")
    return problems


async def measured(page: Page, width: int) -> dict[str, Any]:
    """Resize the window to a width, and measure its sections view."""
    await page.set_viewport_size({"width": width, "height": HEIGHT})
    await page.wait_for_timeout(LAYOUT_MS)
    layout: dict[str, Any] = await page.evaluate(MEASURE)
    return layout


@pytest.mark.parametrize("entry_options", [ROMA])
@pytest.mark.parametrize("pointer", POINTERS)
@pytest.mark.parametrize("sidebar", SIDEBARS)
async def test_every_screen(
    hass: HomeAssistant,
    frontend_url: str,
    browser: Browser,
    token: str,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    sidebar: str,
    pointer: str,
) -> None:
    """Roma, with every day, its maps and the phenomena nearby, on every screen."""
    await setup_integration(hass, mock_config_entry)
    touch = POINTERS[pointer]
    widths = screens()

    problems = []
    async with opened(
        browser,
        frontend_url,
        "/lovelace/roma",
        token,
        max(widths),
        stored={"dockedSidebar": sidebar},
        touch=touch,
    ) as page:
        # The strategy asks the browser for its pointer as it builds the view
        assert await page.evaluate("matchMedia('(pointer: coarse)').matches") is touch
        for width, names in widths.items():
            layout = await measured(page, width)
            problems += [
                f"{width} px ({names[0]}…): {problem}"
                for problem in problems_of(layout, width, touch)
            ]

    assert not problems, "\n".join(problems)


@pytest.mark.parametrize(
    "entry_options", [{**ROMA, CONF_DAYS: ["today", "aftertomorrow"]}]
)
@pytest.mark.parametrize("sidebar", SIDEBARS)
async def test_touch_layout_without_tomorrow(
    hass: HomeAssistant,
    frontend_url: str,
    browser: Browser,
    token: str,
    mock_config_entry: MockConfigEntry,
    mock_dpc: AiohttpClientMocker,
    sidebar: str,
) -> None:
    """Today spans two columns on an iPad when tomorrow is not shown."""
    await setup_integration(hass, mock_config_entry)

    async with opened(
        browser,
        frontend_url,
        "/lovelace/roma",
        token,
        IPAD_ZOOMED,
        stored={"dockedSidebar": sidebar},
        touch=True,
    ) as page:
        assert await page.evaluate("matchMedia('(pointer: coarse)').matches")
        layout = await measured(page, IPAD_ZOOMED)

    problems = problems_of(layout, IPAD_ZOOMED, touch=True, has_tomorrow=False)
    assert not problems, "\n".join(problems)
