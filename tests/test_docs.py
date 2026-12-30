"""The pages in docs/: every link, heading and picture that they name exists, and so does every page that the program, the tools and the setups name."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
DOCS = ROOT / "docs"
FENCE = re.compile(r"^```.*?^```", re.M | re.S)


def anchors(text: str) -> set[str]:
    """The names that GitHub gives to the headings: small letters, without punctuation, - for each space, -1 and so on for the same again. And those set by hand."""
    found, seen = set(re.findall(r'<a id="([^"]+)"', text)), {}
    for heading in re.findall(r"^#{1,6} +(.+?) *$", FENCE.sub("", text), re.M):
        words = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).replace("`", "").replace("*", "").strip().lower()
        name = re.sub(r"[^\w\- ]", "", words).replace(" ", "-")
        found.add(f"{name}-{seen[name]}" if name in seen else name)
        seen[name] = seen.get(name, 0) + 1
    return found


def problems(page: Path) -> list[str]:
    wrong = []
    text = re.sub(r"`[^`\n]*`", "", FENCE.sub("", page.read_text(encoding="utf-8")))
    for link in re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r"(?:src|srcset|href)=\"([^\"]+)\"", text):
        if re.match(r"[a-z]+:", link):
            continue
        file, _, heading = link.partition("#")
        target = (page.parent / file).resolve() if file else page
        if not target.exists():
            wrong.append(f"{page.relative_to(ROOT)}: {link}: no such file")
        elif heading and target.suffix == ".md" and heading not in anchors(target.read_text(encoding="utf-8")):
            wrong.append(f"{page.relative_to(ROOT)}: {link}: no such heading")
    return wrong


def test_names_of_headings():
    text = "# A page\n## Main and Listeners, 2.5 mm\n### *Try it…*\n## A page\n```\n# no heading\n```\n"
    assert anchors(text) == {"a-page", "main-and-listeners-25-mm", "try-it", "a-page-1"}


def test_links_of_all_pages():
    pages = [ROOT / "README.md", *sorted(DOCS.glob("**/*.md")), *sorted((ROOT / "rigs").glob("**/*.md")),
             *sorted((ROOT / "keller-lab-setups").glob("**/*.md"))]
    wrong = [w for page in pages for w in problems(page)]
    assert not wrong, "\n".join(wrong)


def test_every_page_can_be_reached_from_the_first():
    seen, todo = set(), [DOCS / "README.md"]
    while todo:
        page = todo.pop()
        if page in seen or not page.is_file():
            continue
        seen.add(page)
        links = re.findall(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)", page.read_text(encoding="utf-8"))
        todo += [(page.parent / link).resolve() for link in links if ":" not in link]
    lost = [str(p.relative_to(ROOT)) for p in DOCS.glob("**/*.md") if p not in seen]
    assert not lost, f"No page leads to {lost}: add them to docs/README.md"


def test_pages_that_the_code_names():
    files = subprocess.run(["git", "ls-files", "src", "tools", "devices", "rigs", "keller-lab-setups", "firmware", "tests"], cwd=ROOT, capture_output=True, text=True)
    if files.returncode:
        pytest.skip("not a git checkout")
    wrong = []
    for file in files.stdout.splitlines():
        path = ROOT / file
        if path.suffix not in (".py", ".yaml", ".md", ".ino", ".h", ".cpp") or not path.is_file():
            continue
        for page in re.findall(r"(?<![\w/.-])docs/([\w/-]+\.md)", path.read_text(encoding="utf-8")):
            if not (DOCS / page).is_file():
                wrong.append(f"{file}: docs/{page}")
    assert not wrong, "\n".join(wrong)


def test_words_for_who_is_recorded():
    """Human EEG and human recordings, not "of people"; who is recorded is the participant."""
    old = re.compile(r"\b(EEG|recordings|fMRI|videos?) (of|from) (people|a person)\b|\bstimuli for (people|a person)\b|\bamplifiers? for people\b", re.IGNORECASE)
    found = [f"{page.relative_to(ROOT)}: {m.group()}" for page in [ROOT / "README.md", *sorted(DOCS.glob("**/*.md"))]
             for m in old.finditer(page.read_text(encoding="utf-8"))]
    assert not found, "\n".join(found)
