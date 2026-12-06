import sys
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_factory_catalogue import build
from split_box_packs import build as build_chunks
from update_factory_data import changed_packs, paged_catalogue, register_new_packs, sync


UUID_A = "281319ce-5b97-4e30-f8ed-83a442147a5a"
UUID_B = "e6510a1d-c0ab-842b-301e-d47d1dccd2e2"
PANELS = ("F", "C", "W1", "W2", "W3", "W4")


def body(name, uuid=UUID_A):
    fields = f"{uuid}|<1,1,0>|<0,0,0>|0|<1,1,1>|1|1"
    return "\n".join([f"[{name}]"] + [f"{p}={fields}" for p in PANELS]) + "\n"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def make_repo(path):
    (path / "packs").mkdir()
    (path / "packs" / "Patterns 3.txt").write_text(body("Abstract-828") + "\n" + body("Keep-Me"))
    (path / "packs" / "Animations.txt").write_text(body("TR Rustic Window"))
    (path / "pack-order.txt").write_text("Patterns 3\nAnimations\n")
    build(path, path / "factory-stage", None)
    shutil.move(str(path / "factory-stage"), str(path / "factory"))
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    git(path, "config", "user.email", "example@example.com")
    git(path, "config", "user.name", "Test")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "baseline")


class AutoSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="box-factory-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        make_repo(self.root)

    def test_initial_catalogue_ignores_empty_listed_pack(self):
        (self.root / "packs" / "New 1.txt").write_text("# reserved\n")
        (self.root / "pack-order.txt").write_text("Patterns 3\nNew 1\nAnimations\n")
        build(self.root, self.root / "empty-stage", None)
        text = (self.root / "empty-stage" / "index.txt").read_text()
        self.assertNotIn("New 1", text)
        self.assertIn("PACK|002|1|Animations", text)

    def test_listed_empty_pack_does_not_block_sync_or_reuse_id(self):
        before = git(self.root, "rev-parse", "HEAD")
        (self.root / "packs" / "New 1.txt").write_text("# reserved for future scenes\n")
        (self.root / "pack-order.txt").write_text("Patterns 3\nNew 1\nAnimations\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "reserve empty pack")
        sync(self.root, before=before)
        self.assertNotIn("New 1", (self.root / "factory" / "index.txt").read_text())
        self.assertIn("PACK|001|1|Animations", (self.root / "factory" / "index.txt").read_text())
        before = git(self.root, "rev-parse", "HEAD")
        (self.root / "packs" / "New 1.txt").write_text(body("First Scene"))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "fill pack")
        sync(self.root, before=before)
        self.assertIn("PACK|002|1|New 1", (self.root / "factory" / "index.txt").read_text())
        before = git(self.root, "rev-parse", "HEAD")
        (self.root / "packs" / "New 1.txt").write_text("# temporarily empty\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "empty existing pack")
        sync(self.root, before=before)
        self.assertNotIn("New 1", (self.root / "factory" / "index.txt").read_text())
        before = git(self.root, "rev-parse", "HEAD")
        (self.root / "packs" / "New 1.txt").write_text(body("Restored Scene"))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "refill pack")
        sync(self.root, before=before)
        self.assertIn("PACK|002|1|New 1", (self.root / "factory" / "index.txt").read_text())

    def test_push_updates_only_modified_scene_slots(self):
        # Imagine a published scene was hand-tuned on GitHub. A later edit to
        # another scene in the same source pack must not erase that tuning.
        online = self.root / "factory" / "scenes" / "000" / "001.txt"
        tuned = online.read_text().replace("<1,1,1>|1|1", "<0.7,0.7,0.7>|1|1")
        online.write_text(tuned)
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "online texture adjustment")
        before = git(self.root, "rev-parse", "HEAD")

        (self.root / "packs" / "Patterns 3.txt").write_text(
            body("New Abstract") + "\n" + body("Keep-Me")
        )
        (self.root / "packs" / "Animations.txt").write_text(body("Moving GIF"))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "source name changes")
        result = sync(self.root, before=before)
        self.assertEqual(result["packs"], 2)
        self.assertEqual(result["scenes"], 2)
        self.assertEqual(online.read_text(), tuned)
        self.assertTrue((self.root / "factory" / "scenes" / "000" / "000.txt").read_text().startswith("[New Abstract]"))
        self.assertTrue((self.root / "factory" / "scenes" / "001" / "000.txt").read_text().startswith("[Moving GIF]"))
        self.assertIn("SCENE|000|Moving GIF", (self.root / "factory" / "indexes" / "001.txt").read_text())

    def test_manual_catchup_preserves_unrenamed_scene_body(self):
        tuned_path = self.root / "factory" / "scenes" / "000" / "001.txt"
        tuned_path.write_text(tuned_path.read_text().replace("<1,1,1>|1|1", "<0.4,0.4,0.4>|1|1"))
        saved = tuned_path.read_text()
        (self.root / "packs" / "Patterns 3.txt").write_text(
            body("New Abstract") + "\n" + body("Keep-Me", UUID_B)
        )
        result = sync(self.root, manual_packs="Patterns 3")
        self.assertEqual(result["packs"], 1)
        self.assertEqual(result["scenes"], 1)  # only the newly named scene
        self.assertEqual(tuned_path.read_text(), saved)
        self.assertTrue((self.root / "factory" / "scenes" / "000" / "000.txt").read_text().startswith("[New Abstract]"))

    def test_new_pack_appended_only(self):
        before = git(self.root, "rev-parse", "HEAD")
        (self.root / "packs" / "New Textures.txt").write_text(body("Orange-122"))
        (self.root / "pack-order.txt").write_text("Patterns 3\nAnimations\nNew Textures\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "append pack")
        sync(self.root, before=before)
        root_index = (self.root / "factory" / "index.txt").read_text()
        self.assertIn("PACK|002|1|New Textures", root_index)
        self.assertTrue((self.root / "factory" / "scenes" / "002" / "000.txt").exists())

    def test_same_name_texture_edit_is_published_on_push(self):
        before = git(self.root, "rev-parse", "HEAD")
        (self.root / "packs" / "Animations.txt").write_text(body("TR Rustic Window", UUID_B))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "new texture, same scene name")
        result = sync(self.root, before=before)
        self.assertEqual(result["scenes"], 1)
        self.assertIn(UUID_B, (self.root / "factory" / "scenes" / "001" / "000.txt").read_text())

    def test_reorder_changes_display_only_and_preserves_pack_ids_and_scenes(self):
        # Reordering only changes the displayed pack order, not published IDs.
        old_animations = (self.root / "factory" / "scenes" / "001" / "000.txt").read_bytes()
        old_patterns = (self.root / "factory" / "scenes" / "000" / "000.txt").read_bytes()
        (self.root / "pack-order.txt").write_text("Animations\nPatterns 3\n")
        result = sync(self.root, manual_packs="Patterns 3")
        self.assertEqual(result["scenes"], 0)
        self.assertEqual((self.root / "factory" / "index.txt").read_text(),
                         "BOXFACTORY=1\nPACK|001|1|Animations\nPACK|000|2|Patterns 3\n")
        self.assertEqual((self.root / "factory" / "scenes" / "001" / "000.txt").read_bytes(), old_animations)
        self.assertEqual((self.root / "factory" / "scenes" / "000" / "000.txt").read_bytes(), old_patterns)

    def test_source_gif_with_spaces_becomes_encoded_factory_scene(self):
        before = git(self.root, "rev-parse", "HEAD")
        source = self.root / "packs" / "Animations.txt"
        media = "https://raw.githubusercontent.com/gemmavelvetleaf/The-Box-Data/main/GIF/People Machine.gif"
        source.write_text(body("TR People Machine") + "UW1=" + media + "\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "new animation with human-readable URL")

        result = sync(self.root, before=before)
        published = (self.root / "factory" / "scenes" / "001" / "000.txt").read_text()
        self.assertEqual(result["scenes"], 1)
        self.assertIn("GIF/People%20Machine.gif", published)
        self.assertIn("GIF/People Machine.gif", source.read_text())

    def test_tool_only_push_repairs_old_urls_preserving_manual_tweaks(self):
        scene_path = self.root / "factory" / "scenes" / "001" / "000.txt"
        source = scene_path.read_text().replace("<1,1,1>|1|1", "<0.3,0.3,0.3>|1|1")
        scene_path.write_text(
            source + "UW1=https://example.com/GIF/People Machine.gif?title=Old Version|2|2\n"
        )
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "previously published URL")
        before = git(self.root, "rev-parse", "HEAD")

        result = sync(self.root, before=before)
        published = scene_path.read_text()
        self.assertEqual(result["packs"], 0)
        self.assertEqual(result["files"], 3)  # URL repair + new paged catalogue files
        self.assertIn("People%20Machine.gif?title=Old%20Version|2|2", published)
        self.assertIn("<0.3,0.3,0.3>|1|1", published)

    def test_auto_registers_complete_new_packs_in_natural_order(self):
        before = (self.root / "pack-order.txt").read_text()
        for number in (10, 2, 1):
            (self.root / "packs" / f"New Textures {number}.txt").write_text(
                body(f"Texture-{number}")
            )
        registered = register_new_packs(self.root)
        self.assertEqual(registered, ["New Textures 1", "New Textures 2", "New Textures 10"])
        self.assertEqual(
            (self.root / "pack-order.txt").read_text(),
            before + "New Textures 1\nNew Textures 2\nNew Textures 10\n",
        )
        self.assertEqual(register_new_packs(self.root), [])  # no duplicate append
        build_chunks(self.root)  # the next workflow step sees all the new packs
        sync(self.root, before=git(self.root, "rev-parse", "HEAD"))
        lines = (self.root / "factory" / "index.txt").read_text()
        self.assertIn("PACK|002|1|New Textures 1", lines)
        self.assertIn("PACK|003|1|New Textures 2", lines)
        self.assertIn("PACK|004|1|New Textures 10", lines)

    def test_miscellaneous_reports_cannot_register_or_trigger_updates(self):
        order_file = self.root / "pack-order.txt"
        before_order = order_file.read_bytes()
        reports = {
            "Box-Scene-Name-Check-20261205-054931.txt": "Duplicate scene report\n",
            "Duplicate Search.txt": "Scene,Repeated\nFoo,2\n",
            "Notes.txt": "# review later\nNotes follow\n",
            "Box-Scene-Name-Check-20261205-054931.csv": "scene,count\nSame Name,2\n",
            "temp-report.ps1": "Write-Host 'report'\n",
        }
        for filename, data in reports.items():
            (self.root / "packs" / filename).write_text(data)
        self.assertEqual(register_new_packs(self.root), [])
        self.assertEqual(order_file.read_bytes(), before_order)
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "diagnostic files")
        base = git(self.root, "rev-parse", "HEAD")
        for filename in reports:
            (self.root / "packs" / filename).write_text(reports[filename] + "changed\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "change diagnostics")
        self.assertEqual(changed_packs(self.root, base), set())

    def test_invalid_unlisted_pack_does_not_modify_order(self):
        order_file = self.root / "pack-order.txt"
        existing = order_file.read_bytes()
        (self.root / "packs" / "Bad Draft.txt").write_text("[Unfinished]\nF=not-a-uuid\n")
        with self.assertRaisesRegex(ValueError, "panel requires 7"):
            register_new_packs(self.root)
        self.assertEqual(order_file.read_bytes(), existing)

    def test_empty_reserved_pack_is_not_auto_registered(self):
        (self.root / "packs" / "Future Pack.txt").write_text(
            "# reserved\nVERSION=draft\nPACK=Future Pack\n"
        )
        self.assertEqual(register_new_packs(self.root), [])
        self.assertNotIn("Future Pack", (self.root / "pack-order.txt").read_text())

    def test_auto_registration_accepts_more_than_32_packs(self):
        order_file = self.root / "pack-order.txt"
        for number in range(31):
            (self.root / "packs" / f"New {number:02}.txt").write_text(body(f"Scene-{number}"))
        registered = register_new_packs(self.root)
        self.assertEqual(registered, [f"New {number:02}" for number in range(31)])
        ordered = order_file.read_text().splitlines()
        self.assertEqual(len(ordered), 33)
        self.assertEqual(ordered[:2], ["Patterns 3", "Animations"])
        self.assertEqual(ordered[2:], registered)
        self.assertEqual(register_new_packs(self.root), [])  # second run is safe

    def test_26_pack_catalogue_uses_two_small_v9l_pages(self):
        entries = [f"PACK|{i:03}|1|Pack {i:02}" for i in range(26)]
        meta, pages = paged_catalogue(entries)
        self.assertEqual(meta, "BOXCATALOG=1|26|18\n")
        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0].splitlines()[0], "BOXPAGE=1|000|0|18")
        self.assertEqual(pages[1].splitlines()[0], "BOXPAGE=1|001|18|8")
        self.assertEqual(pages[0].splitlines()[1:], entries[:18])
        self.assertEqual(pages[1].splitlines()[1:], entries[18:])

    def test_tool_only_push_publishes_paged_catalogue_without_scene_changes(self):
        before = git(self.root, "rev-parse", "HEAD")
        result = sync(self.root, before=before)
        self.assertEqual(result["packs"], 0)
        self.assertEqual(result["scenes"], 0)
        self.assertEqual(result["files"], 2)  # catalog.txt + pages/000.txt
        self.assertEqual(
            (self.root / "factory" / "catalog.txt").read_text(),
            "BOXCATALOG=1|2|18\n",
        )
        self.assertEqual(
            (self.root / "factory" / "pages" / "000.txt").read_text(),
            "BOXPAGE=1|000|0|2\nPACK|000|2|Patterns 3\nPACK|001|1|Animations\n",
        )
        self.assertEqual(sync(self.root, before=before)["files"], 0)

    def test_full_auto_registration_updates_paged_catalogue(self):
        for i in range(24):
            (self.root / "packs" / f"Extra {i:02}.txt").write_text(body(f"Scene-{i}"))
        self.assertEqual(len(register_new_packs(self.root)), 24)
        sync(self.root, before=git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(
            (self.root / "factory" / "catalog.txt").read_text(),
            "BOXCATALOG=1|26|18\n",
        )
        self.assertTrue(
            (self.root / "factory" / "pages" / "001.txt").read_text()
            .startswith("BOXPAGE=1|001|18|8\nPACK|018|1|Extra 16\n")
        )
        self.assertIn("PACK|025|1|Extra 23", (self.root / "factory" / "index.txt").read_text())


if __name__ == "__main__":
    unittest.main()
