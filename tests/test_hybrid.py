import tempfile
import unittest
from pathlib import Path
from folderpilot.core import preview, change_destination, skip_move, resolve_conflict
from folderpilot.execution import apply, undo
from folderpilot.history import History
from folderpilot.cli import make_demo

class HybridTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'files'
        self.root.mkdir()
        self.history = History(Path(temp.name) / 'history.db')

    def write(self, name, data='test'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)
        return path

    def get(self, filename, **kwargs):
        return next(m for m in preview(self.root, **kwargs).moves if m.source == filename)

    def test_aliases_empty_and_accent_insensitive(self):
        (self.root / 'FOTOGRAFIA').mkdir()
        (self.root / 'Diseño').mkdir()
        self.write('a.jpg'); self.write('b.psd')
        self.assertEqual(self.get('a.jpg').category, 'FOTOGRAFIA')
        self.assertEqual(self.get('b.psd').category, 'Diseño')
        self.assertEqual(self.get('a.jpg').classification, 'Images')

    def test_canonical_priority_and_standard_mode(self):
        (self.root / 'Photos').mkdir(); self.write('a.jpg')
        self.assertEqual(self.get('a.jpg', mode='standard').category, 'Images')
        (self.root / 'images').mkdir()
        self.assertEqual(self.get('a.jpg').category, 'images')

    def test_adaptive_pattern_and_fallback(self):
        for name in ('a.pdf','b.docx','c.txt'):
            self.write('Universidad/' + name)
        self.write('essay.pdf'); self.write('audio.mp3')
        m = self.get('essay.pdf')
        self.assertEqual(m.category, 'Universidad')
        self.assertIn('3/3', m.explanation)
        self.assertEqual(self.get('audio.mp3').category, 'Audio')

    def test_small_sample_mixed_and_unknown(self):
        self.write('Personal/a.pdf'); self.write('Personal/b.pdf'); self.write('a.pdf')
        self.assertEqual(self.get('a.pdf').category, 'Documents')
        self.write('Personal/c.pdf'); self.write('Personal/d.unknown')
        self.assertEqual(self.get('a.pdf').category, 'Documents')
        self.write('a.unknown')
        self.assertEqual(self.get('a.unknown').category, 'Other')
        self.write('Personal/e.pdf')
        self.assertEqual(self.get('a.pdf').category, 'Personal')

    def test_ambiguous_names_and_patterns(self):
        (self.root / 'Photos').mkdir(); (self.root / 'Fotos').mkdir(); self.write('a.jpg')
        self.assertEqual(self.get('a.jpg').category, 'Images')
        self.assertIn('Multiple', self.get('a.jpg').explanation)
        for folder in ('Alpha', 'Beta'):
            for n in range(3): self.write(f'{folder}/{n}.pdf')
        self.write('a.pdf')
        self.assertEqual(self.get('a.pdf').category, 'Documents')

    def test_override_and_invalid_override(self):
        (self.root / 'Documents').mkdir(); self.write('a.pdf')
        self.assertEqual(self.get('a.pdf', routes={'Documents':'School'}).category, 'School')
        for bad in ('../outside', '.hidden', 'Example.app', 'a/b', ''):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                preview(self.root, routes={'Documents':bad})

    def test_hidden_packages_symlinks_and_nonrecursive(self):
        for folder in ('.hidden', 'App.app', 'Nested/sub'):
            for n in range(3): self.write(f'{folder}/{n}.pdf')
        (self.root / 'Docs').symlink_to(self.root / '.hidden', target_is_directory=True)
        self.write('a.pdf')
        self.assertEqual(self.get('a.pdf').category, 'Documents')

    def test_named_category_not_inferred_for_other_type(self):
        for n in range(3): self.write(f'Photos/{n}.pdf')
        self.write('a.pdf')
        self.assertEqual(self.get('a.pdf').category, 'Documents')

    def test_redirect_conflict_and_undo(self):
        self.write('a.pdf','new'); self.write('School/a.pdf','old')
        plan = change_destination(preview(self.root), 0, 'School')
        self.assertEqual(plan.moves[0].status, 'conflict')
        plan = resolve_conflict(plan, 0, 'rename')
        self.assertEqual(plan.moves[0].name,'a (1).pdf')
        batch = apply(plan, self.history)
        self.assertEqual((self.root/'School/a.pdf').read_text(),'old')
        self.assertEqual((self.root/'School/a (1).pdf').read_text(),'new')
        self.assertEqual(undo(batch,self.history)[0]['state'],'undone')
        self.assertEqual((self.root/'a.pdf').read_text(),'new')

    def test_redirect_skip_and_restore_selection(self):
        self.write('a.pdf'); self.write('b.pdf')
        plan = skip_move(preview(self.root), 0)
        self.assertEqual(plan.moves[0].status,'skipped')
        batch = apply(plan,self.history)
        self.assertEqual(len(self.history.rows(batch)),1)
        self.assertTrue((self.root/'a.pdf').exists())
        self.assertEqual(change_destination(plan,0,'School').moves[0].status,'ready')

    def test_existing_destination_replaced(self):
        self.write('Photos/a.jpg'); self.write('b.jpg')
        plan = preview(self.root)
        (self.root/'Photos').rename(self.root/'OldPhotos')
        (self.root/'Photos').mkdir()
        batch = apply(plan,self.history)
        self.assertEqual(self.history.rows(batch)[0]['state'],'failed')
        self.assertTrue((self.root/'b.jpg').exists())
        self.assertFalse((self.root/'Photos/b.jpg').exists())

    def test_hybrid_demo_end_to_end(self):
        make_demo(self.root, hybrid=True)
        plan = preview(self.root)
        self.assertEqual(len(plan.moves),8)
        self.assertEqual(self.get('report.pdf').category,'Universidad')
        self.assertEqual(self.get('photo.jpg').category,'Fotografía')
        batch = apply(plan,self.history)
        self.assertTrue(all(r['state']=='moved' for r in self.history.rows(batch)))
        self.assertTrue(all(r['state']=='undone' for r in undo(batch,self.history)))
        self.assertTrue((self.root/'Universidad/lecture.pdf').exists())
        self.assertTrue((self.root/'report.pdf').exists())

if __name__ == '__main__': unittest.main()
