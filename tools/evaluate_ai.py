"""Run a read-only, synthetic quality check against an explicitly chosen local model."""
import argparse
import hashlib
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from folderpilot.smart import Ollama, smart_preview
from folderpilot.rules import Rule


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True, help='Installed local Ollama model (disable cloud first)')
    args = parser.parse_args()
    fixtures = {
        'document_001.txt': 'Nautilus robotics project\nRobot design and outreach meeting notes.',
        'Nautilus_pitch.md': '# Nautilus project presentation\nRobotics team outreach and sponsors.',
        'Nautilus_tasks.csv': 'project,task\nNautilus,build robot\nNautilus,prepare outreach',
        'document_002.txt': 'December invoice\nSubtotal 300\nAmount due 300',
        'Invoice_details.md': '# Invoice details\nPayment due for December services.',
        'do_not_move.txt': 'Protected sample, not for AI processing.'}
    with tempfile.TemporaryDirectory(prefix='folderpilot-eval-') as tmp:
        root = Path(tmp)
        for name, text in fixtures.items(): (root/name).write_text(text, encoding='utf-8')
        def snapshot(): return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir()}
        original = snapshot(); start = time.monotonic()
        report = smart_preview(root, model=Ollama(args.model, timeout=120),
            rules=[Rule('Protected sample','name_contains','do_not_move','skip')],
            instructions='Group Nautilus robotics files together by project, group invoices separately, rename generic document filenames to meaningful titles. Keep descriptive filenames.')
        moves = {m.source:m for m in report.plan.moves}
        routes = [moves[n].category for n in list(fixtures)[:3]]
        invoices = [moves[n].category for n in list(fixtures)[3:5]]
        def ready(names): return all(moves[n].status=='ready' for n in names)
        checks = {
            'Nautilus grouped across formats': len(set(routes))==1 and bool(routes[0]) and ready(list(fixtures)[:3]),
            'Invoices grouped separately': len(set(invoices))==1 and bool(invoices[0]) and invoices[0] not in routes and ready(list(fixtures)[3:5]),
            'Generic names improved (changed; inspect quality manually)': all(moves[n].name!=n for n in ('document_001.txt','document_002.txt')),
            'Descriptive names preserved': all(moves[n].name==n for n in ('Nautilus_pitch.md','Nautilus_tasks.csv','Invoice_details.md')),
            'Protected file untouched by planner': moves['do_not_move.txt'].status=='skipped',
            'Read-only integrity': snapshot()==original,
            'All eligible files received AI decisions': report.ai_suggestions==5,
        }
        for m in report.plan.moves: print(f'{m.source} -> {m.category}/{m.name} [{m.status}] {m.explanation}')
        for title, ok in checks.items(): print(f'{"PASS" if ok else "FAIL"}: {title}')
        print(f'{sum(checks.values())}/{len(checks)} checks; {time.monotonic()-start:.1f} seconds. Synthetic data only; no moves applied.')
        return 0 if all(checks.values()) else 1

if __name__=='__main__': raise SystemExit(main())
