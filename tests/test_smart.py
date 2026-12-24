import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from folderpilot.smart import smart_preview, Ollama, safe_name
from folderpilot.execution import apply, undo
from folderpilot.history import History
from folderpilot.rules import Rule
from folderpilot.duplicates import ScanCancelled

class SmartTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)/'files'; self.root.mkdir()
    def write(self, name, text):
        p=self.root/name; p.write_text(text); return p
    def test_content_route_and_rename_without_writes(self):
        p=self.write('document_123.txt','Mathematics study guide\nAlgebra and logarithm exercises.')
        report=smart_preview(self.root); m=report.plan.moves[0]
        self.assertEqual(m.category,'School/Mathematics'); self.assertEqual(m.name,'Mathematics study guide.txt')
        self.assertEqual(list(self.root.iterdir()),[p])
    def test_rename_apply_undo(self):
        p=self.write('document_123.txt','Chemistry revision guide\nCovalent molecule exercises.')
        h=History(self.root.parent/'history.db'); batch=apply(smart_preview(self.root).plan,h)
        self.assertTrue((self.root/'School/Chemistry/Chemistry revision guide.txt').exists())
        undo(batch,h); self.assertTrue(p.exists())
    def test_personal_rule_precedence(self):
        self.write('document.txt','Mathematics notes\nAlgebra and logarithm exercises.')
        r=Rule('My notes','extension','txt','route','Personal/Notes')
        m=smart_preview(self.root,rules=[r]).plan.moves[0]; self.assertEqual(m.category,'Personal/Notes'); self.assertEqual(m.name,'document.txt')
    def test_skip_precedence(self):
        self.write('document.txt','Mathematics notes\nAlgebra and logarithm exercises.')
        r=Rule('My notes','extension','txt','skip')
        self.assertEqual(smart_preview(self.root,rules=[r]).plan.moves[0].status,'skipped')
    def test_duplicate_report_and_collision(self):
        for n in ['document1.txt','document2.txt']: self.write(n,'Mathematics notes\nAlgebra and logarithm exercises.')
        report=smart_preview(self.root)
        self.assertEqual(len(report.duplicates.groups),1)
        self.assertEqual([m.status for m in report.plan.moves],['ready','conflict'])
    def test_bad_model_output_falls_back(self):
        self.write('document.txt','Mathematics notes\nAlgebra and logarithm exercises.')
        model=Mock(); model.suggest.return_value={'folder':'../../outside','stem':'evil'}
        report=smart_preview(self.root,model=model)
        self.assertEqual(report.plan.moves[0].category,'School/Mathematics'); self.assertEqual(report.ai_suggestions,0); self.assertTrue(report.warnings)
    def test_model_validated_suggestion(self):
        self.write('document.txt','Example title\nSome text.')
        model=Mock(); model.suggest.return_value={'folder':'Projects/School','stem':'Study notes'}
        report=smart_preview(self.root,model=model,instructions='Keep school together')
        self.assertEqual(report.ai_suggestions,1); self.assertEqual(report.plan.moves[0].name,'Study notes.txt'); self.assertEqual(report.plan.moves[0].category,'Projects/School')
        self.assertEqual(model.suggest.call_args.args[-1],'Keep school together')
    def test_model_failure_visible(self):
        self.write('document.txt','Example title\nSome text.')
        model=Mock(); model.check.side_effect=ValueError('offline')
        with self.assertRaisesRegex(ValueError,'offline'): smart_preview(self.root,model=model)
    def test_instructions_not_ignored(self):
        with self.assertRaises(ValueError): smart_preview(self.root,instructions='keep school together')
    def test_cancellation(self):
        self.write('document.txt','Example title\nSome text.')
        with self.assertRaises(ScanCancelled): smart_preview(self.root,cancelled=lambda:True)
    def test_unsafe_names(self):
        for stem in ['../bad','a/b','a\\b','.hidden','bad.txt','a\x00b']:
            self.assertEqual(safe_name('document.txt',stem),'document.txt')
        with self.assertRaises(ValueError): Ollama('model-cloud')
    def test_meaningful_name_preserved(self):
        self.write('My chemistry coursework.txt','Chemistry revision guide\nCovalent molecule exercises.')
        self.assertEqual(smart_preview(self.root).plan.moves[0].name,'My chemistry coursework.txt')
    def test_docx(self):
        import zipfile
        p=self.root/'document.docx'
        with zipfile.ZipFile(p,'w') as z:
            z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>Mathematics study guide</w:t></w:r></w:p><w:p><w:r><w:t>Algebra and logarithm</w:t></w:r></w:p></w:document>')
        m=smart_preview(self.root).plan.moves[0]
        self.assertEqual(m.category,'School/Mathematics'); self.assertEqual(m.name,'Mathematics study guide.docx')
    def test_manual_name_and_conflict(self):
        from folderpilot.core import change_filename
        self.write('document.txt','Example title\nSome text.')
        self.write('other.txt','Different data')
        plan=smart_preview(self.root).plan
        self.assertEqual(change_filename(plan,0,'other.txt').moves[0].status,'conflict')
        self.assertEqual(change_filename(plan,0,'My notes.txt').moves[0].name,'My notes.txt')
        with self.assertRaises(ValueError): change_filename(plan,0,'../bad.txt')
    def test_pdf_reader(self):
        from pypdf import PdfWriter
        writer=PdfWriter(); writer.add_blank_page(width=200,height=200)
        with (self.root/'document.pdf').open('wb') as stream: writer.write(stream)
        report=smart_preview(self.root)
        self.assertEqual(report.plan.moves[0].name,'document.pdf')
        self.assertFalse(report.warnings)

    def test_demo_documents_are_readable(self):
        from folderpilot.cli import make_demo
        from pypdf import PdfReader
        import zipfile
        make_demo(self.root, hybrid=True, duplicates=True)
        self.assertIn('Mathematics study guide', PdfReader(self.root/'report.pdf').pages[0].extract_text())
        with zipfile.ZipFile(self.root/'Universidad/essay.docx') as archive:
            self.assertIn(b'Sample class essay', archive.read('word/document.xml'))
        report=smart_preview(self.root)
        self.assertFalse(report.warnings)
        self.assertEqual(len(report.duplicates.groups), 1)
        move=next(m for m in report.plan.moves if m.source=='report.pdf')
        self.assertEqual(move.name,'Mathematics study guide.pdf')
        self.assertEqual(move.category,'School/Mathematics')

    def test_invalid_pdf_fallback_does_not_modify_file(self):
        from folderpilot.cli import make_demo
        p=self.write('report.pdf','not a valid PDF')
        before=p.read_bytes()
        make_demo(self.root)
        report=smart_preview(self.root)
        move=next(m for m in report.plan.moves if m.source=='report.pdf')
        self.assertEqual(move.name,'report.pdf')
        self.assertEqual(move.category,'Documents')
        self.assertTrue(any('report.pdf: content unavailable' in w for w in report.warnings))
        self.assertEqual(p.read_bytes(),before)
