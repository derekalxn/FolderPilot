"""Measure real Ollama vision on generated receipt and math screenshot fixtures."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter

from PySide6.QtGui import QGuiApplication, QColor, QFont, QImage, QPainter, QPdfWriter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from folderpilot.smart import Ollama, smart_preview


def fixture(path, lines):
    image = QImage(720, 420, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setPen(QColor("black"))
    painter.setFont(QFont("Helvetica", 26))
    for index, line in enumerate(lines, 1):
        painter.drawText(35, index * 60, line)
    painter.end()
    if path.suffix == ".pdf":
        pdf = QPdfWriter(str(path))
        painter = QPainter(pdf)
        # Embed a raster instead of a text layer to exercise scanned-PDF fallback.
        painter.scale(pdf.width() / image.width(), pdf.width() / image.width())
        painter.drawImage(0, 0, image)
        painter.end()
    elif not image.save(str(path)):
        raise RuntimeError("Could not save the synthetic image.")


def run(model_name, extended=False, selected=None):
    app = QGuiApplication([])
    model = Ollama(model_name, vision=True)
    model.check()
    if not model.supports_vision:
        raise RuntimeError("The installed model does not advertise vision.")
    cases = {
        "receipt": (["GROCERY RECEIPT", "Apples    $2.49", "Bread    $3.75", "TOTAL    $6.24"], "Finances/Receipts"),
        "math": (["ALGEBRA WORKSHEET", "Solve for x:", "2x + 7 = 15", "3x - 9 = 0"], "School/Math"),
    }
    if extended:
        cases = {
            "invoice_scan": (["INVOICE", "Commercial maintenance", "Payment due: 420 EUR"], "Office/Invoices"),
            "class_notes": (["BIOLOGY CLASS NOTES", "Mitosis and cell division", "Prophase / Metaphase"], "Study/Biology"),
            "design": (["BRAND IDENTITY", "Moss Studio", "Logo concept and color palette"], "Creative/Brand"),
            "presentation": (["Q2 SALES PRESENTATION", "Regional targets", "Revenue and forecast"], "Office/Presentations"),
        }
    if selected:
        if selected not in cases:
            raise ValueError(f'Unknown case {selected!r}')
        cases = {selected: cases[selected]}
    records = []
    with tempfile.TemporaryDirectory(prefix="folderpilot-vision-") as temp:
        for case, (lines, expected) in cases.items():
            root = Path(temp) / case
            root.mkdir()
            path = root / ("IMG_0001.pdf" if case == "invoice_scan" else "IMG_0001.png")
            fixture(path, lines)
            original = sha256(path.read_bytes()).hexdigest()
            start = perf_counter()
            offset = len(model.metrics)
            record = {"case": case, "expected_destination": expected}
            try:
                plan = smart_preview(
                    root,
                    model=model,
                    instructions=(
                        ("Put invoices in Office/Invoices, biology notes in Study/Biology, "
                         "brand designs in Creative/Brand, and sales slides in Office/Presentations. ")
                        if extended else
                        "Route a receipt to Finances/Receipts and an algebra worksheet to School/Math. "
                    ) + "Use a short descriptive filename based on visible evidence.",
                )
                move, = plan.plan.moves
                record.update(destination=move.category, name=move.name, reason=move.explanation,
                              route_correct=move.category == expected,
                              renamed=move.name != path.name, ai_requests=plan.ai_requests)
            except (ValueError, RuntimeError, OSError) as exc:
                record["error"] = str(exc)
            record.update(seconds=perf_counter()-start, metrics=model.metrics[offset:],
                          integrity=path.is_file() and sha256(path.read_bytes()).hexdigest() == original)
            records.append(record)
    return {"inference": "real local Ollama", "model": model_name, "cases": records}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen3.5:4b")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extended", action="store_true")
    parser.add_argument("--case", help="Run one fixture from the selected suite.")
    args = parser.parse_args()
    result = run(args.model, args.extended, args.case)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if all(c.get("route_correct") and c.get("renamed") and c["integrity"]
                              for c in result["cases"]) else 2)
