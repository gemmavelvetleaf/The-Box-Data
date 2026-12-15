#!/usr/bin/env python3
"""Verify published named factory TXT files exactly match a fresh source build.

This deliberately builds to a temporary folder rather than trusting an existing
factory-named/ folder or comparing timestamps. An old scene value is an error.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path


def read_tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)).replace('\\', '/'): path.read_bytes()
        for path in root.rglob('*.txt')
        if path.is_file()
    }


def verify(source: Path) -> int:
    source = source.resolve()
    generator = source / 'tools' / 'build_named_factory.py'
    published = source / 'factory-named'
    if not generator.is_file():
        raise RuntimeError(f'Missing named generator: {generator}')
    if not published.is_dir():
        raise RuntimeError(f'Missing generated output: {published}')

    with tempfile.TemporaryDirectory(prefix='box-named-verify-') as temp:
        expected_path = Path(temp) / 'factory-named'
        subprocess.run(
            [sys.executable, str(generator), '--source', str(source),
             '--output', str(expected_path)],
            check=True,
        )
        expected = read_tree(expected_path)
        actual = read_tree(published)

    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    stale = sorted(name for name in expected.keys() & actual.keys()
                   if expected[name] != actual[name])
    if missing or extra or stale:
        for label, entries in [('MISSING', missing), ('OBSOLETE', extra), ('OUTDATED', stale)]:
            for name in entries[:25]:
                print(f'{label}: factory-named/{name}', file=sys.stderr)
            if len(entries) > 25:
                print(f'{label}: ...and {len(entries) - 25} more', file=sys.stderr)
        print('FAILED: generated scene data does not match source packs.', file=sys.stderr)
        return 1

    print(f'VERIFIED: {len(expected)} named factory files exactly match source packs.')
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('.'))
    args = parser.parse_args()
    try:
        sys.exit(verify(args.source))
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(f'VERIFICATION ERROR: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
