import tempfile
import unittest
from pathlib import Path
from build_named_factory import build, file_stem, unique_stems

UUID = '281319ce-5b97-4e30-f8ed-83a442147a5a'

def scene(name, uuid=UUID):
    value = f'{uuid}|<1,1,0>|<0,0,0>|0|<1,1,1>|1|1'
    return '\n'.join([f'[{name}]'] + [f'{tag}={value}' for tag in ('F','C','W1','W2','W3','W4')]) + '\n'

class NamedFactoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root/'packs').mkdir()
        (self.root/'pack-order.txt').write_text('Animations\nEmpty\nFantasy & Steampunk\n', encoding='utf-8')
        (self.root/'packs/Animations.txt').write_text(scene('A Mind')+'\n'+scene('People/Clock?'), encoding='utf-8')
        (self.root/'packs/Fantasy & Steampunk.txt').write_text(scene('Clockwork Room'), encoding='utf-8')
        (self.root/'packs/Empty.txt').write_text('# reserved for future use\n', encoding='utf-8')
        # Deliberately no factory/ directory: this publisher must work alone.

    def test_direct_from_source_without_numbered_factory(self):
        out = self.root/'factory-named'
        result = build(self.root, out)
        self.assertEqual((result['packs'],result['scenes']), (2,3))
        self.assertEqual((out/'packs.txt').read_text(), 'Animations\nFantasy & Steampunk\n')
        self.assertEqual((out/'indexes/Animations.txt').read_text(), 'A Mind\nPeople/Clock?\n')
        self.assertEqual((out/'scenes/Animations/A Mind.txt').read_text(), scene('A Mind'))
        self.assertTrue((out/'scenes/Animations'/f'{file_stem("People/Clock?")}.txt').exists())
        self.assertFalse((self.root/'factory').exists())
        self.assertEqual(build(self.root, out)['changed'], 0)

    def test_changes_and_deletions_follow_source(self):
        out = self.root/'factory-named'
        build(self.root, out)
        (self.root/'packs/Animations.txt').write_text(scene('A Mind').replace('1,1,1','0.8,0.8,0.8'), encoding='utf-8')
        result=build(self.root, out)
        self.assertEqual(result['scenes'], 2)
        self.assertEqual((out/'indexes/Animations.txt').read_text(), 'A Mind\n')
        self.assertFalse((out/'scenes/Animations'/f'{file_stem("People/Clock?")}.txt').exists())
        self.assertIn('<0.8,0.8,0.8>', (out/'scenes/Animations/A Mind.txt').read_text())

    def test_unlisted_pack_is_published_but_not_in_standard(self):
        (self.root/'packs/Fluffy Special.txt').write_text(scene('Fluffy One'), encoding='utf-8')
        (self.root/'pack-order-Deluxe.txt').write_text('Animations\nFluffy Special\n', encoding='utf-8')
        out = self.root/'factory-named'
        result = build(self.root, out)
        self.assertEqual(result['packs'], 3)
        self.assertEqual((out/'packs.txt').read_text(), 'Animations\nFantasy & Steampunk\n')
        self.assertEqual((out/'editions/Deluxe.txt').read_text(), 'Animations\nFluffy Special\n')
        self.assertTrue((out/'scenes/Fluffy Special/Fluffy One.txt').exists())
        self.assertFalse((self.root/'factory').exists())

    def test_adding_removing_pack_list_entry_controls_visibility(self):
        (self.root/'packs/Fluffy Special.txt').write_text(scene('Fluffy One'), encoding='utf-8')
        out=self.root/'factory-named'
        build(self.root, out)
        self.assertNotIn('Fluffy Special', (out/'packs.txt').read_text())
        self.assertTrue((out/'scenes/Fluffy Special/Fluffy One.txt').exists())
        with (self.root/'pack-order.txt').open('a') as f:
            f.write('Fluffy Special\n')
        build(self.root,out)
        self.assertIn('Fluffy Special', (out/'packs.txt').read_text())
        (self.root/'pack-order.txt').write_text('Animations\nEmpty\nFantasy & Steampunk\n')
        build(self.root,out)
        self.assertNotIn('Fluffy Special', (out/'packs.txt').read_text())
        self.assertTrue((out/'scenes/Fluffy Special/Fluffy One.txt').exists())

    def test_collision(self):
        with self.assertRaisesRegex(ValueError, 'collision'):
            unique_stems(['Test','test'], 'test')

    def test_no_write_to_sources(self):
        with self.assertRaisesRegex(ValueError, 'Refusing'):
            build(self.root, self.root/'packs')

if __name__ == '__main__':
    unittest.main()
