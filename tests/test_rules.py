import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from folderpilot.rules import Rule, RuleStore, load_rules
from folderpilot.core import preview, change_destination, resolve_conflict
from folderpilot.execution import apply, undo
from folderpilot.history import History


class RuleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.base = Path(temp.name); self.root = self.base/'files'; self.root.mkdir()
        self.db = self.base/'local.sqlite3'; self.store = RuleStore(self.db)

    def write(self, name, text='fixture'):
        p = self.root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_text(text); return p

    def rule(self, **kw):
        return Rule(**({'label':'Nautilus','kind':'name_contains','pattern':'nautilus', 'destination':'Projects/Nautilus'} | kw))

    def plan(self, **kw):
        return preview(self.root, rules=load_rules(self.db), **kw)

    def test_persistence_edit_disable_delete(self):
        rule = self.store.save(self.rule())
        self.assertEqual(RuleStore(self.db).list(),(rule,))
        changed = replace(rule, enabled=False, destination='School', priority=5)
        self.store.save(changed)
        self.assertEqual(load_rules(self.db),(changed,))
        self.store.delete(rule.id); self.assertEqual(load_rules(self.db),())
        with self.assertRaises(ValueError): self.store.save(changed)

    def test_missing_db_does_not_create(self):
        p=self.base/'missing.db'; self.assertEqual(load_rules(p),()); self.assertFalse(p.exists())

    def test_name_case_and_unicode(self):
        self.store.save(self.rule(pattern='café'))
        self.write('CAFE\u0301.pdf'); m=self.plan().moves[0]
        self.assertEqual(m.category,'Projects/Nautilus'); self.assertIn('Personal rule: Nautilus',m.explanation)

    def test_extension_category_priority(self):
        self.write('photo.PSD')
        self.store.save(self.rule(kind='category',pattern='Creative',destination='Design',priority=20))
        self.store.save(self.rule(kind='extension',pattern='.psd',destination='Photoshop',priority=10))
        self.assertEqual(self.plan().moves[0].category,'Photoshop')

    def test_scope_precedes_global(self):
        self.write('Nautilus.pdf')
        self.store.save(self.rule(priority=0))
        self.store.save(self.rule(destination='Local',scope=str(self.root),priority=100))
        self.store.save(self.rule(destination='Wrong',scope=str(self.base/'other'),priority=0))
        self.assertEqual(self.plan().moves[0].category,'Local')

    def test_first_match_tie_and_disabled(self):
        self.write('Nautilus.pdf')
        first=self.store.save(self.rule(destination='First')); self.store.save(self.rule(destination='Second'))
        self.assertEqual(self.plan().moves[0].category,'First')
        self.store.save(replace(first,enabled=False)); self.assertEqual(self.plan().moves[0].category,'Second')

    def test_skip_and_session_override(self):
        p=self.write('Nautilus.pdf'); self.store.save(self.rule(action='skip'))
        plan=self.plan(); self.assertEqual(plan.moves[0].status,'skipped')
        self.assertEqual(History(self.db).rows(apply(plan,History(self.db))),[]); self.assertTrue(p.exists())
        self.assertEqual(self.plan(routes={'Documents':'Explicit'}).moves[0].category,'Explicit')

    def test_standard_mode_still_uses_rules(self):
        self.write('Nautilus.pdf'); self.store.save(self.rule())
        self.assertEqual(self.plan(mode='standard').moves[0].category,'Projects/Nautilus')
        self.assertEqual(preview(self.root,mode='standard').moves[0].category,'Documents')

    def test_nested_create_multiple_and_undo(self):
        self.write('Nautilus.pdf','a'); self.write('Nautilus.txt','b'); self.store.save(self.rule())
        plan=self.plan(); self.assertFalse((self.root/'Projects').exists())
        history=History(self.db); batch=apply(plan,history)
        self.assertTrue(all(r['state']=='moved' for r in history.rows(batch)))
        self.assertEqual((self.root/'Projects/Nautilus/Nautilus.pdf').read_text(),'a')
        self.assertTrue(all(r['state']=='undone' for r in undo(batch,history)))
        self.assertEqual((self.root/'Nautilus.txt').read_text(),'b')

    def test_nested_existing_case_and_conflict(self):
        self.write('Nautilus.pdf','new'); self.write('projects/NAUTILUS/Nautilus.pdf','old'); self.store.save(self.rule())
        plan=self.plan(); self.assertEqual(plan.moves[0].category,'projects/NAUTILUS'); self.assertEqual(plan.moves[0].status,'conflict')
        plan=resolve_conflict(plan,0,'rename'); history=History(self.db); batch=apply(plan,history)
        self.assertEqual(history.rows(batch)[0]['state'],'moved'); self.assertEqual((self.root/'projects/NAUTILUS/Nautilus.pdf').read_text(),'old')
        self.assertEqual((self.root/'projects/NAUTILUS/Nautilus (1).pdf').read_text(),'new')

    def test_nested_symlink_and_file_blocked(self):
        self.write('Nautilus.pdf'); self.store.save(self.rule()); (self.base/'outside').mkdir()
        (self.root/'Projects').symlink_to(self.base/'outside',target_is_directory=True)
        self.assertEqual(self.plan().moves[0].status,'blocked'); (self.root/'Projects').unlink()
        self.write('Projects/Nautilus'); self.assertEqual(self.plan().moves[0].status,'blocked')

    def test_nested_parent_replaced(self):
        self.write('Nautilus.pdf'); self.write('Projects/Nautilus/existing.txt'); self.store.save(self.rule())
        plan=self.plan(); (self.root/'Projects').rename(self.root/'Old'); (self.root/'Projects').mkdir()
        history=History(self.db); batch=apply(plan,history)
        self.assertEqual(history.rows(batch)[0]['state'],'failed'); self.assertTrue((self.root/'Nautilus.pdf').exists())

    def test_new_path_appears_after_preview(self):
        self.write('Nautilus.pdf'); self.store.save(self.rule()); plan=self.plan()
        (self.root/'Projects').mkdir(); history=History(self.db); batch=apply(plan,history)
        self.assertEqual(history.rows(batch)[0]['state'],'failed'); self.assertTrue((self.root/'Nautilus.pdf').exists())

    def test_invalid_rules(self):
        for name in ('../escape','/tmp','Projects/../outside','Projects/.hidden','App.app/Sub','Projects//Sub','Projects/','C:\\test',''):
            with self.subTest(name=name), self.assertRaises(ValueError): self.store.save(self.rule(destination=name))
        for options in ({'kind':'unknown'},{'priority':-1},{'scope':'relative'},{'kind':'extension','pattern':'*.pdf'},{'kind':'category','pattern':'Invalid'}):
            with self.subTest(options=options), self.assertRaises(ValueError): self.store.save(self.rule(**options))

    def test_manual_nested_override(self):
        self.write('Nautilus.pdf'); self.store.save(self.rule()); plan=change_destination(self.plan(),0,'Personal/School')
        self.assertEqual(plan.moves[0].category,'Personal/School'); history=History(self.db); batch=apply(plan,history)
        self.assertEqual(history.rows(batch)[0]['state'],'moved')

    def test_saving_rules_does_not_touch_files(self):
        p=self.write('Nautilus.pdf'); before=p.stat().st_mtime_ns
        self.store.save(self.rule()); self.plan(); self.assertEqual(p.stat().st_mtime_ns,before); self.assertEqual(p.read_text(),'fixture')
        self.assertFalse((self.root/'Projects').exists())

if __name__=='__main__': unittest.main()
