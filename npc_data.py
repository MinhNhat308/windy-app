"""
Danh sach NPC dung mot cho tren map (BMx VPT: Anh/System/Data1/1.txt).

Moi dong tab:  Map\\tX\\tY\\tTenNPC
Khac MapInfo.json (pet hoang da trong map).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Iterable, List, Optional

from teleport_to_objects import _normalize_text


@dataclass(frozen=True)
class NpcRow:
    map_name: str
    x: int
    y: int
    npc_name: str


def default_npc_data_paths() -> List[str]:
    roots = [
        os.environ.get("VPT_ROOT", "").strip(),
        r"D:\VPT",
        os.path.join(os.path.dirname(__file__), "resources", "npc_data"),
    ]
    rel = os.path.join("Anh", "System", "Data1", "1.txt")
    out: List[str] = []
    for root in roots:
        if not root:
            continue
        p = os.path.join(root, rel)
        if os.path.isfile(p):
            out.append(p)
    bundled = os.path.join(
        os.path.dirname(__file__), "resources", "npc_data", "1.txt"
    )
    if os.path.isfile(bundled):
        out.append(bundled)
    return out


def load_npc_file(path: str) -> List[NpcRow]:
    rows: List[NpcRow] = []
    with open(path, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            try:
                x = int(float(parts[1].strip()))
                y = int(float(parts[2].strip()))
            except ValueError:
                continue
            rows.append(
                NpcRow(
                    map_name=parts[0].strip(),
                    x=x,
                    y=y,
                    npc_name=parts[3].strip(),
                )
            )
    return rows


def _name_matches(query: str, candidate: str) -> bool:
    return _name_score(query, candidate) > 0


def _name_score(query: str, candidate: str) -> int:
    """Higher = better. Prefer exact / query-inside-name over short substring hits (e.g. Rink vs Cận Vệ Của Rink)."""
    q = _normalize_text(query)
    c = _normalize_text(candidate)
    if not q or not c:
        return 0
    q_compact = re.sub(r"\s+", "", q)
    c_compact = re.sub(r"\s+", "", c)
    if q == c or q_compact == c_compact:
        return 10_000
    if q in c or q_compact in c_compact:
        return 5_000 + len(c_compact)
    if c in q or c_compact in q_compact:
        return 1_000 + len(c_compact)
    return 0


def find_npc(
    rows: Iterable[NpcRow],
    map_name: str,
    npc_name: str,
    *,
    same_map_only: bool = True,
) -> Optional[NpcRow]:
    map_norm = _normalize_text(map_name)
    hits: List[NpcRow] = []
    for row in rows:
        if same_map_only and map_norm and _normalize_text(row.map_name) != map_norm:
            continue
        if _name_matches(npc_name, row.npc_name):
            hits.append(row)
    if not hits and same_map_only and map_name.strip():
        for row in rows:
            if _name_matches(npc_name, row.npc_name):
                hits.append(row)
    if not hits:
        return None
    hits.sort(key=lambda r: _name_score(npc_name, r.npc_name), reverse=True)
    return hits[0]


def load_npc_data(preferred_path: str = "") -> tuple[List[NpcRow], str]:
    if preferred_path and os.path.isfile(preferred_path):
        rows = load_npc_file(preferred_path)
        return rows, preferred_path if rows else ""
    for path in default_npc_data_paths():
        rows = load_npc_file(path)
        if rows:
            return rows, path
    return [], ""