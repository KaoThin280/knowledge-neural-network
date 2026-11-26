"""Check local Markdown links and the repository's simple skill headers."""

from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
errors = []
documents = sorted(ROOT.rglob("*.md"))
skills = sorted((ROOT / ".agents/skills").glob("*/SKILL.md"))
for path in documents:
    content = path.read_text(encoding="utf-8-sig")
    prose = re.sub(r"^```.*?^```[^\n]*", "", content, flags=re.M | re.S)
    for target in re.findall(r"\]\(([^)\n]+)\)", prose):
        url = urlsplit(target.strip("<>"))
        if url.scheme or url.netloc or not url.path:
            continue
        if not (path.parent / unquote(url.path)).exists():
            errors.append(f"{path.relative_to(ROOT)} -> {target}")

for path in skills:
    content = path.read_text(encoding="utf-8-sig")
    header = re.match(r"\A---\n(.+?)\n---\n", content, re.S)
    fields = dict(re.findall(r"^(name|description): (.+)$", header[1], re.M)) if header else {}
    if fields.get("name") != path.parent.name or not fields.get("description"):
        errors.append(f"Invalid skill header: {path.relative_to(ROOT)}")

if errors:
    raise SystemExit("\n".join(errors))
print(f"OK: local links in {len(documents)} Markdown files and headers for {len(skills)} skills.")
