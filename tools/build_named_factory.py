#!/usr/bin/env python3
"""Build the named online factory directly from packs/*.txt and pack-order.txt.

No dependency on factory/, numbered scene IDs, or the legacy publisher.
Output: factory-named/packs.txt, indexes/<pack>.txt, scenes/<pack>/<scene>.txt.
Run: python3 tools/build_named_factory.py --source .
"""
from __future__ import annotations

import argparse
from pathlib import Path
import unicodedata

from build_factory_catalogue import packs_in_order, read_scenes
from split_box_packs import is_unpopulated_placeholder

_BAD = set('<>:"/\\|?*%~')
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def file_stem(name: str) -> str:
    """Match the filename mapping already used by v10m's named reader."""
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


def build(source: Path, dest: Path) -> dict[str, int]:
    source, dest = source.resolve(), dest.resolve()
    if dest == source or source.is_relative_to(dest):
        raise ValueError('Output must be a dedicated directory')
    for original in ('packs', 'factory'):
        protected = source / original
        if dest == protected or dest.is_relative_to(protected):
            raise ValueError(f'Refusing to write inside {original}/')

    # Pack order files control catalogue visibility/order only, not publishing.
    standard = packs_in_order(source)
    edition_orders = {}
    for edition_path in sorted(source.glob('pack-order-*.txt')):
        edition = edition_path.stem[len('pack-order-'):]
        if not edition or not edition.isascii() or not all(c.isalnum() or c in '-_' for c in edition):
            raise ValueError(f'Invalid edition list name: {edition_path.name}')
        entries = []
        for raw in edition_path.read_text(encoding='utf-8-sig').splitlines():
            entry = raw.strip()
            if entry and not entry.startswith('#') and entry not in entries:
                entries.append(entry)
        edition_orders[edition] = entries
    # Publish every actual scene pack, including packs not listed in any edition.
    # Pack-order files control visibility/order only; they never control which
    # available source scene files get published.
    available: list[tuple[str, list[tuple[str, str]]]] = []
    for path in sorted((source / 'packs').glob('*.txt'), key=lambda p: p.name.casefold()):
        name = path.stem
        content = path.read_text(encoding='utf-8-sig')
        if is_unpopulated_placeholder(content):
            continue
        # A report or maintenance file isn't a scene pack.
        first = next((line.strip() for line in content.splitlines() if line.strip() and not line.lstrip().startswith('#')), '')
        if not first.startswith('['):
            continue
        scenes = read_scenes(path)
        if scenes:
            available.append((name, scenes))

    if not available:
        raise ValueError('No populated source packs')
    pack_stems = unique_stems([name for name, _ in available], 'packs')
    plan: dict[Path, bytes] = {}
    total = 0
    for (name, scenes), p_stem in zip(available, pack_stems):
        scene_names = [label for label, _ in scenes]
        scene_stems = unique_stems(scene_names, f'pack {name}')
        plan[dest / 'indexes' / f'{p_stem}.txt'] = ('\n'.join(scene_names) + '\n').encode('utf-8')
        for (_, body), s_stem in zip(scenes, scene_stems):
            plan[dest / 'scenes' / p_stem / f'{s_stem}.txt'] = body.encode('utf-8')
            total += 1
    names_available = {name for name, _ in available}
    for list_name, names in [('pack-order.txt', standard), *[(f'pack-order-{edition}.txt', entries) for edition, entries in edition_orders.items()]]:
        missing = [name for name in names if name not in names_available]
        if missing:
            print(f'NOT PUBLISHED IN {list_name}: {", ".join(missing)} (missing or empty source pack)')
    plan[dest / 'packs.txt'] = ('\n'.join(name for name in standard if name in names_available) + '\n').encode('utf-8')
    for edition, entries in edition_orders.items():
        # The edition is an additional catalogue, not a second scene store.
        names = [name for name in entries if name in names_available]
        plan[dest / 'editions' / f'{edition}.txt'] = ('\n'.join(names) + ('\n' if names else '')).encode('utf-8')

    # Complete preparation before writing. Remove only obsolete generated .txt
    # files under factory-named/ after output is successfully prepared.
    changed = 0
    for path, body in plan.items():
        if not path.is_file() or path.read_bytes() != body:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            changed += 1
    removed = 0
    for subfolder in ('indexes', 'scenes', 'editions'):
        target_root = dest / subfolder
        if target_root.exists():
            for path in target_root.rglob('*.txt'):
                if path not in plan:
                    path.unlink()
                    removed += 1
            for folder in sorted((p for p in target_root.rglob('*') if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
                if not any(folder.iterdir()):
                    folder.rmdir()
    result = {'packs': len(available), 'scenes': total, 'changed': changed, 'removed': removed}
    print(f"NAMED FACTORY: {result['packs']} packs, {total} scenes, {changed} files updated, {removed} obsolete files removed; factory/ untouched")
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
