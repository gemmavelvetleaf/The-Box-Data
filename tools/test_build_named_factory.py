import tempfile
import unittest
from pathlib import Path
from build_named_factory import build, file_stem

class NamedFactoryTests(unittest.TestCase):
    def test_parallel_conversion_and_exact_content(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'factory/indexes').mkdir(parents=True)
            (root / 'factory/scenes/014').mkdir(parents=True)
            (root / 'factory/index.txt').write_text('BOXFACTORY=1\nPACK|014|2|Fantasy & Steampunk\n')
            (root / 'factory/indexes/014.txt').write_text('BOXPACK=1|014|Fantasy & Steampunk\nSCENE|000|Clockwork Room\nSCENE|001|Copper/Brass: Test\n')
            for slot, text in [('000', '[Clockwork Room]\nF=first\n'), ('001', '[Copper/Brass: Test]\nF=second\nUW1=https://example.org/a.gif\n')]:
                (root / 'factory/scenes/014' / f'{slot}.txt').write_text(text)
            before = {p.relative_to(root): p.read_bytes() for p in (root/'factory').rglob('*.txt')}
            r = build(root, root/'factory-named')
            self.assertEqual(r['scenes'], 2)
            self.assertEqual((root/'factory-named/scenes/Fantasy & Steampunk/Clockwork Room.txt').read_bytes(), before[Path('factory/scenes/014/000.txt')])
            self.assertEqual((root/'factory-named/scenes/Fantasy & Steampunk'/f'{file_stem("Copper/Brass: Test")}.txt').read_bytes(), before[Path('factory/scenes/014/001.txt')])
            self.assertEqual({p.relative_to(root):p.read_bytes() for p in (root/'factory').rglob('*.txt')}, before)
            self.assertEqual(build(root, root/'factory-named')['changed'], 0)
            self.assertEqual((root/'factory-named/indexes/Fantasy & Steampunk.txt').read_text(), 'Clockwork Room\nCopper/Brass: Test\n')
            self.assertEqual((root/'factory-named/packs.txt').read_text(), 'Fantasy & Steampunk\n')
    def test_duplicate_names_in_same_pack_block(self):
        with self.assertRaisesRegex(ValueError, 'collision'):
            from build_named_factory import unique_stems
            unique_stems(['Test', 'test'], 'pack')
    def test_never_write_in_factory(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with self.assertRaisesRegex(ValueError, 'Refusing'):
                build(root, root/'factory/scenes')

if __name__ == '__main__': unittest.main()
