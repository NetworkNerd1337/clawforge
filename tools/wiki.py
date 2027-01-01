#!/usr/bin/env python3
"""Write the GitHub wiki from README.md and docs/. The wiki workflow runs this on main.

    git clone https://github.com/NetworkNerd1337/clawforge.wiki.git ../clawforge.wiki
    python3 tools/wiki.py ../clawforge.wiki

Edit the guides in docs/ and run this again. Changes made in the wiki itself are overwritten.
"""
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = "https://github.com/NetworkNerd1337/clawforge/blob/main/"
GROUPS = [
    ("Use it", ["GETTING-STARTED", "VIRTUAL-MACHINE", "CONFIGURATION", "USING", "PROFILES-AND-SKILLS", "TROUBLESHOOTING"]),
    ("Operate it", ["UPDATES", "SECURITY", "RECOVERY"]),
    ("Build it", ["ARCHITECTURE", "BUILD-REFERENCE", "PORTING", "DEVELOPMENT"]),
]


def title(name):
    return (REPO / f"docs/{name}.md").read_text().split("\n", 1)[0].removeprefix("# ")


def page(name):
    return re.sub(r"[^A-Za-z0-9]+", "-", title(name)).strip("-")


def convert(text, names):
    def link(match):
        label, target, anchor = match[1], match[2], match[3] or ""
        name = Path(target).stem
        if name in names:
            return f"[{label}]({page(name)}{anchor})"
        return f"[{label}]({SOURCE}{target.removeprefix('../')}{anchor})"
    text = re.sub(r"(!\[[^\]]*\])\((?:docs/)?(images/[^)]+)\)", r"\1(\2)", text)
    return re.sub(r"(?<!!)\[([^\]]+)\]\((?!https?://|#)([^)#\s]+)(#[^)]*)?\)", link, text)


def main():
    if len(sys.argv) != 2 or not (Path(sys.argv[1]) / ".git").exists():
        sys.exit(__doc__)
    wiki = Path(sys.argv[1])
    names = [name for _, group in GROUPS for name in group]
    missing = {path.stem for path in (REPO / "docs").glob("*.md")} ^ set(names)
    if missing:
        sys.exit(f"GROUPS and docs/ differ: {sorted(missing)}")
    for name in names:
        # GitHub shows the page name as the heading, so the first line would appear twice.
        body = (REPO / f"docs/{name}.md").read_text().split("\n", 1)[1].lstrip()
        (wiki / f"{page(name)}.md").write_text(convert(body, names))
    (wiki / "Home.md").write_text(convert((REPO / "README.md").read_text().split("\n", 1)[1].lstrip(), names))
    shutil.copytree(REPO / "docs/images", wiki / "images", dirs_exist_ok=True)
    lines = ["**[Home](Home)**"]
    for heading, group in GROUPS:
        lines += ["", f"**{heading}**", ""] + [f"- [{title(name)}]({page(name)})" for name in group]
    (wiki / "_Sidebar.md").write_text("\n".join(lines) + "\n")
    (wiki / "_Footer.md").write_text(f"These pages come from [docs/]({SOURCE.replace('/blob/', '/tree/')}docs) in the repository. Change them there.\n")
    print(f"wrote {len(names) + 3} pages")


if __name__ == "__main__":
    main()
