import json
import os
from dataclasses import replace
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from folderpilot.analysis_cache import AnalysisCache
from folderpilot.learning import LearningStore
from folderpilot.core import preview, change_destination, signature
from folderpilot.execution import apply, undo
from folderpilot.history import History
from folderpilot.smart import _extract_excerpt, read_excerpt, smart_preview
from folderpilot.memory import PersonalContext, MemoryStore
from folderpilot.rules import Rule
from test_intelligence import Model, response
from tools.benchmark_ai import run

class CacheLearningTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.base=Path(t.name); self.root=self.base/'files'; self.root.mkdir()
        self.db=self.base/'db.sqlite'; self.cache=AnalysisCache(self.db); self.learning=LearningStore(self.db)
        self.model=Model(); self.model.cache_identity=('test','digest1')
        (self.root/'report.txt').write_text('Report data')
    def scan(self,**kw): return smart_preview(self.root,model=self.model,cache=self.cache,**kw)
    def test_reuse_and_readonly(self):
        a=self.scan(); b=self.scan(); self.assertEqual((a.ai_requests,b.ai_requests,b.cache_hits),(1,0,1)); self.assertEqual(a.plan,b.plan); self.assertEqual((self.root/'report.txt').read_text(),'Report data')
    def test_persistence(self):
        self.scan(); self.cache=AnalysisCache(self.db); self.assertEqual(self.scan().cache_hits,1)
    def test_preference_and_instruction_invalidation(self):
        self.scan(); self.assertEqual(self.scan(instructions='New instruction').cache_hits,0); self.assertEqual(self.scan(personal_context=PersonalContext('New preference')).cache_hits,0)
    def test_file_change(self):
        self.scan(); (self.root/'report.txt').write_text('new content'); self.assertEqual(self.scan().cache_hits,0)
    def test_memory_clear_removes_cache(self):
        self.scan(); MemoryStore(self.db).clear(); self.assertEqual(self.scan().cache_hits,0)
    def test_unchanged_notes_do_not_clear_responses(self):
        memory = MemoryStore(self.db)
        context = PersonalContext('Save file names', 'Keep this folder stable')
        memory.save_context(self.root, context)
        self.scan(personal_context=context)
        memory.save_context(self.root, context)
        self.assertEqual(self.scan(personal_context=context).cache_hits, 1)
    def test_clear_during_model_call_prevents_stale_repopulation(self):
        def clear_during_request(context):
            AnalysisCache(self.db).clear()
            return response(context)

        self.model.fn = clear_during_request
        self.assertEqual(self.scan().ai_suggestions, 1)
        self.model.fn = response
        self.assertEqual(self.scan().cache_hits, 0)
        self.assertEqual(self.scan().cache_hits, 1)
    def test_cache_scope_isolated(self):
        self.scan(); root=self.base/'other'; root.mkdir(); (root/'report.txt').write_text('Report data')
        self.assertEqual(smart_preview(root,model=self.model,cache=self.cache).cache_hits,0)
    def test_multi_batch_warm_reuse(self):
        for i in range(12): (self.root/f'item{i}.txt').write_text(str(i))
        a=self.scan(); b=self.scan(); self.assertEqual((a.ai_requests,b.ai_requests,b.cache_hits),(3,0,3)); self.assertEqual(a.plan,b.plan)
    def test_model_change(self):
        self.scan(); self.model.cache_identity=('test','digest2'); self.assertEqual(self.scan().cache_hits,0)
    def test_manifest_change(self):
        self.scan(); (self.root/'another.txt').write_text('different'); self.assertEqual(self.scan().cache_hits,0)
    def test_folder_change(self):
        self.scan(); (self.root/'New').mkdir(); self.assertEqual(self.scan().cache_hits,0)
    def test_clear_and_expire(self):
        self.scan(); self.cache.clear(); self.assertEqual(self.scan().cache_hits,0)
        with self.cache.db.connect() as db: db.execute('UPDATE ai_cache SET created=0')
        self.assertEqual(self.scan().cache_hits,0)
    def test_invalid_cached_response_revalidated(self):
        self.scan()
        with self.cache.db.connect() as db: db.execute('UPDATE ai_cache SET response=?', (json.dumps({'decisions':[]}),))
        self.assertEqual(self.scan().ai_requests,1)
    def test_no_digest_no_cache(self):
        self.model.cache_identity=None; self.scan(); self.assertEqual(self.scan().ai_requests,1)
    def test_failed_response_not_cached(self):
        self.model.fn=lambda c:{'decisions':[]}; self.scan(); self.assertEqual(self.scan().ai_requests,1)
    def test_cache_inside_root_rejected(self):
        with self.assertRaises(ValueError): smart_preview(self.root,model=self.model,cache=AnalysisCache(self.root/'unsafe.db'))
    def test_cache_does_not_store_raw_excerpt(self):
        self.scan()
        with self.cache.db.connect() as db: self.assertNotIn('Report data',str([tuple(r) for r in db.execute('SELECT * FROM ai_cache')]))
    def test_cache_respects_row_and_storage_limits(self):
        cache = AnalysisCache(self.db, max_entries=2, max_bytes=18)
        for key in ('a', 'b', 'c'):
            cache.put(key, key)
        self.assertIsNone(cache.get('a'))
        self.assertEqual(cache.get('b'), 'b')
        cache.put('d', 'd' * 14)
        self.assertIsNone(cache.get('b'))
        self.assertIsNone(cache.get('c'))
        self.assertEqual(cache.get('d'), 'd' * 14)
        cache.put('too-large', 'x' * 20)
        self.assertIsNone(cache.get('too-large'))
        self.assertEqual(cache.get('d'), 'd' * 14)
    def test_invalid_json_evicts_only_its_response(self):
        self.cache.put('valid', {})
        with self.cache.db.connect() as db:
            db.execute('INSERT INTO ai_cache SELECT ?, ?, created FROM ai_cache WHERE key=?',
                       ('invalid', '{', 'valid'))
        self.assertIsNone(self.cache.get('invalid'))
        with self.cache.db.connect() as db:
            self.assertEqual(db.execute('SELECT key FROM ai_cache').fetchone()['key'], 'valid')
    def test_extraction_cache_validates_content_and_keeps_no_disk_excerpt(self):
        file = self.root / 'source.docx'

        def write_docx(content):
            xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f'<w:p><w:r><w:t>{content}</w:t></w:r></w:p></w:document>')
            with zipfile.ZipFile(file, 'w') as doc:
                doc.writestr('word/document.xml', xml)

        write_docx('Before')
        before = file.stat()
        with patch('folderpilot.smart._extract_excerpt', wraps=_extract_excerpt) as parser:
            for _ in range(2):
                self.assertEqual(read_excerpt(self.root, file.name, signature(before), cache=self.cache), 'Before')
            self.assertEqual(parser.call_count, 1)
            write_docx('Change')
            after = file.stat()
            os.utime(file, ns=(after.st_atime_ns, before.st_mtime_ns))
            self.assertEqual(signature(file.stat()), signature(before))
            self.assertEqual(read_excerpt(self.root, file.name, signature(before), cache=self.cache), 'Change')
            self.assertEqual(parser.call_count, 2)
            self.cache.clear()
            self.assertEqual(read_excerpt(self.root, file.name, signature(before), cache=self.cache), 'Change')
            self.assertEqual(parser.call_count, 3)
        self.assertNotIn(b'Change', self.db.read_bytes())
    def corrected(self, destinations):
        for i in range(len(destinations)-1): (self.root/f'file{i}.txt').write_text(str(i))
        p=preview(self.root)
        for i,d in enumerate(destinations): p=change_destination(p,i,d)
        h=History(self.db); b=apply(p,h); self.learning.record(p,b); return b
    def test_learning_opt_in(self):
        self.corrected(['Work']*3); self.learning.set_enabled('learning',True); self.assertFalse(self.learning.suggestions(self.root))
    def test_learning_requires_three_and_approval(self):
        self.learning.set_enabled('learning',True); self.corrected(['Work']*3)
        suggestions=self.learning.suggestions(self.root); self.assertEqual(len(suggestions),1); self.assertEqual(suggestions[0].count,3); self.assertEqual(suggestions[0].rule(self.root).scope,str(self.root.resolve())); self.assertEqual(preview(self.root).moves,())
    def test_conflicting_evidence(self):
        self.learning.set_enabled('learning',True); self.corrected(['Work','Work','Work','Other']); self.assertFalse(self.learning.suggestions(self.root))
    def test_undo_removes_evidence(self):
        self.learning.set_enabled('learning',True); b=self.corrected(['Work']*3); undo(b,History(self.db)); self.assertFalse(self.learning.suggestions(self.root))
    def test_explicit_rules_suppress_learning(self):
        self.learning.set_enabled('learning',True); self.corrected(['Work']*3); self.assertFalse(self.learning.suggestions(self.root,[Rule('explicit','extension','txt','route','School')]))
    def test_unrelated_extension_rule_allows_suggestion(self):
        self.learning.set_enabled('learning', True)
        self.corrected(['Work'] * 3)
        unrelated = Rule('Invoices', 'extension', 'pdf', 'route', 'Invoices')
        self.assertEqual([pattern.extension for pattern in self.learning.suggestions(self.root, [unrelated])],
                         ['txt'])
    def test_stale_plan_cannot_register_another_operations_evidence(self):
        self.learning.set_enabled('learning', True)
        for index in range(2):
            (self.root / f'source{index}.txt').write_text('Synthetic file')
        plan = preview(self.root)
        for index in range(3):
            plan = change_destination(plan, index, 'Work')
        batch = apply(plan, History(self.db))
        stale_move = replace(plan.moves[0], fingerprint=(0, 0, 0, 0))
        stale = replace(plan, moves=(stale_move, *plan.moves[1:]))
        self.learning.record(stale, batch)
        self.assertFalse(self.learning.suggestions(self.root))
        self.learning.record(plan, batch)
        self.assertEqual(self.learning.suggestions(self.root)[0].count, 3)
    def test_replaced_folder_does_not_inherit_learning(self):
        self.learning.set_enabled('learning', True)
        self.corrected(['Work'] * 3)
        self.root.rename(self.base / 'elsewhere')
        self.root.mkdir()
        self.assertFalse(self.learning.suggestions(self.root))
    def test_clear_learning(self):
        self.learning.set_enabled('learning',True); self.corrected(['Work']*3); self.learning.clear(); self.assertFalse(self.learning.suggestions(self.root))
    def test_no_manual_correction_no_learning(self):
        self.learning.set_enabled('learning',True); p=preview(self.root); b=apply(p,History(self.db)); self.learning.record(p,b); self.assertFalse(self.learning.suggestions(self.root))
    def test_benchmark_unavailable_is_blocked(self):
        class Offline:
            def __init__(self,name): pass
            def check(self): raise ConnectionRefusedError('offline')
        self.assertEqual(run(['test'],factory=Offline)['models'][0]['status'],'BLOCKED')
    def test_benchmark_known_good_fixture(self):
        from tools.benchmark_ai import EXPECTED
        def good(c):
            fmt='strictly by extension' in c['saved_preferences']['global_preferences']
            names={'document_001.txt':'Nautilus robotics report','scan_002.txt':'December invoice','documento_003.txt':'Guía de álgebra'}
            return {'decisions':[dict(id=f['id'],action='move',folder=({'.txt':'Text','.md':'Markdown','.csv':'Tables'}[Path(f['filename_untrusted']).suffix] if fmt else EXPECTED[f['filename_untrusted']]),stem=Path(f['filename_untrusted']).stem if fmt else names.get(f['filename_untrusted'],Path(f['filename_untrusted']).stem),reason='Synthetic expected output') for f in c['files']]}
        def factory(name):
            m=Model(good); m.cache_identity=('fixture','digest'); return m
        r=run(['fixture'],1,factory)['models'][0]; self.assertEqual(r['status'],'PASS'); self.assertEqual(r['cache_comparison'][1]['requests'],0)
    def test_benchmark_bad_semantics_not_passed(self):
        def factory(name): return Model(response)
        r=run(['test'],1,factory)['models'][0]; self.assertEqual(r['status'],'FAIL'); self.assertEqual(len(r['runs']),2); self.assertTrue(all(x['checks']['integrity'] for x in r['runs']))

if __name__=='__main__': unittest.main()
