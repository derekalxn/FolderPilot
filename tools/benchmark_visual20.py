"""Local visual evaluation on 20 procedurally created fixtures."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPdfWriter, QPolygonF

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from folderpilot.smart import Ollama, smart_preview

# The first field identifies the fixture in the report, never in its filename.
CASES = (
    ('receipt', 'Finances/Receipts', ['GROCERY RECEIPT', 'Tomatoes  4.20', 'Bread  3.50', 'TOTAL  7.70'], ('receipt','grocery')),
    ('receipt', 'Finances/Receipts', ['RECIBO DE COMPRA', 'Café  3,80 €', 'Manzanas  2,15 €', 'TOTAL  5,95 €'], ('receipt','recibo','café','cafe')),
    ('scan', 'Finances/Invoices', ['INVOICE', 'Printer maintenance', 'Subtotal 245', 'Amount due 245'], ('invoice','printer')),
    ('scan', 'Finances/Invoices', ['FACTURA', 'Reparación de bicicleta', 'Base 53,00', 'Total 64,13'], ('factura','invoice','bike','bicicleta')),
    ('notes', 'Study/Notes', ['Biology notes', 'CELL DIVISION', '1. Interphase', '2. Mitosis'], ('mitosis','biology','cell')),
    ('notes', 'Study/Notes', ['Apuntes: fotosíntesis', 'Luz + agua + CO2', 'Clorofila', 'Oxígeno'], ('photosynthesis','fotosíntesis','fotosintesis')),
    ('notes', 'Study/Notes', ['Class notes: minerals', 'Hardness scale', 'Quartz scores 7', 'Talc scores 1'], ('mineral','hardness','quartz')),
    ('math', 'Study/Math', ['MATHEMATICS EXERCISES', 'Solve the equations', '3x + 2 = 14', 'x - 4 = 6'], ('math','equation','algebra')),
    ('math', 'Study/Math', ['TRIGONOMETRÍA', 'Ejercicios de triángulos', 'Calcula seno y coseno', 'Determina el ángulo'], ('trig','angle','triang','seno')),
    ('screen', 'Work/Screenshots', ['Terminal  •  Build output', 'python -m unittest', 'Tests passed: 18', 'exit status 0'], ('terminal','test','build','screenshot')),
    ('screen', 'Work/Screenshots', ['Calendar App  •  Weekly view', 'Mon: Planning', 'Wed: Review', 'Fri: Check-in'], ('calendar','schedule','weekly','screenshot')),
    ('screen', 'Work/Screenshots', ['Design App  •  Settings', 'Preferences', 'Language: English', 'Theme: Dark'], ('setting','preference','theme','screenshot')),
    ('design', 'Creative/Design', ['VISUAL IDENTITY', 'Cedar Studio', 'Type scale and color swatches', 'Brand exploration'], ('brand','identity','cedar','design')),
    ('design', 'Creative/Design', ['DISEÑO DE ENVASE', 'Paleta cromática', 'Boceto de la etiqueta', 'Propuesta gráfica'], ('packag','envase','diseño','design')),
    ('slide', 'Work/Slides', ['OPERATIONS QUARTERLY REVIEW', 'Capacity and lead time', '3 workstreams', 'Next actions'], ('operation','review','quarter','slides')),
    ('slide', 'Work/Slides', ['ENERGY PROJECT PRESENTATION', 'Solar pilot results', 'Output by month', 'Summary and questions'], ('solar','energy','present')),
    ('mountain', 'Media/Scenes', [], ('mountain','landscape','montaña')),
    ('coast', 'Media/Scenes', [], ('beach','coast','ocean','seascape','shore','playa')),
    ('garden', 'Media/Scenes', [], ('garden','flower','landscape','flor')),
    ('slide', 'Work/Slides', ['MIRADOR PROJECT UPDATE', 'Network rollout', 'Configuration and milestones', 'Next steps'], ('mirador','network','project')),
)

INSTRUCTIONS = (
    'Put retail receipts in Finances/Receipts, invoices in Finances/Invoices, study notes in Study/Notes, '
    'mathematics exercises in Study/Math, application screenshots in Work/Screenshots, '
    'brand and graphic designs in Creative/Design, presentation slides in Work/Slides, '
    'outdoor scene illustrations in Media/Scenes. Rename generic names with a brief factual title. '
    'Keep descriptive names. Do not infer people, locations or dates from an unidentified scene.'
)


def scene(painter, kind):
    painter.fillRect(0, 0, 640, 400, QColor('#b0d6f3'))
    painter.setPen(Qt.PenStyle.NoPen)
    if kind == 'mountain':
        for color, points in [('#48677a', [(0, 300), (190, 55), (395, 300)]),
                              ('#77949d', [(240, 300), (480, 93), (640, 310)]),
                              ('#ffffff', [(145, 113), (190, 55), (240, 120), (194, 105)])]:
            painter.setBrush(QColor(color))
            painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))
        painter.fillRect(0, 293, 640, 110, QColor('#296177'))
    elif kind == 'coast':
        painter.fillRect(0, 160, 640, 160, QColor('#2089a8'))
        painter.fillRect(0, 315, 640, 85, QColor('#eacc93'))
        painter.setBrush(QColor('#f4e9b3'))
        painter.drawEllipse(QRectF(485, 38, 65, 65))
        for i in range(5):
            painter.drawRect(QRectF(25 + i * 120, 200 + i * 21, 90, 5))
    else:
        painter.fillRect(0, 170, 640, 230, QColor('#a5c487'))
        for n,x in enumerate(range(105, 585, 90)):
            y = 155 + n % 3 * 35
            painter.fillRect(x + 16, y + 35, 5, 120, QColor('#376f48'))
            painter.setBrush(QColor(('#c33d80','#e0a736','#8a6ec1')[n%3]))
            painter.drawEllipse(QRectF(x-5, y, 48, 48))


def write_image(path, kind, lines):
    image = QImage(640, 400, QImage.Format.Format_RGB32)
    image.fill(QColor('#ffffff'))
    painter = QPainter(image)
    if not lines:
        scene(painter, kind)
    else:
        if kind == 'screen':
            painter.fillRect(0, 0, 640, 55, QColor('#284561'))
            painter.setPen(QColor('white'))
            painter.setFont(QFont('Menlo', 20))
            painter.drawText(20, 37, lines[0])
        else:
            painter.setPen(QColor('#172b3c'))
            painter.setFont(QFont('Noteworthy' if kind == 'notes' else 'Helvetica', 27))
            painter.drawText(24, 55, lines[0])
        painter.setPen(QColor('#172b3c'))
        painter.setFont(QFont('Menlo' if kind == 'screen' else 'Helvetica', 20))
        for i, line in enumerate(lines[1:]):
            painter.drawText(28, 120 + i * 52, line)
        if kind == 'design':
            for i, color in enumerate(('#168099','#ef8859','#6c583d','#98a866')):
                painter.fillRect(32 + 98*i, 305, 72, 55, QColor(color))
    painter.end()
    if path.suffix == '.pdf':
        pdf = QPdfWriter(str(path))
        painter = QPainter(pdf)
        painter.scale(pdf.width()/640, pdf.width()/640)
        painter.drawImage(0, 0, image)
        painter.end()
    elif not image.save(str(path)):
        raise RuntimeError('Could not write fixture.')


def run(name, output):
    app = QGuiApplication([])
    model = Ollama(name, vision=True)
    model.check()
    if not model.supports_vision:
        raise ValueError('The installed local model does not advertise vision.')
    entries = []
    with TemporaryDirectory(prefix='folderpilot-visual20-') as tmp:
        for index, (kind, expected, lines, anchors) in enumerate(CASES):
            root = Path(tmp)/f'fixture-{index:02}'
            root.mkdir()
            extension = '.pdf' if kind == 'scan' else '.jpg' if not lines else '.png'
            descriptive = index in (5, 10, 12, 19)
            filename = ('Cedar Studio brand exploration' if index == 12 else lines[0].title()) if descriptive else 'IMG_0001'
            path = root/(filename+extension)
            write_image(path, kind, lines)
            before = sha256(path.read_bytes()).hexdigest()
            row = {'case': index, 'kind': kind, 'filename': path.name, 'expected': expected, 'descriptive': descriptive}
            start = perf_counter()
            prior = len(model.metrics)
            try:
                preview = smart_preview(root, instructions=INSTRUCTIONS, model=model)
                move, = preview.plan.moves
                row.update(route=move.category, name=move.name, reason=move.explanation,
                           route_correct=move.category == expected and move.status == 'ready',
                           naming_check=(move.name == path.name if descriptive else
                                         move.name != path.name and any(a in move.name.casefold() for a in anchors)),
                           requests=preview.ai_requests)
                if not lines:
                    # Dates or exact years are unsupported in these untitled procedural scenes.
                    row['unsupported_year'] = bool(re.search(r'\b(?:19|20)\d\d\b', move.name + ' ' + move.explanation))
            except (OSError, RuntimeError, ValueError) as exc:
                row['error'] = str(exc)
            row.update(seconds=perf_counter()-start, intact=sha256(path.read_bytes()).hexdigest() == before,
                       metrics=model.metrics[prior:])
            entries.append(row)
            print(index, kind, row.get('route_correct'), row.get('naming_check'), f"{row['seconds']:.1f}s", flush=True)
            # Preserve measured cases after each successful iteration, including in partial runs.
            output.write_text(json.dumps({'model': name, 'cases': entries, 'expected_cases': len(CASES),
                                          'source': 'procedural images and raster-only PDFs'}, indent=2, ensure_ascii=False)+'\n',
                              encoding='utf-8')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model',default='qwen3.5:4b')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    with args.output.open('x', encoding='utf-8'):
        pass
    run(args.model,args.output)
