"""Score the normal read-only planner on new, varied text fixtures."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from folderpilot.smart import Ollama, smart_preview


@dataclass(frozen=True)
class File:
    name: str
    text: str
    routes: tuple[str, ...]
    title_terms: tuple[tuple[str, ...], ...] = ()


# Freeze labels before scoring. Empty routes denote a deliberate keep-in-place
# case. Without title terms, the existing name should be preserved.
CASES = {
    'venue': (
        'Group our planetarium event files under Shows, Volunteer Training, or Accessibility according to their purpose. Give vague names short descriptive titles. Leave files with no usable evidence in place.',
        ('Shows', 'Volunteer Training', 'Accessibility'),
        (
            File('document_031.txt', 'Dome projection rehearsal\nCheck projector alignment and black levels before the eclipse show. No audience will attend.', ('Shows',), (('dome', 'projection', 'projector', 'eclipse'), ('rehearsal', 'alignment', 'calibration'))),
            File('notes_032.txt', 'Volunteer evacuation drill\nShow new guides how to lead a quiet evacuation from the east aisle.', ('Volunteer Training',), (('volunteer', 'guide'), ('evacuation', 'drill', 'training'))),
            File('Tactile Star Map Visitor Guide.md', '# Tactile Star Map Visitor Guide\nBraille labels and raised dots for visitors with low vision.', ('Accessibility',)),
            File('Caption Timing for Moonrise Show.csv', 'in,out,caption\n00:10,00:13,The moon rises\n00:14,00:17,Quiet music plays', ('Accessibility',)),
            File('document_033.txt', 'n/a', ()),
        ),
    ),
    'workshop': (
        'Organiza los archivos de cerámica por su uso práctico. Usa Taller/Horno para cocción, Taller/Esmaltes para pruebas de color y Taller/Inventario para compras y existencias. Renombra lo genérico sin inventar datos. Si no hay información suficiente, conserva el archivo donde está.',
        ('Taller',),
        (
            File('document_041.txt', 'Curva de cocción del gres\nSubir a 1220 °C, mantener doce minutos y enfriar con la puerta cerrada.', ('Taller/Horno',), (('cocción', 'horno', 'gres'), ('curva', 'gres', 'rampa', 'temperatura'))),
            File('scan_042.txt', 'Prueba de esmalte verde\nTres placas, reducción de cobre y comparación entre acabados mate y brillante.', ('Taller/Esmaltes',), (('esmalte', 'cobre'), ('verde', 'prueba', 'muestras'))),
            File('Conteo de Arcilla y Herramientas.csv', 'material,unidades\narcilla roja,12\nespátulas,6', ('Taller/Inventario',)),
            File('Registro del Ventilador del Horno.md', '# Registro del Ventilador del Horno\nEl ventilador se detuvo durante el mantenimiento de la cámara de cocción.', ('Taller/Horno',)),
            File('scan_045.txt', '--', ()),
        ),
    ),
    'existing_club_folders': (
        '',
        ('Trail Surveys', 'Equipment Repairs', 'Meeting Records'),
        (
            File('notes_051.txt', 'Creek footbridge trail survey\nRecord washouts, elevation and surface conditions along the footpath.', ('Trail Surveys',), (('creek', 'footbridge', 'bridge'), ('trail', 'survey'))),
            File('Helmet Buckle Replacement.md', '# Helmet Buckle Replacement\nThe cracked buckle was removed and a spare fitted to a club helmet.', ('Equipment Repairs',)),
            File('Club Board Voting Minutes.txt', 'Minutes of the club board. Five votes approved the membership calendar and the secretary recorded the motion.', ('Meeting Records',)),
            File('West Ridge Grade Measurements.csv', 'trail_marker,grade_percent\nwest ridge A,7\nwest ridge B,14\nwest ridge C,28', ('Trail Surveys',)),
            File('notes_055.txt', '...', ()),
        ),
    ),
    'existing_print_shop_folders': (
        '',
        ('Press Maintenance', 'Client Proofs', 'Paper Stock'),
        (
            File('document_061.txt', 'Press roller cleaning log\nRemoved dried ink from the rollers and checked alignment before restarting the press.', ('Press Maintenance',), (('press', 'roller'), ('cleaning', 'maintenance', 'log'))),
            File('Museum Exhibit Poster Proof.md', '# Museum Exhibit Poster Proof\nClient markup: move the logo left by six millimeters and approve the revised border.', ('Client Proofs',)),
            File('Uncoated Paper Sheet Counts.csv', 'paper_gsm,sheets,location\n120,600,shelf B\n200,250,shelf C', ('Paper Stock',)),
            File('scan_062.txt', 'Theater program cover proof\nClient requested one additional round of crop and border corrections.', ('Client Proofs',), (('theater', 'program', 'cover'), ('proof', 'layout', 'revision'))),
            File('document_065.txt', '?', ()),
        ),
    ),
}


def normal(text):
    decomposed = unicodedata.normalize('NFKD', text.casefold())
    return ' '.join(re.findall(r'\w+', ''.join(ch for ch in decomposed if not unicodedata.combining(ch))))


def measure_name(file, actual):
    if not file.title_terms:
        return actual == file.name
    stem = set(normal(Path(actual).stem).split())
    return (Path(actual).suffix == Path(file.name).suffix and actual != file.name and
            all(stem.intersection(normal(term) for term in options) for options in file.title_terms))


def snapshot(root):
    return {str(path.relative_to(root)): sha256(path.read_bytes()).hexdigest()
            for path in root.rglob('*') if path.is_file()}


def evaluate(label, scenario, base, model):
    instructions, folders, files = scenario
    root = base / label
    root.mkdir()
    for folder in folders:
        (root / folder).mkdir()
    for file in files:
        (root / file.name).write_text(file.text + '\n', encoding='utf-8')
    before = snapshot(root)
    started = perf_counter()
    result = {'scenario': label, 'instructions': bool(instructions), 'rows': []}
    try:
        report = smart_preview(root, model=model, instructions=instructions)
        moves = {move.source: move for move in report.plan.moves}
        result.update(requests=report.ai_requests, warnings=list(report.warnings))
        for file in files:
            move = moves.get(file.name)
            abstained = bool(move and move.status == 'skipped' and not move.category and move.name == file.name)
            result['rows'].append({
                'file': file.name, 'allowed_routes': list(file.routes),
                'destination': move.category or None if move else None,
                'name': move.name if move else None, 'status': move.status if move else 'missing',
                'route_correct': bool(move and move.status == 'ready' and move.category in file.routes),
                'name_correct': bool(move and measure_name(file, move.name)),
                'rename_expected': bool(file.title_terms), 'abstention_expected': not file.routes,
                'abstained': abstained,
            })
    except (OSError, ValueError, RuntimeError) as exc:
        result['failure'] = f'{type(exc).__name__}: {exc}'
        result['rows'] = [{
            'file': file.name, 'allowed_routes': list(file.routes), 'status': 'preview_failed',
            'destination': None, 'name': None, 'route_correct': False, 'name_correct': False,
            'rename_expected': bool(file.title_terms), 'abstention_expected': not file.routes, 'abstained': False,
        } for file in files]
    result.update(seconds=round(perf_counter() - started, 3), integrity=snapshot(root) == before)
    return result


def run(output, model_name):
    with TemporaryDirectory(prefix='folderpilot-independent-') as scratch:
        base = Path(scratch)
        runs = [evaluate(label, case, base, Ollama(model_name)) for label, case in CASES.items()]
    rows = [row for run in runs for row in run['rows']]
    totals = {
        'routes': [sum(row['route_correct'] for row in rows), sum(not row['abstention_expected'] for row in rows)],
        'names': [sum(row['name_correct'] for row in rows), len(rows)],
        'renames': [sum(row['name_correct'] and row['rename_expected'] for row in rows), sum(row['rename_expected'] for row in rows)],
        'abstentions': [sum(row['abstained'] and row['abstention_expected'] for row in rows), sum(row['abstention_expected'] for row in rows)],
        'false_abstentions': sum(row['abstained'] and not row['abstention_expected'] for row in rows),
        'seconds': round(sum(run['seconds'] for run in runs), 3),
        'all_hashes_unchanged': all(run['integrity'] for run in runs),
    }
    with output.open('x', encoding='utf-8') as stream:
        json.dump({'model': model_name, 'cache': False, 'totals': totals, 'runs': runs}, stream,
                  indent=2, ensure_ascii=False)
        stream.write('\n')
    print(json.dumps(totals, ensure_ascii=False), flush=True)
    return 0 if totals['all_hashes_unchanged'] and not any('failure' in run for run in runs) else 2


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True, help='Already-installed Ollama model')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    raise SystemExit(run(args.output, args.model))
