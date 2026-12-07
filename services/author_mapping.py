"""
Autoren-Mapping für LUKB-Morgeninfo.
Führt unterschiedliche Schreibweisen, Initialen-Varianten oder Typos bei Autorennamen
auf einen einheitlichen kanonischen Autorennamen zusammen.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

from pydantic import BaseModel, Field

from config import DATA_DIR, IMPORTS_DIR


class AuthorMappingEntry(BaseModel):
    """Einzelne kanonische Autoren-Zuordnung."""

    id: str = Field(..., description="Stabile Mapping-ID")
    canonical_name: str = Field(..., description="Kanonischer/korrekter Autorenname")
    aliases: list[str] = Field(default_factory=list, description="Abweichende Schreibweisen / Typos")
    note: str = Field(default="", description="Optionale Notiz (z. B. Typo / Namensänderung)")


def _author_mapping_file_path(base_dir: Path | None = None) -> Path:
    target = (base_dir or IMPORTS_DIR).resolve()
    if target == IMPORTS_DIR.resolve():
        return (DATA_DIR / "author_mappings.json").resolve()
    return (target / "author_mappings.json").resolve()


def _clean_name(value: str) -> str:
    return " ".join((value or "").split()).strip()


def _normalize_aliases(canonical_name: str, aliases: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    canon_low = _clean_name(canonical_name).lower()
    if canon_low:
        seen.add(canon_low)
    for raw in aliases:
        val = _clean_name(raw)
        if val and val.lower() not in seen:
            seen.add(val.lower())
            out.append(val)
    return out


def load_author_mappings(base_dir: Path | None = None) -> list[AuthorMappingEntry]:
    """Lädt alle gespeicherten Autoren-Mappings."""
    path = _author_mapping_file_path(base_dir)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    entries: list[AuthorMappingEntry] = []
    for item in raw:
        try:
            entries.append(AuthorMappingEntry.model_validate(item))
        except Exception:
            continue
    return entries


def save_author_mappings(entries: list[AuthorMappingEntry], base_dir: Path | None = None) -> Path:
    """Speichert die Autoren-Mapping-Liste formatiert auf Disk."""
    path = _author_mapping_file_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [e.model_dump() for e in entries]
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def upsert_author_mapping(
    *,
    canonical_name: str,
    aliases: Iterable[str] = (),
    note: str = "",
    mapping_id: str | None = None,
    base_dir: Path | None = None,
) -> AuthorMappingEntry:
    """Erstellt oder aktualisiert ein Autoren-Mapping."""
    clean_canon = _clean_name(canonical_name)
    if not clean_canon:
        raise ValueError("Kanonischer Autorenname darf nicht leer sein.")
    norm_aliases = _normalize_aliases(clean_canon, aliases)
    clean_note = (note or "").strip()

    entries = load_author_mappings(base_dir=base_dir)
    target_id = (mapping_id or "").strip() or f"auth_{uuid.uuid4().hex[:8]}"
    new_entry = AuthorMappingEntry(
        id=target_id,
        canonical_name=clean_canon,
        aliases=norm_aliases,
        note=clean_note,
    )

    updated = False
    for idx, existing in enumerate(entries):
        if existing.id == target_id:
            entries[idx] = new_entry
            updated = True
            break
    if not updated:
        entries.append(new_entry)

    save_author_mappings(entries, base_dir=base_dir)
    return new_entry


def delete_author_mapping(mapping_id: str, base_dir: Path | None = None) -> bool:
    """Löscht ein Autoren-Mapping anhand seiner ID."""
    entries = load_author_mappings(base_dir=base_dir)
    filtered = [e for e in entries if e.id != mapping_id]
    if len(filtered) == len(entries):
        return False
    save_author_mappings(filtered, base_dir=base_dir)
    return True


def resolve_canonical_author(
    author: str,
    *,
    mappings: list[AuthorMappingEntry] | None = None,
    base_dir: Path | None = None,
) -> str:
    """
    Löst einen Autorennamen anhand der hinterlegten Mappings auf den kanonischen Namen auf.
    Ohne passendes Mapping wird der bereinigte Originalname zurückgegeben.
    """
    clean = _clean_name(author)
    if not clean:
        return ""
    entries = mappings if mappings is not None else load_author_mappings(base_dir=base_dir)
    clean_low = clean.lower()
    for entry in entries:
        if clean_low == _clean_name(entry.canonical_name).lower():
            return _clean_name(entry.canonical_name)
        if clean_low in {_clean_name(a).lower() for a in entry.aliases}:
            return _clean_name(entry.canonical_name)
    return clean


def _fold_author(name: str) -> str:
    """Normalisiert Umlaute, Akzente und Satzzeichen für den Ähnlichkeitsvergleich."""
    s = _clean_name(name).lower()
    for src, dst in (
        ("ä", "ae"),
        ("ö", "oe"),
        ("ü", "ue"),
        ("ß", "ss"),
        ("é", "e"),
        ("è", "e"),
        ("ê", "e"),
        ("à", "a"),
        ("á", "a"),
        ("ç", "c"),
    ):
        s = s.replace(src, dst)
    s = re.sub(r"[.\-_,/]+", " ", s)
    return " ".join(s.split())


def _classify_author_pair(a: str, b: str) -> str | None:
    """Gibt einen Grund zurück, falls `a` und `b` wahrscheinlich derselbe Autor sind."""
    fa = _fold_author(a)
    fb = _fold_author(b)
    if not fa or not fb:
        return None
    if fa == fb:
        return "Schreibweisen-/Umlaut-Variante"

    parts_a = fa.split()
    parts_b = fb.split()
    if len(parts_a) >= 2 and len(parts_b) >= 2 and parts_a[-1] == parts_b[-1]:
        first_a, first_b = parts_a[0], parts_b[0]
        if (len(first_a) == 1 and first_b.startswith(first_a)) or (
            len(first_b) == 1 and first_a.startswith(first_b)
        ):
            return "Initialen-Variante"

    if SequenceMatcher(None, fa, fb).ratio() >= 0.82:
        return "Ähnliche Schreibweise (möglicher Typo)"
    return None


def find_author_mapping_candidates(base_dir: Path | None = None) -> list[dict[str, Any]]:
    """
    Analysiert `blocks_meta` (`block_json`) auf mögliche Typos oder Namensvarianten bei Autoren.
    Bereits über `author_mappings.json` zusammengeführte Gruppen werden ausgeblendet.
    """
    from services.search_index import _DB_LOCK, _connect, sync_index

    db_path = sync_index(base_dir)
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT author, block_json
                FROM blocks_meta
                """
            ).fetchall()
        finally:
            conn.close()

    counts: Counter[str] = Counter()
    for r in rows:
        raw_auth = ""
        try:
            payload = json.loads(r["block_json"])
            raw_auth = _clean_name(str(payload.get("author") or ""))
        except Exception:
            raw_auth = ""
        if not raw_auth:
            raw_auth = _clean_name(str(r["author"] or ""))
        if raw_auth:
            counts[raw_auth] += 1

    names = sorted(counts.keys(), key=lambda n: (-counts[n], n.lower()))
    n = len(names)
    if n < 2:
        return []

    mappings = load_author_mappings(base_dir=base_dir)
    parent = list(range(n))
    reasons: dict[tuple[int, int], str] = {}

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(x: int, y: int) -> None:
        rx, ry = _find(x), _find(y)
        if rx != ry:
            parent[ry] = rx

    for i in range(n):
        for j in range(i + 1, n):
            reason = _classify_author_pair(names[i], names[j])
            if reason:
                _union(i, j)
                reasons[(i, j)] = reason

    groups: dict[int, list[int]] = {}
    for i in range(n):
        root = _find(i)
        groups.setdefault(root, []).append(i)

    candidates: list[dict[str, Any]] = []
    for idxs in groups.values():
        if len(idxs) < 2:
            continue
        group_names = [names[i] for i in idxs]
        resolved = {resolve_canonical_author(name, mappings=mappings) for name in group_names}
        if len(resolved) <= 1:
            continue

        # Häufigsten (bei Gleichstand längsten) Namen als kanonischen Vorschlag wählen
        ordered = sorted(group_names, key=lambda nm: (-counts[nm], -len(nm), nm.lower()))
        canon_name = ordered[0]
        aliases = [nm for nm in ordered[1:] if nm.lower() != canon_name.lower()]

        group_reasons = {
            reasons[(min(a, b), max(a, b))]
            for a_idx, a in enumerate(idxs)
            for b in idxs[a_idx + 1 :]
            if (min(a, b), max(a, b)) in reasons
        }
        kind_label = ", ".join(sorted(group_reasons)) or "Ähnliche Schreibweise"
        candidates.append(
            {
                "kind_label": kind_label,
                "canonical_name": canon_name,
                "aliases": aliases,
                "names": ordered,
                "counts": {nm: counts[nm] for nm in ordered},
            }
        )

    candidates.sort(key=lambda c: (-sum(c["counts"].values()), c["canonical_name"].lower()))
    return candidates
