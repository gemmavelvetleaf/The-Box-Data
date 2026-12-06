#!/usr/bin/env python3
"""Safely sync changed source scenes into The Box's bankless factory data.

On a push, compare packs/*.txt with the pre-push commit and publish only scene
slots whose source records changed. Existing published body tweaks in unrelated
slots/packs remain untouched. Also regenerate affected pack-name indexes and
the tiny root pack index. No files are deleted automatically.

For a one-time catch-up, supply --packs 'Patterns 3,Animations'. This only
refreshes missing or renamed scene slots; existing same-name scene bodies are
left alone. Later source pushes update changed body content automatically.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

from build_factory_catalogue import MAX_HTTP_BYTES, packs_in_order, read_scenes
from split_box_packs import (
    URL_PANEL, canonicalize_and_validate,
    is_unpopulated_placeholder, normalize_graphics_url,
)

CATALOGUE_PAGE_PACKS = 18  # BoxFactoryMenuPilot-v6 expects exactly 18 per page.


def run_git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=check)


def looks_like_scene_pack(path: Path) -> bool:
    """Only scene-definition files qualify for automatic registration.

    Reports and notes, even when saved under packs/ as .txt, are not packs.
    A plausible pack is still fully validated before being published.
    """
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        return line.startswith("[") and line.endswith("]") and len(line) > 2
    return False


def changed_packs(repo: Path, before: str) -> set[str]:
    if not re.fullmatch(r"[0-9a-fA-F]{40}", before) or before == "0" * 40:
        raise ValueError("Invalid push base commit; use a manual pack refresh")
    if run_git(repo, "cat-file", "-e", f"{before}^{{commit}}", check=False).returncode:
        raise ValueError("Push base commit not available; use a manual pack refresh")
    output = run_git(repo, "diff", "--name-only", "-z", before, "HEAD", "--", "packs/").stdout
    names = set()
    registered = set(packs_in_order(repo))
    for encoded in output.split(b"\0"):
        if not encoded:
            continue
        path = encoded.decode("utf-8")
        if path.startswith("packs/") and path.count("/") == 1 and path.endswith(".txt"):
            name = Path(path).stem
            if name in registered:
                names.add(name)
    return names


def old_pack_scenes(repo: Path, before: str, pack_name: str) -> list[tuple[str, str]]:
    # Git show is read-only and does not alter the working checkout.
    old = run_git(repo, "show", f"{before}:packs/{pack_name}.txt", check=False)
    if old.returncode:
        return []  # newly added pack
    with tempfile.TemporaryDirectory(prefix="box-old-pack-") as folder:
        prior = Path(folder) / f"{pack_name}.txt"
        prior.write_bytes(old.stdout)
        if is_unpopulated_placeholder(prior.read_text(encoding="utf-8-sig")):
            return []
        return read_scenes(prior)


def natural_pack_key(name: str) -> tuple[tuple[int, object], ...]:
    """Keep new pack numbers in human order: Textures 2 before Textures 10."""
    return tuple(
        (1, int(part)) if part.isdecimal() else (0, part.casefold())
        for part in re.split(r"(\d+)", name)
    )


def register_new_packs(repo: Path) -> list[str]:
    """Reconcile the display list with source pack files, without changing IDs.

    Only files that start with a scene heading are candidates for new packs.
    Unrelated reports, notes and empty placeholders are ignored. Real scene
    packs are validated before registration.
    """
    repo = repo.resolve()
    ordered = packs_in_order(repo)
    if len({name.casefold() for name in ordered}) != len(ordered):
        raise ValueError("pack-order.txt contains duplicate pack names")
    removed = [name for name in ordered if not (repo / "packs" / f"{name}.txt").is_file()]
    known = {name.casefold() for name in ordered}
    new: list[tuple[str, Path]] = []
    for path in (repo / "packs").glob("*.txt"):
        name = path.stem
        if name.casefold() in known:
            if name not in ordered:
                raise ValueError(
                    f"Ambiguous pack filename {path.name!r}: differs only by case "
                    "from a listed pack"
                )
            continue
        if is_unpopulated_placeholder(path.read_text(encoding="utf-8-sig")):
            print(f"RESERVED PACK SKIPPED: {path.name} has no scenes yet")
            continue
        if not looks_like_scene_pack(path):
            continue
        new.append((name, path))

    new.sort(key=lambda item: natural_pack_key(item[0]))
    if new:
        print("UNLISTED SOURCE PACK FILES: " + ", ".join(path.name for _name, path in new))

    # Validate ALL new entries before touching pack-order.txt. This validates
    # all panel records, URLs, scene counts and duplicate scene names.
    registered: list[str] = []
    for name, path in new:
        if name.casefold() in {n.casefold() for n in registered}:
            raise ValueError(f"Duplicate new pack name (case-insensitive): {name!r}")
        _version, _generated, count = canonicalize_and_validate(
            path, path.read_text(encoding="utf-8-sig")
        )
        if not 1 <= count <= 54:
            raise ValueError(f"{path}: must contain 1–54 scenes")
        registered.append(name)

    if not registered and not removed:
        print("No new complete source packs to register.")
        return []

    order_file = repo / "pack-order.txt"
    original = order_file.read_text(encoding="utf-8")
    if removed:
        # Preserve comments and user-defined ordering of the remaining packs.
        original = "".join(
            line for line in original.splitlines(keepends=True)
            if line.strip() not in removed
        )
    spacer = "" if not original or original.endswith(("\n", "\r")) else "\n"
    order_file.write_text(
        original + spacer + "".join(name + "\n" for name in registered),
        encoding="utf-8", newline="",
    )
    for name in registered:
        print(f"NEW FACTORY PACK REGISTERED: {name}")
    for name in removed:
        print(f"PACK REMOVED FROM DISPLAY ORDER: {name} (published scene files retained)")
    print(f"Updated pack-order.txt: {len(registered)} added, {len(removed)} removed; "
          "existing pack IDs unchanged.")
    return registered


def published_packs(path: Path) -> list[tuple[str, int, str]]:
    if not path.is_file():
        raise ValueError("Missing existing factory/index.txt; refusing an unreviewed rebuild")
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if not lines or lines[0] != "BOXFACTORY=1":
        raise ValueError("Existing factory/index.txt has an unknown format")
    parsed = []
    for line in lines[1:]:
        if not line.strip():
            continue
        fields = line.split("|", 3)
        if len(fields) != 4 or fields[0] != "PACK" or not re.fullmatch(r"\d{3}", fields[1]):
            raise ValueError("Existing factory/index.txt has a malformed pack entry")
        if not fields[2].isdigit():
            raise ValueError("Existing factory/index.txt has an invalid pack count")
        parsed.append((fields[1], int(fields[2]), fields[3]))
    return parsed


def published_scene_name(index_file: Path, slot: int) -> str | None:
    if not index_file.is_file():
        return None
    lines = index_file.read_text(encoding="utf-8-sig").splitlines()
    if slot + 1 >= len(lines):
        return None
    fields = lines[slot + 1].split("|", 2)
    if len(fields) != 3 or fields[0] != "SCENE" or fields[1] != f"{slot:03}":
        raise ValueError(f"Malformed scene index at {index_file}:{slot + 2}")
    return fields[2]


def repair_published_graphics_urls(contents: str) -> str:
    """Repair only unencoded URL spaces in existing published scene records.

    Leave their scene names, textures, lighting and other hand-tuned fields
    byte-for-byte equivalent. This also works on tool-only GitHub pushes.
    """
    updated: list[str] = []
    for line in contents.splitlines(keepends=True):
        if "=" not in line:
            updated.append(line)
            continue
        tag, rest = line.split("=", 1)
        if tag.strip().upper() not in URL_PANEL:
            updated.append(line)
            continue
        spec = rest.rstrip("\r\n").strip()
        fixed = normalize_graphics_url(spec)
        updated.append(line.replace(spec, fixed, 1) if fixed != spec else line)
    return "".join(updated)


def paged_catalogue(pack_rows: list[str]) -> tuple[str, list[str]]:
    """Emit the existing v9l BoxFactoryMenuPilot 18-pack page protocol.

    Publishing catalog.txt activates the memory-saving menu mode already in
    the LSL script; index.txt is retained as a compatible fallback.
    """
    if not pack_rows:
        raise ValueError("Cannot publish an empty factory catalogue")
    total = len(pack_rows)
    metadata = f"BOXCATALOG=1|{total}|{CATALOGUE_PAGE_PACKS}\n"
    pages: list[str] = []
    for first in range(0, total, CATALOGUE_PAGE_PACKS):
        page_id = f"{first // CATALOGUE_PAGE_PACKS:03}"
        rows = pack_rows[first:first + CATALOGUE_PAGE_PACKS]
        page = "\n".join(
            [f"BOXPAGE=1|{page_id}|{first}|{len(rows)}", *rows]
        ) + "\n"
        if len(page.encode("utf-8")) > MAX_HTTP_BYTES:
            raise ValueError(f"Factory catalogue page {page_id} exceeds HTTP limit")
        pages.append(page)
    return metadata, pages


def sync(repo: Path, *, before: str | None = None,
         manual_packs: str | None = None) -> dict[str, int]:
    if (before is None) == (manual_packs is None):
        raise ValueError("Choose either --before (push) or --packs (manual)")
    repo = repo.resolve()
    ordered = packs_in_order(repo)
    if len({name.casefold() for name in ordered}) != len(ordered):
        raise ValueError("pack-order.txt contains duplicate pack names")
    if manual_packs is not None:
        wanted = {name.strip() for name in manual_packs.split(",") if name.strip()}
        if not wanted:
            raise ValueError("Specify at least one pack to refresh manually")
    else:
        wanted = changed_packs(repo, before or "")

    # Empty listed packs are placeholders, not errors or active factory packs.
    # Keep their pack-order entries so they become active when scenes are added.
    active_order = []
    for name in ordered:
        path = repo / "packs" / f"{name}.txt"
        if path.is_file() and is_unpopulated_placeholder(path.read_text(encoding="utf-8-sig")):
            print(f"EMPTY PACK SKIPPED: {name}")
            continue
        active_order.append(name)
    ordered = active_order
    wanted.intersection_update(ordered)

    published = published_packs(repo / "factory" / "index.txt")
    published_names = {name for _pack_id, _count, name in published}
    # A deleted source file is a valid change: remove it from the active
    # catalogue, but retain its published scene files for recovery.
    removed = published_names - set(ordered)
    if manual_packs is None:
        wanted.difference_update(removed)
    unknown = wanted - set(ordered)
    if unknown:
        raise ValueError(f"Changed pack(s) not listed in pack-order.txt: {sorted(unknown)}")

    # pack-order.txt controls DISPLAY order only. Factory IDs identify stable
    # scene URLs, so recover them by pack name instead of by list position.
    published_by_name = {name: (pack_id, count) for pack_id, count, name in published}
    published_ids = {pack_id for pack_id, _count, _name in published}
    if len(published_by_name) != len(published) or len(published_ids) != len(published):
        raise ValueError("Existing factory index has duplicate pack names or IDs")
    # Retained factory/indexes/NNN.txt files reserve retired IDs; a new pack
    # must never inherit URLs previously assigned to a removed pack.
    reserved_ids = set(published_ids)
    reserved_ids.update(
        path.stem for path in (repo / "factory" / "indexes").glob("[0-9][0-9][0-9].txt")
    )
    next_id = max((int(value) for value in reserved_ids), default=-1) + 1
    pack_ids = {name: pack_id for name, (pack_id, _count) in published_by_name.items()}
    # Reuse an empty/retired pack's old ID when it is populated again.
    for path in (repo / "factory" / "indexes").glob("[0-9][0-9][0-9].txt"):
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        if lines and lines[0].startswith(f"BOXPACK=1|{path.stem}|"):
            old_name = lines[0].split("|", 2)[2]
            if old_name not in pack_ids and old_name in ordered:
                pack_ids[old_name] = path.stem
                wanted.add(old_name)
    for name in ordered:
        if name not in pack_ids:
            if next_id > 999:
                raise ValueError("Factory pack ID range exhausted")
            pack_ids[name] = f"{next_id:03}"
            next_id += 1
            wanted.add(name)
    source = {}
    for name in ordered:
        scenes = read_scenes(repo / "packs" / f"{name}.txt")
        if len(scenes) > 54:
            raise ValueError(f"{name}: exceeds 54 scenes per pack")
        source[name] = scenes
        if name in published_by_name and name not in wanted and len(scenes) != published_by_name[name][1]:
            # Earlier failed runs can leave a valid source edit outside this
            # push's diff. Catch up its index instead of blocking every pack.
            wanted.add(name)
            print(f"PACK COUNT CHANGE DETECTED: {name} "
                  f"({published_by_name[name][1]} -> {len(scenes)} scenes); "
                  "including it in this update")

    pack_rows = [
        f"PACK|{pack_ids[name]}|{len(source[name])}|{name}"
        for name in ordered
    ]
    new_root = "\n".join(["BOXFACTORY=1", *pack_rows]) + "\n"
    if len(new_root.encode("utf-8")) > MAX_HTTP_BYTES:
        raise ValueError("Factory root index exceeds HTTP limit; publish paged catalogue first")
    page_meta, page_texts = paged_catalogue(pack_rows)

    # Build a complete in-memory plan and validate before touching any file.
    plan: dict[Path, bytes] = {}
    scene_writes = 0
    for name in ordered:
        if name not in wanted:
            continue
        pack_id = pack_ids[name]
        current = source[name]
        previous = [] if manual_packs is not None else old_pack_scenes(repo, before or "", name)
        index_file = repo / "factory" / "indexes" / f"{pack_id}.txt"
        old_index_exists = index_file.is_file()
        new_index = "\n".join(
            [f"BOXPACK=1|{pack_id}|{name}"]
            + [f"SCENE|{j:03}|{scene_name}" for j, (scene_name, _) in enumerate(current)]
        ) + "\n"
        if len(new_index.encode("utf-8")) > MAX_HTTP_BYTES:
            raise ValueError(f"{name}: index exceeds HTTP limit")
        plan[index_file] = new_index.encode("utf-8")

        for j, (scene_name, body) in enumerate(current):
            scene_file = repo / "factory" / "scenes" / pack_id / f"{j:03}.txt"
            old_unchanged = j < len(previous) and previous[j] == current[j]
            if manual_packs is not None and scene_file.is_file():
                # Manual catch-up is deliberately conservative: update a
                # renamed/replaced scene, but never silently erase an online
                # texture/lighting tweak to a correctly named scene.
                published_name = published_scene_name(index_file, j)
                header = scene_file.read_text(encoding="utf-8-sig").splitlines()[0]
                if published_name == scene_name and header == f"[{scene_name}]":
                    continue
            # The source pack .txt owns scene names. For an unchanged source
            # scene, retain online body refinements only when its published
            # index name AND body heading agree with that source name.
            # If either name drifted online, restore this slot from the source
            # instead of aborting updates to the entire pack.
            if manual_packs is None and old_unchanged and scene_file.is_file():
                old_title = published_scene_name(index_file, j) if old_index_exists else None
                first_line = scene_file.read_text(encoding="utf-8-sig").splitlines()[0]
                if old_title == scene_name and first_line == f"[{scene_name}]":
                    continue
                print(f"RESTORING SOURCE SCENE NAME: {name} slot {j:03}")
            plan[scene_file] = body.encode("utf-8")
            scene_writes += 1

    plan[repo / "factory" / "index.txt"] = new_root.encode("utf-8")
    plan[repo / "factory" / "catalog.txt"] = page_meta.encode("utf-8")
    for page_id, page_text in enumerate(page_texts):
        plan[repo / "factory" / "pages" / f"{page_id:03}.txt"] = page_text.encode("utf-8")

    # Existing factory records sometimes predate URL encoding. Repair just
    # their graphics URL lines on every run, even when only Python tools (and
    # no source packs) changed. Already scheduled source updates take priority.
    for pack_id, count, _name in published:
        for slot in range(count):
            scene_file = repo / "factory" / "scenes" / pack_id / f"{slot:03}.txt"
            if scene_file in plan or not scene_file.is_file():
                continue
            old_text = scene_file.read_text(encoding="utf-8-sig")
            fixed_text = repair_published_graphics_urls(old_text)
            if fixed_text != old_text:
                plan[scene_file] = fixed_text.encode("utf-8")

    changed = [(path, data) for path, data in plan.items()
               if not path.is_file() or path.read_bytes() != data]
    for path, data in changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print("UPDATED", path.relative_to(repo).as_posix())
    # Obsolete higher-numbered scene files are deliberately retained, but are
    # inaccessible once the name index no longer refers to them.
    print(f"FACTORY UPDATED: {len(wanted)} pack(s), {scene_writes} selected scene slot(s), "
          f"{len(changed)} changed file(s) including safe URL repairs. No files deleted.")
    return {"packs": len(wanted), "scenes": scene_writes, "files": len(changed)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("."))
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--before", metavar="COMMIT", help="pre-push Git commit SHA")
    choice.add_argument("--packs", help="comma-separated source pack names for manual catch-up")
    choice.add_argument("--register-new", action="store_true",
                        help="append complete unlisted packs/*.txt to pack-order.txt")
    args = parser.parse_args()
    if args.register_new:
        register_new_packs(args.source)
    else:
        sync(args.source, before=args.before, manual_packs=args.packs)


if __name__ == "__main__":
    main()
