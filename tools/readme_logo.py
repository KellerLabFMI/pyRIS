"""Puts the opening iris of the program (src/pyris/gui/iris.py) into the two pictures at the top of the README.

    uv run python tools/readme_logo.py

The name beside the iris stays as it is in the files. The pictures move by themselves, without a script, which GitHub would not run: the iris opens,
stays open, closes and opens again. Who has asked their system for less motion sees it open and still.
"""

from __future__ import annotations

import re
from pathlib import Path

from pyris.gui import iris

LOGO = Path(__file__).parents[1] / "docs" / "logo"
# File: background of GitHub, faint and bright lines
COLORS = {"pyris-light-background.svg": ("#fff", "#8A76D2", "#6450B0"), "pyris-dark-background.svg": ("#0d1117", "#806BCB", "#9A86E0")}
SCALE, MIDDLE = 0.490228, (83.325, 67.063)  # of the iris in the picture
VIEW = (27, 11, 377, 112)  # room for the closed iris, whose lines reach further out than those of the logo, and as much on the right
CYCLE, MOVE = 12.0, 1.0  # s: from one opening to the next, and for opening or closing


def line(outwards: float) -> str:
    """The outline of iris._line: along x, with its pin at 0."""
    half, tip = iris.WIDTH / 2, iris.POINT - iris.PINS
    return f"M{-iris.PINS} 0L{tip} {-half}H{outwards:.2f}a{half} {half} 0 0 1 0 {iris.WIDTH}H{tip}z"


def moving(background: str, faint: str, bright: str) -> str:
    percent = 100 * MOVE / CYCLE
    ease = "animation-timing-function:cubic-bezier(.37,0,.63,1)"

    def frames(name: str, closed: float, opened: float) -> str:
        return (f"@keyframes {name}{{0%,100%{{transform:rotate({closed}deg);{ease}}}{percent:.2f}%{{transform:rotate({opened}deg)}}"
                f"{100 - percent:.2f}%{{transform:rotate({opened}deg);{ease}}}}}")

    style = (f".ring,.l{{transform-origin:0 0;animation:{CYCLE:g}s infinite}}.ring{{animation-name:ring}}"
             f".l{{transform:rotate({-iris.SLANT}deg);animation-name:line;fill:{faint};stroke:{background};stroke-width:{iris.EDGE}}}.b{{fill:{bright}}}"
             + frames("ring", iris.TURN, 0) + frames("line", 0, -iris.SLANT) + "@media (prefers-reduced-motion:reduce){.ring,.l{animation:none}}")
    lines = iris.lines()
    defs = "".join(f'<g id="i{i}" transform="rotate({pin:g}) translate({iris.PINS})"><path class="l{" b" if light else ""}" d="{line(out)}"/></g>'
                   for i, (pin, out, light) in enumerate(lines))
    # Painted in quarters, as in iris.paint_logo. There the order is that of the moment; here one order has to do for the whole movement,
    # that of its middle: what is wrong by it lies on the opposite side of the quarter, out of its sight.
    quarters = ""
    shift = (iris.TURN - iris.SLANT / 2) / 2
    for quarter in range(4):
        x, y = (0 if quarter in (0, 3) else -iris.TILE), (0 if quarter < 2 else -iris.TILE)
        order = sorted(range(len(lines)), key=lambda i: (lines[i][0] + shift - 90 * quarter - 45 + 180) % 360)
        defs += f'<clipPath id="q{quarter}"><path d="M{x} {y}h{iris.TILE}v{iris.TILE}h{-iris.TILE}z"/></clipPath>'
        quarters += f'<g clip-path="url(#q{quarter})"><g class="ring">' + "".join(f'<use href="#i{i}"/>' for i in order) + "</g></g>"
    return f'<g id="iris" transform="translate({MIDDLE[0]} {MIDDLE[1]}) scale({SCALE})"><style>{style}</style><defs>{defs}</defs>{quarters}</g><!-- iris -->'


def draw(text: str, colors: tuple[str, str, str]) -> str:
    """The picture with a new iris in place of the one it has, moving or not."""
    old = r'<g id="iris".*?</g><!-- iris -->' if '<g id="iris"' in text else r'<g transform="matrix\(0\.490228, .*?</g>'
    text, found = re.subn(old, lambda _: moving(*colors), text, count=1, flags=re.DOTALL)
    assert found == 1
    x, y, w, h = VIEW
    return re.sub(r'width="\d+" height="\d+" viewBox="[^"]*"', f'width="{w}" height="{h}" viewBox="{x} {y} {w} {h}"', text, count=1)


def main() -> None:
    for name, colors in COLORS.items():
        path = LOGO / name
        path.write_text(draw(path.read_text(encoding="utf-8"), colors), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
