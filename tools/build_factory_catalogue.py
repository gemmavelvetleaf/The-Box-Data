#!/usr/bin/env python3
"""Publish-ready, additive factory-scene catalogue for The Box.

Reads the existing The-Box-Data pack-order.txt and packs/*.txt source, emits
one tiny root index, one name index per selected pack, and one complete scene
record per file. It NEVER edits the source repository or its existing chunks.

Example pilot:
  python build_factory_catalogue.py --source REPOSITORY \
      --output staging/factory --packs Animations Windows

After testing, use --all to build all factory packs in a NEW output directory.
The output path must not already exist, preventing accidental overwrites.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re

from split_box_packs import URL_PANEL, check_graphics_url, is_unpopulated_placeholder

REQUIRED = {"F", "C", "W1", "W2", "W3", "W4"}
HEADER = re.compile(r"^\[([^\[\]\r\n]+)\]$")
MAX_HTTP_BYTES = 8192


def packs_in_order(source: Path) -> list[str]:
    names = []
    for original in (source / "pack-order.txt").read_text(encoding="utf-8-sig").splitlines():
        value = original.strip()
        if not value or value.startswith("#"):
            continue
        if value in names or "|" in value or "/" in value or "\\" in value:
            raise ValueError(f"Unsafe or duplicate pack label: {value!r}")
        names.append(value)
    if not names:
        raise ValueError("No factory packs in pack-order.txt")
    return names


def read_scenes(source_path: Path) -> list[tuple[str, str]]:
    lines = source_path.read_text(encoding="utf-8-sig").splitlines()
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    current_name = ""
    current_lines: list[str] = []

    def finish() -> None:
        if not current_name:
            return
        present = {line.split("=", 1)[0].strip().upper()
                   for line in current_lines if "=" in line}
        missing = REQUIRED - present
        if missing:
            raise ValueError(f"{source_path}: [{current_name}] missing {sorted(missing)}")
        scene_text = "\n".join([f"[{current_name}]", *current_lines]).rstrip() + "\n"
        if len(scene_text.encode("utf-8")) > MAX_HTTP_BYTES:
            raise ValueError(f"{source_path}: [{current_name}] exceeds HTTP payload cap")
        result.append((current_name, scene_text))

    for lineno, line in enumerate(lines, 1):
        value = line.strip()
        match = HEADER.fullmatch(value)
        if match:
            finish()
            current_name = match.group(1).strip()
            if not current_name or "|" in current_name:
                raise ValueError(f"{source_path}: bad scene name {current_name!r}")
            normalized = current_name.casefold()
            if normalized in seen:
                raise ValueError(f"{source_path}: duplicate scene {current_name!r}")
            seen.add(normalized)
            current_lines = []
        elif current_name:
            if value and not value.startswith("#") and not value.startswith("//"):
                # Source-file VERSION and PACK headers, when present before
                # the first scene, are omitted automatically.
                if "=" in value:
                    tag, spec = value.split("=", 1)
                    if tag.strip().upper() in URL_PANEL:
                        safe_url = check_graphics_url(
                            spec.strip(), f"{source_path}:{lineno} [{current_name}]"
                        )
                        value = f"{tag}={safe_url}"
                current_lines.append(value)
        elif value and not value.startswith(("#", "//", "PACK=", "VERSION=")):
            raise ValueError(f"{source_path}: unexpected pre-scene line {value!r}")
    finish()
    if not result:
        raise ValueError(f"{source_path}: no scenes")
    return result


def build(source: Path, output: Path, selection: list[str] | None) -> dict[str, int]:
    ordered = packs_in_order(source)
    if selection is not None:
        requested = set(selection)
        unknown = requested - set(ordered)
        if unknown:
            raise ValueError(f"Unknown packs: {sorted(unknown)}")
        ordered_selection = [(i, name) for i, name in enumerate(ordered) if name in requested]
    else:
        ordered_selection = list(enumerate(ordered))
    if not ordered_selection:
        raise ValueError("No packs selected")
    if output.exists():
        raise FileExistsError(f"Output already exists; choose a NEW directory: {output}")

    # Validate every source and output size before creating any files.
    prepared: list[tuple[str, str, list[tuple[str, str]], str]] = []
    root_lines = ["BOXFACTORY=1"]
    totals = {"packs": 0, "scenes": 0}
    for index, name in ordered_selection:
        pack_id = f"{index:03d}"
        pack_file = source / "packs" / f"{name}.txt"
        if is_unpopulated_placeholder(pack_file.read_text(encoding="utf-8-sig")):
            print(f"EMPTY PACK SKIPPED: {name}")
            continue
        scenes = read_scenes(pack_file)
        if len(scenes) > 999:
            raise ValueError(f"Pack {name}: more than 999 entries")
        pack_lines = [f"BOXPACK=1|{pack_id}|{name}"]
        for scene_index, (scene_name, _) in enumerate(scenes):
            pack_lines.append(f"SCENE|{scene_index:03d}|{scene_name}")
        index_text = "\n".join(pack_lines) + "\n"
        if len(index_text.encode("utf-8")) > MAX_HTTP_BYTES:
            raise ValueError(f"Pack {name}: index exceeds HTTP payload cap")
        root_lines.append(f"PACK|{pack_id}|{len(scenes)}|{name}")
        prepared.append((pack_id, name, scenes, index_text))
        totals["packs"] += 1
        totals["scenes"] += len(scenes)

    root_text = "\n".join(root_lines) + "\n"
    if len(root_text.encode("utf-8")) > MAX_HTTP_BYTES:
        raise ValueError("Root index exceeds HTTP payload cap: add index paging")

    (output / "indexes").mkdir(parents=True)
    (output / "index.txt").write_text(root_text, encoding="utf-8", newline="\n")
    for pack_id, name, scenes, index_text in prepared:
        (output / "indexes" / f"{pack_id}.txt").write_text(
            index_text, encoding="utf-8", newline="\n")
        scene_dir = output / "scenes" / pack_id
        scene_dir.mkdir(parents=True)
        for i, (_, block) in enumerate(scenes):
            (scene_dir / f"{i:03d}.txt").write_text(
                block, encoding="utf-8", newline="\n")
        print(f"{name}: {len(scenes)} complete files (pack {pack_id})")
    print(f"FACTORY CATALOGUE READY: {totals['packs']} packs, {totals['scenes']} scenes")
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True,
                        help="Local clone of The-Box-Data (containing packs/)")
    parser.add_argument("--output", type=Path, required=True,
                        help="NEW destination directory named factory")
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--all", action="store_true", help="All factory packs")
    choice.add_argument("--packs", nargs="+", metavar="NAME",
                        help="Pilot pack names, quoted when containing spaces")
    args = parser.parse_args()
    build(args.source, args.output, None if args.all else args.packs)


if __name__ == "__main__":
    main()
