"""The screens the layouts of the dashboard are checked on.

The devices of the emulation of Chrome DevTools, as its list names them, with
their screen in portrait (front_end/models/emulation/EmulatedDevices.ts of
devtools-frontend, read on 2026-12-10), and the desktop screens it does not
have. Each is checked in both orientations.
"""

from __future__ import annotations

from typing import Final

CHROME_DEVICES: Final[list[tuple[str, int, int]]] = [
    ("iPhone SE", 375, 667),
    ("iPhone XR", 414, 896),
    ("iPhone 12 Pro", 390, 844),
    ("iPhone 14", 390, 844),
    ("iPhone 14 Plus", 428, 926),
    ("iPhone 14 Pro", 393, 852),
    ("iPhone 14 Pro Max", 430, 932),
    ("iPhone 15", 393, 852),
    ("iPhone 15 Plus", 430, 932),
    ("iPhone 15 Pro", 393, 852),
    ("iPhone 15 Pro Max", 430, 932),
    ("iPhone 16e", 390, 844),
    ("iPhone 16", 393, 852),
    ("iPhone 16 Plus", 430, 932),
    ("iPhone 16 Pro", 402, 874),
    ("iPhone 16 Pro Max", 440, 956),
    ("Pixel 7", 412, 915),
    ("Pixel 8", 412, 915),
    ("Pixel 8 Pro", 448, 997),
    ("Pixel 8a", 412, 915),
    ("Pixel 9", 412, 924),
    ("Pixel 9 Pro", 427, 952),
    ("Pixel 9 Pro XL", 448, 997),
    ("Pixel 10", 412, 924),
    ("Samsung Galaxy S8+", 360, 740),
    ("Samsung Galaxy S20 Ultra", 412, 915),
    ("Surface Pro 7", 912, 1368),
    ("iPad Mini", 768, 1024),
    ("iPad Pro 13", 1032, 1376),
    ("Surface Pro 10", 960, 1440),
    ("Surface Duo", 540, 720),
    ("Samsung Galaxy A55", 360, 800),
    ("Pixel 9 Pro Fold", 412, 922),
    ("Galaxy Z Fold 6", 412, 968),
    ("Galaxy Z Fold 5", 344, 882),
    ("Asus Zenbook Fold", 853, 1280),
    ("Samsung Galaxy A51/71", 412, 914),
    ("Nest Hub Max", 1280, 800),
    ("Galaxy Tab S4", 712, 1138),
    ("JioPhone 2", 240, 320),
    ("Laptop with touch", 950, 1280),
    ("Laptop with HiDPI screen", 900, 1440),
    ("Laptop with MDPI screen", 800, 1280),
    ("Moto G4", 360, 640),
    ("Moto G Power", 412, 823),
    ("Facebook on Android", 412, 892),
]
"""Each device of Chrome DevTools: its name, and its width and height in
portrait, in CSS pixels."""

DESKTOPS: Final[list[tuple[str, int, int]]] = [
    ("Full HD screen", 1920, 1080),
    ("4K screen at 150%", 2560, 1440),
    ("4K screen", 3840, 2160),
]
"""The desktop screens, in landscape: a 4K screen at the scale of Windows by
default (150%), and at 100%."""

ZOOMED: Final[list[tuple[str, int, int]]] = [
    ("iPad Air at 75%", round(820 / 0.75), round(1180 / 0.75)),
]
"""The tablets zoomed out in Safari, in portrait: an iPad Air (820 x 1180) at
75% is as wide as a laptop in landscape, 1573 px, yet still a touch screen."""


def screens() -> dict[int, list[str]]:
    """Return the widths to check, each with the screens that have it."""
    widths: dict[int, list[str]] = {}
    for name, width, height in CHROME_DEVICES + ZOOMED:
        widths.setdefault(width, []).append(f"{name} (portrait)")
        widths.setdefault(height, []).append(f"{name} (landscape)")
    for name, width, _height in DESKTOPS:
        widths.setdefault(width, []).append(name)
    return dict(sorted(widths.items()))
