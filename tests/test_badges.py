"""The badges of the README (tools/badges.py)."""

import re
import sys
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import badges

sys.path.remove(str(ROOT / "tools"))  # its folder deeplabcut would pass for the package of that name in other tests


def test_the_pictures_are_up_to_date_and_in_the_readme():
    """If this fails after a change of pyproject.toml or of a badge: python tools/badges.py"""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    drawn = badges.fixed()
    for name, picture in drawn.items():
        assert (badges.FOLDER / name).read_text(encoding="utf-8") == picture, name
        assert f"(docs/badges/{name})" in readme
    assert {p.name for p in badges.FOLDER.iterdir()} == set(drawn)


def test_every_picture_is_valid_and_says_its_text_in_words():
    for name, picture in badges.fixed().items():
        label, value = (t.text for t in ElementTree.fromstring(picture).iter("{http://www.w3.org/2000/svg}text"))
        assert f'aria-label="{label}: {value}"' in picture, name
        assert f"[![{label}: {value}](docs/badges/{name})]" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_special_characters_do_not_break_a_picture():
    texts = [t.text for t in ElementTree.fromstring(badges.badge("a & b", '< "1"')).iter() if t.text]
    assert texts == ["a & b", '< "1"']


def test_the_links_of_the_badges_lead_somewhere():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    links = re.findall(r"\(docs/badges/[^)]+\)\]\(([^)]+)\)", readme)
    assert len(links) == len(badges.fixed())
    for link in links:
        page, _, heading = link.partition("#")
        text = (ROOT / page).read_text(encoding="utf-8") if page else readme
        headings = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^#+ (.+)$", text, re.MULTILINE)}
        assert not heading or heading in headings, link
