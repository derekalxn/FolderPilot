"""Collection planning contract, safety, and mocked Ollama transport."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from folderpilot.smart import Ollama, smart_preview
from folderpilot.rules import Rule
from folderpilot.execution import apply, undo
from folderpilot.history import History
from folderpilot.duplicates import ScanCancelled


def response(context):
    return {'decisions': [dict(id=f['id'], action='move', folder='Projects/Nautilus',
        stem=Path(f['filename_untrusted']).stem, reason='Shared project name') for f in context['files']]}

class Model:
    def __init__(self, fn=response): self.fn, self.calls = fn, []
    def check(self): pass
    def suggest_batch(self, context):
        self.calls.append(context)
        return self.fn(context)

class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/'files'; self.root.mkdir()
    def put(self, name, data='Project notes'):
        p = self.root/name; p.write_text(data); return p
    def test_collection_context_and_undo(self):
        names = ['Nautilus notes.txt','Nautilus logo.png','Nautilus pitch.pptx']
        for i,n in enumerate(names): self.put(n, str(i))
        model = Model(); report = smart_preview(self.root, model=model, instructions='Group by project')
        self.assertEqual(len(model.calls),1)
        self.assertEqual(set(model.calls[0]['collection_filenames_untrusted']),set(names))
        self.assertEqual(model.calls[0]['user_instructions'],'Group by project')
        self.assertEqual(report.ai_suggestions,3)
        self.assertTrue(all(m.category=='Projects/Nautilus' for m in report.plan.moves))
        self.assertEqual(set(p.name for p in self.root.iterdir()),set(names))
        h=History(self.root.parent/'history.db'); batch=apply(report.plan,h)
        self.assertEqual([r['state'] for r in h.rows(batch)],['moved']*3)
        undo(batch,h)
        for i,n in enumerate(names): self.assertEqual((self.root/n).read_text(),str(i))
    def test_large_context_keeps_active_filenames_and_bounds_repeated_peers(self):
        for index in range(26):
            self.put(f'file{index:02}.txt')
        model = Model()
        report = smart_preview(self.root, model=model)
        self.assertEqual(report.ai_suggestions, 26)
        self.assertEqual(len(model.calls), 5)
        for call in model.calls:
            active = {item['filename_untrusted'] for item in call['files']}
            self.assertLessEqual(len(call['collection_filenames_untrusted']), len(active) + 6)
            self.assertTrue(active.issubset(call['collection_filenames_untrusted']))
            self.assertEqual(call['collection_total'], 26)

    def test_batches_share_destinations(self):
        for i in range(13): self.put(f'project_{i:02}.txt')
        model=Model(); report=smart_preview(self.root, model=model)
        self.assertEqual([len(c['files']) for c in model.calls],[6,6,1])
        self.assertEqual(model.calls[1]['previous_destinations'],['Projects/Nautilus'])
        self.assertEqual(report.ai_suggestions,13)
    def test_keep_is_skipped(self):
        self.put('notes.txt')
        def keep(c): return {'decisions':[dict(id=c['files'][0]['id'],action='keep',folder='',stem='',reason='Already organized')]}
        r=smart_preview(self.root,model=Model(keep)); self.assertEqual(r.plan.moves[0].status,'skipped')
        self.assertEqual(r.ai_suggestions,1)
    def test_personal_rules_not_sent(self):
        self.put('Private.txt','Secret'); self.put('Public.txt')
        rule=Rule('Private','name_contains','Private','skip')
        model=Model(); r=smart_preview(self.root, model=model,rules=[rule])
        self.assertNotIn('Private',json.dumps(model.calls)); self.assertNotIn('Secret',json.dumps(model.calls))
        self.assertEqual(next(m for m in r.plan.moves if m.source=='Private.txt').status,'skipped')
    def test_invalid_response_fallback(self):
        self.put('notes.txt')
        for change in ({'folder':'../outside'}, {'action':'delete'}, {'stem':'a/b'}, {'id':'unknown'}, {'reason':'bad\nline'}, {'extra':True}):
            def bad(c):
                r=response(c); r['decisions'][0].update(change); return r
            with self.subTest(change=change):
                r=smart_preview(self.root,model=Model(bad)); self.assertEqual(r.ai_suggestions,0); self.assertTrue(r.warnings)
    def test_duplicate_and_missing_ids(self):
        self.put('a.txt'); self.put('b.txt')
        for mode in ('missing','duplicate'):
            def bad(c):
                r=response(c); r['decisions']=r['decisions'][:1] if mode=='missing' else [r['decisions'][0]]*2; return r
            with self.subTest(mode=mode):
                r=smart_preview(self.root,model=Model(bad)); self.assertEqual(r.ai_suggestions,0)
    def test_instruction_failure_does_not_return_partial_plan(self):
        for i in range(7): self.put(f'f{i}.txt')
        def bad(c): return response(c) if len(c['files'])==6 else {'decisions':[]}
        with self.assertRaisesRegex(ValueError,'complete valid plan'):
            smart_preview(self.root,model=Model(bad),instructions='Group by project')
        self.assertEqual(len(list(self.root.iterdir())),7)
    def test_cancellation_after_request(self):
        self.put('notes.txt'); stopped=False
        def cancel(c):
            nonlocal stopped; stopped=True; return response(c)
        with self.assertRaises(ScanCancelled): smart_preview(self.root,model=Model(cancel),cancelled=lambda:stopped)
    def test_file_modified_during_model_call(self):
        p=self.put('notes.txt')
        def edit(c): p.write_text('Different data changed'); return response(c)
        with self.assertRaisesRegex(ValueError,'changed during AI'): smart_preview(self.root,model=Model(edit))
    def test_new_file_during_model_call(self):
        self.put('notes.txt')
        def edit(c): self.put('new.txt'); return response(c)
        with self.assertRaisesRegex(ValueError,'changed during AI'): smart_preview(self.root,model=Model(edit))
    def test_existing_symlink_destination_blocked(self):
        self.put('notes.txt'); outside=self.root.parent/'outside'; outside.mkdir(); (self.root/'Projects').symlink_to(outside,target_is_directory=True)
        r=smart_preview(self.root,model=Model()); self.assertEqual(r.plan.moves[0].status,'blocked'); self.assertFalse(list(outside.iterdir()))
    def test_bounded_excerpt_and_instructions(self):
        self.put('notes.txt','a'*10000); model=Model(); smart_preview(self.root,model=model)
        self.assertEqual(len(model.calls[0]['files'][0]['excerpt_untrusted']),1200)
        with self.assertRaisesRegex(ValueError,'2000'): smart_preview(self.root,model=model,instructions='x'*2001)
    def test_ollama_structured_request(self):
        self.put('notes.txt'); model=Ollama('local-test')
        def request(method,path,payload=None):
            if method=='GET': return {'models':[{'name':'local-test:latest'}]}
            self.assertEqual(path,'/api/generate'); self.assertFalse(payload['stream']); self.assertEqual(payload['format']['type'],'object')
            return {'response':json.dumps(response(json.loads(payload['prompt']))),'done_reason':'stop'}
        with patch.object(model,'_request',side_effect=request) as m:
            r=smart_preview(self.root,model=model); self.assertEqual(r.ai_suggestions,1); self.assertEqual(m.call_count,2)
    def test_truncated_response(self):
        model=Ollama('local-test')
        with patch.object(model,'_request',return_value={'done_reason':'length','response':'{}'}):
            with self.assertRaisesRegex(ValueError,'Incomplete'): model.suggest_batch({})

if __name__=='__main__': unittest.main()
