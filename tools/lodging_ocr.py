#!/usr/bin/env python3
"""Extract text from a trusted local hotel invoice scan."""

import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def recognize(image: Path, languages: str) -> str:
    result = subprocess.run(
        ["tesseract", str(image), "stdout", "-l", languages],
        check=True,
        stdout=subprocess.PIPE,
    )
    return result.stdout.decode("utf-8").strip()


def extract_text(source: Path, languages: str) -> str:
    if source.suffix.lower() != ".pdf":
        return recognize(source, languages)

    with TemporaryDirectory(prefix="lodging-ocr-") as directory:
        prefix = Path(directory) / "page"
        subprocess.run(
            ["pdftoppm", "-r", "300", "-gray", str(source), str(prefix)],
            check=True,
        )
        pages = sorted(
            prefix.parent.glob("page-*.pgm"),
            key=lambda page: int(page.stem.removeprefix("page-")),
        )
        return "\n\n".join(recognize(page, languages) for page in pages).strip()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Erkennt Text aus einem lokalen Hotelrechnungs-Scan (PDF, JPEG, PNG)."
    )
    parser.add_argument("source", metavar="SCAN", type=Path, help="Originalscan")
    parser.add_argument(
        "-o", "--output", type=Path, help="Textdatei (Standard: neben dem Scan als .txt)"
    )
    parser.add_argument(
        "-l", "--languages", default="deu+eng", help="Tesseract-Sprachen (Standard: deu+eng)"
    )
    args = parser.parse_args()
    source = args.source.absolute()
    output = args.output or source.with_suffix(".txt")

    if source.suffix.lower() not in {".pdf", ".jpg", ".jpeg", ".png"}:
        parser.error("Unterstützte Formate sind PDF, JPEG und PNG.")
    if not source.is_file():
        parser.error(f"Scan nicht gefunden: {source}")
    if output.exists():
        parser.error(f"Die Ausgabedatei existiert bereits: {output}")

    try:
        content = extract_text(source, args.languages)
        if not content:
            parser.exit(1, "Im Scan wurde kein Text erkannt.\n")
        with output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content + "\n")
    except (OSError, UnicodeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"OCR fehlgeschlagen: {error}\n")

    print(output)


if __name__ == "__main__":
    main()
