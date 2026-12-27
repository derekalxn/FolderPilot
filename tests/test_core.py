import tempfile
import unittest
from pathlib import Path
from folderpilot.core import preview, resolve_conflict
from folderpilot.execution import apply, undo
from folderpilot.history import History
from folderpilot.cli import make_demo

class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'files'; self.root.mkdir()
        self.history = History(self.base / 'history.sqlite3')

    def write(self, relative, content='data'):
        p = self.root / relative
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        return p

    def test_demo_preview_is_read_only(self):
        make_demo(self.root)
        plan = preview(self.root)
        self.assertEqual(len(plan.moves), 8)
        self.assertEqual(len(list(self.root.iterdir())),8)
        self.assertIn('Creative',{m.category for m in plan.moves})
        self.assertTrue(all(m.status=='ready' for m in plan.moves))

    def test_moves_and_persistent_undo(self):
        make_demo(self.root)
        plan = preview(self.root)
        batch = apply(plan,self.history)
        self.assertEqual(len(self.history.rows(batch)),8)
        self.assertTrue(all(r['state']=='moved' for r in self.history.rows(batch)))
        self.assertTrue((self.root/'Creative/edit.psd').is_file())
        self.assertFalse((self.root/'edit.psd').exists())
        rows = undo(batch, History(self.history.path))
        self.assertTrue(all(r['state']=='undone' for r in rows))
        self.assertTrue((self.root/'edit.psd').is_file())

    def test_conflict_requires_decision_and_rename(self):
        self.write('report.pdf','new'); self.write('documents/Report.pdf','old')
        plan = preview(self.root)
        self.assertEqual(plan.moves[0].status,'conflict')
        with self.assertRaises(ValueError): apply(plan,self.history)
        plan = resolve_conflict(plan,0,'rename')
        self.assertEqual(plan.moves[0].category,'documents')
        self.assertEqual(plan.moves[0].name,'report (1).pdf')
        batch = apply(plan,self.history)
        self.assertEqual(self.history.rows(batch)[0]['state'],'moved')
        self.assertEqual((self.root/'documents/Report.pdf').read_text(),'old')
        self.assertEqual((self.root/'documents/report (1).pdf').read_text(),'new')

    def test_skip(self):
        self.write('a.txt'); self.write('Documents/a.txt','old')
        plan = resolve_conflict(preview(self.root),0,'skip')
        self.assertFalse(self.history.rows(apply(plan,self.history)))
        self.assertTrue((self.root/'a.txt').exists())

    def test_late_destination_conflict(self):
        self.write('a.txt','new'); plan = preview(self.root)
        self.write('Documents/a.txt','old')
        batch = apply(plan,self.history)
        self.assertEqual(self.history.rows(batch)[0]['state'],'failed')
        self.assertEqual((self.root/'Documents/a.txt').read_text(),'old')
        self.assertEqual((self.root/'a.txt').read_text(),'new')

    def test_changed_source(self):
        self.write('a.txt'); plan = preview(self.root)
        self.write('a.txt','changed contents')
        batch = apply(plan,self.history)
        self.assertEqual(self.history.rows(batch)[0]['state'],'failed')
        self.assertTrue((self.root/'a.txt').exists())

    def test_undo_conflict_and_retry(self):
        self.write('a.txt','original'); batch = apply(preview(self.root),self.history)
        self.write('a.txt','replacement')
        self.assertEqual(undo(batch,self.history)[0]['state'],'undo_failed')
        self.assertEqual((self.root/'a.txt').read_text(),'replacement')
        (self.root/'a.txt').unlink()
        self.assertEqual(undo(batch,self.history)[0]['state'],'undone')
        self.assertEqual((self.root/'a.txt').read_text(),'original')

    def test_undo_edited_file(self):
        self.write('a.txt'); batch = apply(preview(self.root),self.history)
        self.write('Documents/a.txt','edited after move')
        self.assertEqual(undo(batch,self.history)[0]['state'],'undo_failed')
        self.assertTrue((self.root/'Documents/a.txt').exists())

    def test_ignore_hidden_directories_links(self):
        self.write('.hidden'); self.write('sub/a.txt'); self.write('real.txt')
        (self.root/'link.txt').symlink_to(self.root/'real.txt')
        plan = preview(self.root)
        self.assertEqual([m.source for m in plan.moves],['real.txt'])
        self.assertEqual(set(plan.skipped),{'.hidden','sub','link.txt'})

    def test_symlink_category_blocked(self):
        self.write('a.txt'); other = self.base/'other'; other.mkdir()
        (self.root/'Documents').symlink_to(other, target_is_directory=True)
        self.assertEqual(preview(self.root).moves[0].status,'blocked')
        self.assertFalse(list(other.iterdir()))

    def test_category_symlink_after_preview(self):
        self.write('a.txt'); plan = preview(self.root)
        other = self.base/'other'; other.mkdir()
        (self.root/'Documents').symlink_to(other, target_is_directory=True)
        self.assertEqual(self.history.rows(apply(plan,self.history))[0]['state'],'failed')
        self.assertTrue((self.root/'a.txt').exists())
        self.assertFalse(list(other.iterdir()))

    def test_pending_not_automatically_undone(self):
        self.write('a.txt'); plan = preview(self.root)
        self.history.record('test',plan,plan.moves[0])
        # Nothing moved: the record is closed, not undone.
        self.assertEqual(undo('test',self.history)[0]['state'],'failed')
        self.assertTrue((self.root/'a.txt').exists())

    def test_root_changed(self):
        self.write('a.txt'); plan = preview(self.root)
        self.root.rename(self.base/'old'); self.root.mkdir(); self.write('a.txt')
        self.assertEqual(self.history.rows(apply(plan,self.history))[0]['state'],'failed')
        self.assertTrue((self.root/'a.txt').exists())

if __name__ == '__main__': unittest.main()
