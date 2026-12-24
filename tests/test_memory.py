import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from folderpilot.memory import MemoryStore, PersonalContext
from folderpilot.smart import smart_preview, Ollama
from folderpilot.rules import Rule
from folderpilot.duplicates import ScanCancelled


def reply(context):
    return {'decisions': [dict(id=f['id'], action='move', folder='Projects/Example',
        stem=Path(f['filename_untrusted']).stem, reason='Example project') for f in context['files']]}


class Model:
    def __init__(self, fn=reply): self.fn, self.calls = fn, []
    def check(self): pass
    def suggest_batch(self, context): self.calls.append(context); return self.fn(context)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.base = Path(temp.name); self.root = self.base/'files'; self.root.mkdir()
        self.db = self.base/'history.db'; self.store = MemoryStore(self.db)
        (self.root/'notes.txt').write_text('Example project notes')

    def test_persistence_and_scopes(self):
        self.store.save(None, 'Group by project')
        self.store.save(self.root, 'Use Spanish names')
        self.store.save(self.base/'other', 'Use French names')
        other = MemoryStore(self.db)
        self.assertEqual(other.context(self.root), PersonalContext('Group by project','Use Spanish names'))
        self.assertEqual(other.context(self.root/'child'), PersonalContext('Group by project',''))
        self.assertEqual(other.context(None), PersonalContext('Group by project',''))

    def test_edit_and_remove(self):
        self.store.save(None,'Before'); self.store.save(None,'After')
        self.assertEqual(self.store.context(None).global_preferences,'After')
        self.store.save(None,' '); self.assertFalse(self.store.context(None))
        self.store.save(self.root,'Local'); self.store.clear(); self.assertEqual(self.store.list(),())

    def test_atomic_context(self):
        self.store.save_context(self.root, PersonalContext('Global','Local'))
        self.assertEqual(self.store.context(self.root), PersonalContext('Global','Local'))
        self.store.save_context(self.root, PersonalContext('','New'))
        self.assertEqual(self.store.context(self.root), PersonalContext('','New'))
        with self.assertRaises(ValueError): self.store.save_context(None,PersonalContext('','No folder'))

    def test_validation(self):
        for note in ['x'*2001,'bad\x00note',None]:
            with self.assertRaises(ValueError): self.store.save(None,note)
        with self.assertRaises(ValueError): self.store.save('relative','Note')
        self.assertEqual(self.store.list(),())

    def test_model_opt_in_persistence(self):
        self.assertEqual(self.store.model(),'')
        self.store.save_model('local-example:latest')
        self.assertEqual(MemoryStore(self.db).model(),'local-example:latest')
        with self.assertRaises(ValueError): self.store.save_model('example-cloud')
        self.store.save_model(''); self.assertEqual(MemoryStore(self.db).model(),'')

    def test_context_sent_without_other_scopes_or_paths(self):
        self.store.save(None,'Project groups'); self.store.save(self.root,'School folder'); self.store.save(self.base/'other','Secret other folder')
        model = Model()
        smart_preview(self.root,model=model,instructions='For now by type',personal_context=self.store.context(self.root))
        self.assertEqual(model.calls[0]['saved_preferences'],{'global_preferences':'Project groups','folder_preferences':'School folder'})
        self.assertEqual(model.calls[0]['user_instructions'],'For now by type')
        self.assertNotIn('Secret other folder',json.dumps(model.calls))
        self.assertNotIn(str(self.root),json.dumps(model.calls))

    def test_move_instruction_preserves_saved_naming_preference(self):
        def rename(context):
            result = reply(context)
            result['decisions'][0]['stem'] = 'New project notes'
            return result

        report = smart_preview(self.root, model=Model(rename),
                               instructions='Move to Projects/Example',
                               personal_context=PersonalContext('Preserve filenames'))
        move, = report.plan.moves
        self.assertEqual((move.category, move.name), ('Projects/Example', 'notes.txt'))

    def test_rules_still_protect(self):
        (self.root/'secret.txt').write_text('Secret file excerpt')
        m=Model(); r=smart_preview(self.root,model=m,personal_context=PersonalContext('Group all files'),rules=[Rule('Skip','name_contains','secret','skip')])
        self.assertNotIn('secret.txt',json.dumps(m.calls)); self.assertNotIn('Secret file excerpt',json.dumps(m.calls))
        self.assertEqual(next(x for x in r.plan.moves if x.source=='secret.txt').status,'skipped')

    def test_offline_preference_warning(self):
        r=smart_preview(self.root,personal_context=PersonalContext('Group by project'))
        self.assertTrue(any('not used' in w for w in r.warnings)); self.assertEqual(r.ai_suggestions,0)

    def test_saved_preference_failure_is_not_silent(self):
        with self.assertRaisesRegex(ValueError,'saved preferences'):
            smart_preview(self.root,model=Model(lambda c: {'decisions':[]}),personal_context=PersonalContext('Group by project'))
        self.assertTrue((self.root/'notes.txt').exists())

    def test_repair_validates_second_response(self):
        model=Model(); model.repair_invalid_batch=True
        model.fn=lambda c: reply(c) if 'repair_request' in c else {'decisions':[]}
        r=smart_preview(self.root,model=model,personal_context=PersonalContext('Group by project'))
        self.assertEqual(r.ai_suggestions,1); self.assertEqual(len(model.calls),2)
        self.assertEqual(model.calls[0]['saved_preferences'],model.calls[1]['saved_preferences'])

    def test_repair_never_accepts_unsafe_destination(self):
        def bad(c):
            result=reply(c); result['decisions'][0]['folder']='../outside'; return result
        m=Model(bad); m.repair_invalid_batch=True
        with self.assertRaises(ValueError): smart_preview(self.root,model=m,personal_context=PersonalContext('Example'))
        self.assertEqual(len(m.calls),2); self.assertFalse((self.base/'outside').exists())

    def test_repair_malformed_json(self):
        m=Ollama('local-test')
        def req(method,path,payload=None):
            if method=='GET': return {'models':[{'name':'local-test:latest'}]}
            context=json.loads(payload['prompt'])
            return {'response': json.dumps(reply(context)) if 'repair_request' in context else 'not JSON'}
        with patch.object(m,'_request',side_effect=req) as call:
            r=smart_preview(self.root,model=m,personal_context=PersonalContext('Example'))
        self.assertEqual(call.call_count,3); self.assertEqual(r.ai_suggestions,1)

    def test_cancel_before_repair(self):
        stopped=False
        def bad(c):
            nonlocal stopped; stopped=True; return {'decisions':[]}
        m=Model(bad); m.repair_invalid_batch=True
        with self.assertRaises(ScanCancelled): smart_preview(self.root,model=m,cancelled=lambda:stopped)
        self.assertEqual(len(m.calls),1)

    def test_transport_failure_not_retried(self):
        def bad(c): raise TimeoutError('offline')
        m=Model(bad); m.repair_invalid_batch=True
        r=smart_preview(self.root,model=m)
        self.assertEqual(len(m.calls),1); self.assertEqual(r.ai_suggestions,0); self.assertTrue(r.warnings)

    def test_memory_is_not_inferred_from_files_or_preview(self):
        before=self.store.list(); smart_preview(self.root,model=Model(),personal_context=self.store.context(self.root))
        self.assertEqual(self.store.list(),before)

if __name__=='__main__': unittest.main()
