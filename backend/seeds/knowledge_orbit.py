"""Load the built-in Knowledge Orbit graph into the local Compose database."""
import base64
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HTML = ROOT / "docs/prototype/knowledge_orbit_unified_home_node.html"
SQL = Path(__file__).with_suffix(".sql")


def read_constant(source, name):
    match = re.search(rf"^(?:let|const) {name}\s*=\s*", source, re.MULTILINE)
    if not match:
        raise ValueError(f"Missing prototype constant: {name}")
    return json.JSONDecoder().raw_decode(source[match.end():])[0]


def main():
    source = HTML.read_text(encoding="utf-8")
    graph = {
        "nodes": read_constant(source, "DEFAULT_NODES"),
        "edges": read_constant(source, "DEFAULT_EDGES"),
        "colors": read_constant(source, "COLORS"),
    }
    encoded = base64.b64encode(json.dumps(graph, ensure_ascii=False).encode()).decode()
    command = [
        "docker", "compose", "-f", str(ROOT / "infra/compose.yaml"),
        "exec", "-T", "db", "psql", "-X", "-U", "postgres", "-d", "knn",
        "-v", "ON_ERROR_STOP=1",
    ]
    script = f"\\set prototype {encoded}\n" + SQL.read_text(encoding="utf-8")
    subprocess.run(command, input=script.encode(), check=True)


if __name__ == "__main__":
    main()
