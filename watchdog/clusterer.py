from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .store import EvidenceStore

KIND_RULES = (
    ("frontend", "Interface"),
    ("ui", "Interface"),
    ("api", "Service"),
    ("service", "Service"),
    ("orchestrator", "Service"),
    ("agent", "Agents"),
    ("ml", "Model"),
    ("model", "Model"),
    ("storage", "Storage"),
    ("database", "Storage"),
    ("db", "Storage"),
    ("mcp", "External"),
    ("external", "External"),
)


def component_key(path: str) -> str:
    parts = Path(path).parts
    if path.endswith((".tsx", ".jsx", ".html", ".htm", ".css", ".scss", ".vue", ".svelte", ".astro")):
        return "frontend"
    for part in parts:
        normalized = part.lower()
        for token, _ in KIND_RULES:
            if token in normalized:
                return token
    if len(parts) > 1:
        return parts[0].lower()
    return "root"


def cluster_repository(store: EvidenceStore) -> dict:
    groups: dict[str, list[str]] = defaultdict(list)
    for row in store.all("SELECT path FROM files ORDER BY path"):
        groups[component_key(row["path"])].append(row["path"])
    store.execute("DELETE FROM component_files")
    store.execute("DELETE FROM components")
    columns = 3
    for index, (key, files) in enumerate(sorted(groups.items())):
        kind = next((kind for token, kind in KIND_RULES if token == key), "Service")
        name = key.replace("_", " ").title()
        x = 40 + (index % columns) * 310
        y = 40 + (index // columns) * 230
        store.execute(
            "INSERT INTO components(id,name,kind,responsibility,position_x,position_y) VALUES (?, ?, ?, ?, ?, ?)",
            (key, name, kind, f"{len(files)} files, {len(files)} source paths", x, y),
        )
        store.executemany(
            "INSERT INTO component_files(component,file) VALUES (?, ?)",
            [(key, path) for path in files],
        )
    store.commit()
    assigned = store.one("SELECT count(*) AS n FROM component_files")["n"]
    total = store.one("SELECT count(*) AS n FROM files")["n"]
    return {"components": len(groups), "assigned": assigned, "unassigned": total - assigned}
