"""Terminal interface, usable without Qt."""
import argparse
import io
import zipfile
import sqlite3
from dataclasses import replace
from pathlib import Path
from .core import allow_risk, preview, resolve_conflict, send_all
from .execution import apply, recover, undo
from .labels import folder_summary
from .history import History, DEFAULT_DB, check_database_location
from .duplicates import scan_duplicates, ScanCancelled
from .resolution import Decision, recommend, resolve
from .rules import Rule, RuleStore, load_rules, KINDS, ACTIONS
from .memory import MemoryStore

HYBRID_EXAMPLES = {
    'Fotografía/existing.jpg', 'Diseño/existing.psd',
    'Universidad/lecture.pdf', 'Universidad/class_notes.txt', 'Universidad/essay.docx',
}

DEMO = ('notes.txt', 'report.pdf', 'budget.csv', 'slides.pptx', 'photo.jpg', 'edit.psd', 'song.mp3', 'archive.zip')

def demo_content(name):
    """Valid readable document fixtures; other formats are extension-only samples."""
    if name.endswith('.pdf'):
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                 NameObject('/Subtype'): NameObject('/Type1'),
                                 NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})})
        title = 'Mathematics study guide' if name == 'report.pdf' else 'Class lecture notes'
        body = 'Algebra and logarithm exercises.' if name == 'report.pdf' else 'Sample class notes.'
        content = DecodedStreamObject()
        content.set_data(f'BT /F1 16 Tf 50 740 Td ({title}) Tj 0 -24 Td /F1 12 Tf ({body}) Tj ET'.encode('ascii'))
        page[NameObject('/Contents')] = writer._add_object(content)
        with io.BytesIO() as buffer:
            writer.write(buffer)
            return buffer.getvalue()
    if name.endswith('.docx'):
        with io.BytesIO() as buffer:
            with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
                archive.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
                archive.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Sample class essay</w:t></w:r></w:p></w:body></w:document>')
            return buffer.getvalue()
    return f'FolderPilot test placeholder: {name}\n'.encode()

def make_demo(folder, hybrid=False, duplicates=False):
    path = Path(folder).expanduser()
    if path.is_symlink():
        raise ValueError('Choose a real demo folder, not a symbolic link.')
    path.mkdir(parents=True, exist_ok=True)
    if hybrid:
        for parent in {Path(name).parent for name in HYBRID_EXAMPLES}:
            if (path / parent).is_symlink():
                raise ValueError('Demo subfolder is a symbolic link; choose a fresh demo folder.')
    for name in (*DEMO, *sorted(HYBRID_EXAMPLES)) if hybrid else DEMO:
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        try:
            with (path / name).open('xb') as f:
                f.write(demo_content(name))
        except FileExistsError:
            pass
    if duplicates:
        fixtures = {'duplicate_a.txt': b'FolderPilot duplicate example\n',
                    'duplicate_b.txt': b'FolderPilot duplicate example\n',
                    'same_size_different.txt': b'X' * len(b'FolderPilot duplicate example\n')}
        for name, content in fixtures.items():
            try:
                with (path / name).open('xb') as f:
                    f.write(content)
            except FileExistsError:
                pass
    return path

def planned(args, routes):
    plan = preview(args.folder, args.mode, routes, rules=() if args.no_rules else load_rules(args.db), types=args.type)
    if args.to:
        plan = send_all(plan, args.to)
    return allow_risk(plan, [m.source for m in plan.moves] if args.allow_risky else [])

def print_plan(plan):
    for m in plan.moves:
        target = f'{m.category}/{m.name}' if m.category else 'Keep in place'
        print(f'{"risky" if m.held else m.status:9} {m.source} -> {target}  {m.explanation} {m.reason}')
        if m.risk and m.status in ('ready', 'conflict'):
            print(f'          Risk: {m.risk}' + (' It stays in place unless you allow it.' if m.held else ''))
    print(f'{len(plan.moves)} proposals; {len(plan.skipped)} hidden or non-regular entries ignored.'
          + (f' {plan.filtered} of other types left out.' if plan.filtered else ''))

def print_history(rows):
    for r in rows:
        print(f'{r["batch"]}  {r["state"]:12} {r["source"]} -> {r["category"]}/{r["name"]}  {r["detail"]}')
        if r['state'] in ('pending', 'undo_pending', 'trash_pending', 'trash_uncertain'):
            print('  Interrupted operation: inspect both paths manually before further changes.')

def main():
    parser = argparse.ArgumentParser(prog='FolderPilot')
    parser.add_argument('--db', default=DEFAULT_DB, type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    for cmd in ('preview', 'apply'):
        sub = commands.add_parser(cmd)
        sub.add_argument('folder')
        sub.add_argument('--mode', choices=('hybrid', 'standard'), default='hybrid')
        sub.add_argument('--route', action='append', default=[], metavar='CATEGORY=FOLDER')
        sub.add_argument('--no-rules', action='store_true', help='Ignore saved rules for this preview only')
        sub.add_argument('--type', action='append', default=[], metavar='TYPE',
                         help='Only this category or extension, e.g. Images or .pdf; repeatable')
        sub.add_argument('--to', metavar='FOLDER', help='Send the listed files to this folder or subfolder')
        sub.add_argument('--allow-risky', action='store_true', help='Also move files marked as risky')
    smart = commands.add_parser('smart', help='Smart read-only organization preview')
    smart.add_argument('folder')
    smart.add_argument('--model', help='Opt in to an installed local Ollama model; disable cloud in Ollama first')
    smart.add_argument('--instructions', default='')
    smart.add_argument('--type', action='append', default=[], metavar='TYPE',
                       help='Only this category or extension, e.g. Images or .pdf; repeatable')
    smart.add_argument('--cache', action='store_true', help='Opt in to persistent local validated AI batch cache')
    setup = commands.add_parser('ai-setup', help='Inspect hardware or test a local model without personal files')
    setup.add_argument('--model', choices=('qwen3.5:0.8b','qwen3.5:4b','qwen3.5:9b'))
    setup.add_argument('--test', action='store_true')
    setup.add_argument('--download', action='store_true', help='Explicitly authorize a model download if missing')
    mem = commands.add_parser('memory', help='Manage explicit local AI preferences')
    mem_sub = mem.add_subparsers(dest='memory_command', required=True)
    mem_sub.add_parser('list')
    save = mem_sub.add_parser('set'); save.add_argument('note'); save.add_argument('--folder')
    delete = mem_sub.add_parser('delete'); delete.add_argument('--folder')
    mem_sub.add_parser('clear')
    demo = commands.add_parser('demo')
    demo.add_argument('folder')
    demo.add_argument('--hybrid', action='store_true', help='Include existing example folders')
    demo.add_argument('--duplicates', action='store_true', help='Include an exact pair and a same-size nonmatch')
    demo.add_argument('--smart', action='store_true', help='Include meaningful text content for smart analysis')
    dup = commands.add_parser('duplicates', help='Read-only exact-content duplicate report')
    dup.add_argument('folder')
    dup.add_argument('--recursive', action='store_true', help='Include visible subfolders (excluding dotted directories)')
    res = commands.add_parser('resolve-duplicates', help='Review and resolve exact duplicates interactively')
    res.add_argument('folder')
    res.add_argument('--recursive', action='store_true')
    commands.add_parser('undo').add_argument('batch')
    commands.add_parser('history', help='Check interrupted moves and show operation history')
    gui = commands.add_parser('gui')
    gui.add_argument('--folder', help='Open with a smart preview of this folder')
    rules = commands.add_parser('rules', help='Manage local personal rules')
    rule_commands = rules.add_subparsers(dest='rule_command', required=True)
    rule_commands.add_parser('list')
    for name in ('add', 'edit'):
        sub = rule_commands.add_parser(name)
        if name == 'edit': sub.add_argument('id', type=int)
        sub.add_argument('--label', required=True)
        sub.add_argument('--kind', choices=KINDS, required=True)
        sub.add_argument('--pattern', required=True)
        sub.add_argument('--action', choices=ACTIONS, default='route')
        sub.add_argument('--destination', default='')
        sub.add_argument('--scope', default='', help='Absolute folder path; omit for global')
        sub.add_argument('--priority', type=int, default=100)
        sub.add_argument('--disabled', action='store_true')
    for name in ('delete', 'enable', 'disable'):
        rule_commands.add_parser(name).add_argument('id', type=int)
    args = parser.parse_args()
    try:
        if args.command in ('preview', 'apply', 'smart', 'duplicates', 'resolve-duplicates'):
            check_database_location(args.folder, args.db)
        routes = dict(item.split('=', 1) for item in args.route) if args.command in ('preview', 'apply') else {}
        if args.command == 'ai-setup':
            from .ai_setup import hardware, recommend as recommend_model, local_models, pull_model, test_model
            info = hardware(); name = args.model or recommend_model(info).model
            print(f'{info.architecture} | RAM: {info.ram_gib} GiB | Free disk: {info.free_gb} GB (estimate)')
            print(f'Model: {name}; hardware recommendation is provisional.')
            if args.test or args.download:
                print('Use local Ollama with cloud features disabled before analyzing real files.')
                if name not in local_models():
                    if not args.download:
                        raise ValueError('Model missing; use --download to authorize installation.')
                    pull_model(name, confirmed=True, progress=lambda s,p: print(f'{s}: {p}% (layer)' if p>=0 else s))
                test_model(name)
                print('Synthetic instruction passed. No personal files sent; enable the model explicitly in GUI or smart --model.')
        elif args.command == 'memory':
            memory = MemoryStore(args.db)
            if args.memory_command == 'list':
                for scope, note in memory.list(): print(f'{scope or "All folders"}: {note}')
            elif args.memory_command == 'clear':
                if input('Clear all saved AI preferences? [y/N] ').strip().lower() == 'y': memory.clear()
            else:
                memory.save(args.folder, args.note if args.memory_command == 'set' else '')
                print('Preferences updated. No files moved.')
        elif args.command == 'rules':
            store = RuleStore(args.db)
            cmd = args.rule_command
            if cmd == 'list':
                for rule in store.list():
                    print(f'{rule.id} | {"enabled" if rule.enabled else "disabled"} | {rule.priority} | {rule.label} | {rule.kind}:{rule.pattern} -> {rule.destination or "Skip"} | {rule.scope or "All folders"}')
            elif cmd in ('add', 'edit'):
                rule = store.save(Rule(args.label, args.kind, args.pattern, args.action, args.destination,
                                       args.scope, args.priority, not args.disabled, getattr(args, 'id', 0)))
                print(f'Saved rule {rule.id}. No files moved.')
            elif cmd == 'delete':
                store.delete(args.id); print('Rule deleted. No files moved.')
            else:
                rule = next((r for r in store.list() if r.id == args.id), None)
                if rule is None: raise ValueError('Rule not found.')
                store.save(replace(rule, enabled=cmd == 'enable')); print('Rule updated. No files moved.')
        elif args.command == 'demo':
            path = make_demo(args.folder, args.hybrid, args.duplicates)
            if args.smart:
                fixtures = {'document_123.txt':'Mathematics study guide\nAlgebra, equations and logarithms.',
                            'scan_001.txt':'December invoice\nInvoice subtotal and amount due.',
                            'notes_002.txt':'Chemistry revision guide\nCovalent molecule and chemical reaction.'}
                for name, content in fixtures.items():
                    try:
                        with (path/name).open('x', encoding='utf-8') as f: f.write(content)
                    except FileExistsError: pass
            print(f'Demo created: {path}')
        elif args.command == 'duplicates':
            report = scan_duplicates(args.folder, recursive=args.recursive)
            for i, group in enumerate(report.groups, 1):
                print(f'Group {i}: {len(group.files)} files, {group.size} bytes each, SHA-256 {group.sha256}')
                for path in group.files:
                    print(f'  {path}')
            print(f'{len(report.groups)} duplicate groups; {report.redundant_bytes} potential redundant logical bytes.')
            print(f'{report.files_scanned} unique file entries; {report.files_hashed} hashed; '
                  f'{report.hardlinks_skipped} hardlink aliases; {report.excluded_entries} excluded.')
            for issue in report.issues:
                print(f'Warning: {issue}')
            print('Read-only snapshot; no files moved or deleted. Physical space savings may differ.')
            return 2 if report.issues else 0
        elif args.command == 'resolve-duplicates':
            report = scan_duplicates(args.folder, recursive=args.recursive)
            decisions = []
            for issue in report.issues:
                print(f'Warning: {issue}')
            for i, group in enumerate(report.groups, 1):
                print(f'Group {i}: {group.size} bytes each; SHA-256 {group.sha256}')
                default = group.files.index(recommend(group)) + 1
                for n, path in enumerate(group.files, 1):
                    print(f'  {n}. {path}' + (' (recommended)' if n == default else ''))
                action = input('[r] Review Folder, [t] Trash, [k] Keep All (default): ').strip().lower()
                if action not in ('r', 't', 'k', ''):
                    raise ValueError('Unknown action; no changes applied.')
                if action in ('k', ''):
                    decisions.append(Decision())
                    continue
                value = input(f'Copy to retain [{default}]: ').strip()
                index = int(value) if value else default
                if not 1 <= index <= len(group.files):
                    raise ValueError('Invalid copy selection; no changes applied.')
                decisions.append(Decision('review' if action == 'r' else 'trash', group.files[index-1]))
            for group, decision in zip(report.groups, decisions):
                if decision.action != 'keep_all':
                    print(f'{decision.action}: retain {decision.keeper}; move ' + ', '.join(str(p) for p in group.files if p != decision.keeper))
            if not any(d.action != 'keep_all' for d in decisions):
                print('No moves selected.')
                return 0
            if input('Apply listed changes? Trash requires manual recovery [y/N] ').strip().lower() != 'y':
                print('Cancelled; no changes applied.')
                return 0
            history = History(args.db)
            result = resolve(report, decisions, history, confirmed=True)
            if result.batch:
                print(f'Batch: {result.batch}')
                print_history(history.rows(result.batch))
            for issue in result.issues:
                print(f'Warning: {issue}')
            return 2 if result.issues else 0
        elif args.command == 'smart':
            from .smart import smart_preview, Ollama
            from .analysis_cache import AnalysisCache
            report = smart_preview(args.folder, rules=load_rules(args.db), model=Ollama(args.model) if args.model else None, instructions=args.instructions, personal_context=MemoryStore(args.db).context(str(Path(args.folder).expanduser().resolve())) if Path(args.db).expanduser().exists() else None, cache=AnalysisCache(args.db) if args.cache and args.model else None, types=args.type)
            print_plan(report.plan)
            print(f'{len(report.duplicates.groups)} exact duplicate groups; {report.ai_suggestions} AI suggestions; {report.cache_hits} reused batches; {report.ai_requests} generation requests.')
            for warning in report.warnings: print(f'Warning: {warning}')
            print('Read-only preview. Use GUI to approve moves and resolve duplicates.')
        elif args.command == 'preview':
            print_plan(planned(args, routes))
        elif args.command == 'gui':
            from .gui import run
            return run(args.db, folder=args.folder)
        elif args.command == 'history':
            history = History(args.db)
            recover(history)
            print_history(history.rows())
        elif args.command == 'undo':
            history = History(args.db)
            recover(history, args.batch)
            print_history(history.rows(args.batch))
            if input('Undo eligible moves? [y/N] ').strip().lower() == 'y':
                print_history(undo(args.batch, history))
                folders = folder_summary(history.directories(args.batch))
                if folders:
                    print(folders)
        elif args.command == 'apply':
            plan = planned(args, routes)
            print_plan(plan)
            for i, move in enumerate(plan.moves):
                if move.status == 'conflict':
                    choice = input(f'{move.source}: [r]ename, [s]kip, anything else cancels: ').strip().lower()
                    if choice not in ('r', 's'):
                        print('Cancelled; no files moved.')
                        return 0
                    plan = resolve_conflict(plan, i, 'rename' if choice == 'r' else 'skip')
            print_plan(plan)
            if input('Apply the displayed ready moves? [y/N] ').strip().lower() == 'y':
                history = History(args.db)
                batch = apply(plan, history)
                print(f'Batch: {batch}')
                rows = history.rows(batch)
                print_history(rows)
                return int(any(r['state'] != 'moved' for r in rows))
        return 0
    except (KeyboardInterrupt, ScanCancelled):
        print('Cancelled.')
        return 130
    except (OSError, ValueError, RuntimeError, EOFError, ImportError, sqlite3.Error) as exc:
        print(f'FolderPilot: {exc}')
        return 1
