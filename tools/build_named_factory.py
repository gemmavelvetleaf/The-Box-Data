#!/usr/bin/env python3
"""Publish a human-readable scene tree alongside (never instead of) factory/.

Read the *published* numbered files, so online-only refinements survive exactly.
Outputs factory-named/packs.txt, factory-named/indexes/<pack>.txt,
and factory-named/scenes/<pack>/<scene>.txt.
Existing factory/ is never written, deleted, or renamed.

Usage: python3 tools/build_named_factory.py --source .
"""
from __future__ import annotations
import argparse
from pathlib import Path
import re
import unicodedata

# Encode only filesystem-unsafe characters. Ordinary names remain readable,
# including spaces, ampersands, and Unicode. ~ is escaped to avoid collisions.
_BAD = set('<>:"/\\|?*%~')
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def file_stem(name: str) -> str:
    if not name or name in ('.', '..') or '\x00' in name:
        raise ValueError(f"Invalid name {name!r}")
    out = ''.join(f'~{ord(c):X}~' if c in _BAD or ord(c) < 32 else c for c in name)
    if out.endswith(('.', ' ')) or out.split('.')[0].upper() in _WINDOWS_RESERVED:
        out += '~END~'
    return out


def unique_stems(names: list[str], context: str) -> list[str]:
    stems = [file_stem(n) for n in names]
    seen: dict[str, str] = {}
    for name, stem in zip(names, stems):
        key = unicodedata.normalize('NFC', stem).casefold()
        if key in seen:
            raise ValueError(f'{context}: filename collision: {seen[key]!r} and {name!r}')
        seen[key] = name
    return stems


def parse_index(path: Path, header: str, row_tag: str) -> list[tuple[str, str]]:
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    if not lines or not lines[0].startswith(header):
        raise ValueError(f'Unexpected index header: {path}')
    rows = []
    for line in lines[1:]:
        if not line.strip():
            continue
        if row_tag == 'PACK':
            pieces = line.split('|', 3)
            if len(pieces) != 4 or pieces[0] != row_tag or not re.fullmatch(r'\d{3}', pieces[1]) or not pieces[2].isdigit():
                raise ValueError(f'Malformed pack row in {path}: {line!r}')
            rows.append((pieces[1], pieces[3]))
        else:
            pieces = line.split('|', 2)
            if len(pieces) != 3 or pieces[0] != row_tag or not re.fullmatch(r'\d{3}', pieces[1]):
                raise ValueError(f'Malformed scene row in {path}: {line!r}')
            rows.append((pieces[1], pieces[2]))
    return rows


def build(source: Path, dest: Path) -> dict[str, int]:
    source, dest = source.resolve(), dest.resolve()
    if dest == source / 'factory' or dest.is_relative_to(source / 'factory'):
        raise ValueError('Refusing to write inside the numbered factory directory')
    if dest == source / 'packs' or dest.is_relative_to(source / 'packs'):
        raise ValueError('Refusing to write inside the source packs directory')
    if dest == source or source.is_relative_to(dest):
        raise ValueError('Destination must be a dedicated directory')
    factory = source / 'factory'
    packs = parse_index(factory / 'index.txt', 'BOXFACTORY=1', 'PACK')
    pack_stems = unique_stems([name for _, name in packs], 'packs')
    plan: dict[Path, bytes] = {}
    pack_rows: list[str] = ['BOXNAMED=1']
    total = 0
    for (pack_id, name), p_stem in zip(packs, pack_stems):
        scenes = parse_index(factory / 'indexes' / f'{pack_id}.txt', 'BOXPACK=1', 'SCENE')
        scene_stems = unique_stems([label for _, label in scenes], f'pack {name}')
        pack_rows.append(f'PACK|{name}|{p_stem}')
        index_rows = [f'BOXPACKNAMED=1|{name}']
        for (slot, label), s_stem in zip(scenes, scene_stems):
            src = factory / 'scenes' / pack_id / f'{slot}.txt'
            if not src.is_file():
                raise ValueError(f'Missing published scene: {src}')
            data = src.read_bytes()
            if not data.decode('utf-8-sig').lstrip('\ufeff').startswith(f'[{label}]'):
                raise ValueError(f'Scene label/body mismatch: {src} ({label})')
            index_rows.append(f'SCENE|{label}|{s_stem}')
            plan[dest / 'scenes' / p_stem / f'{s_stem}.txt'] = data
            total += 1
        plan[dest / 'indexes' / f'{p_stem}.txt'] = ('\n'.join(index_rows) + '\n').encode('utf-8')
    plan[dest / 'packs.txt'] = ('\n'.join(pack_rows) + '\n').encode('utf-8')
    # Complete preparation before writing any output. Existing matching files
    # are left alone; no deletes, including prior names retained for recovery.
    changed = 0
    for target, data in plan.items():
        if not target.is_file() or target.read_bytes() != data:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            changed += 1
    result = {'packs': len(packs), 'scenes': total, 'changed': changed}
    print(f"NAMED FACTORY: {result['packs']} packs, {result['scenes']} scenes, {changed} files written; numbered factory untouched")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('.'))
    parser.add_argument('--output', type=Path, default=None)
    args = parser.parse_args()
    source = args.source.resolve()
    build(source, args.output.resolve() if args.output else source / 'factory-named')


if __name__ == '__main__':
    main()
