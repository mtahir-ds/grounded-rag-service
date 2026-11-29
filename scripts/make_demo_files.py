"""Create files that demonstrate error handling, upload guardrails and edge cases.

Usage: python -m scripts.make_demo_files
"""

import io
import zipfile

import pymupdf

from app.config import BASE_DIR

OUT = BASE_DIR / "demo_files"

URDU = """دفتر کا نوٹس
عید کی چھٹیاں تین دن ہوں گی۔ دفتر پیر کو دوبارہ کھلے گا۔
Special characters: é ñ ü € £ ¥ © ± ≤ ≥
| Room | Seats |
| Indus | 16 |
"""


def _pdf(**save_options: object) -> bytes:
    with pymupdf.open() as document:
        document.new_page().insert_text((50, 72), "Demo document used to test upload checks.")
        return document.tobytes(**save_options)


def _script_pdf() -> bytes:
    with pymupdf.open() as document:
        document.new_page().insert_text((50, 72), "This PDF runs a script when opened.")
        document.xref_set_key(
            document.pdf_catalog(), "OpenAction", "<</S/JavaScript/JS(app.alert(1))>>"
        )
        return document.tobytes()


def _blank_pdf() -> bytes:
    with pymupdf.open() as document:
        document.new_page()
        return document.tobytes()


def _macro_docx() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", "<w:document/>")
        archive.writestr("word/vbaProject.bin", "macro placeholder")
    return buffer.getvalue()


def main() -> None:
    """Write all demo files."""
    files = {
        "01_unsupported.exe": b"not a document",
        "02_empty.txt": b"",
        "03_blank_no_text.pdf": _blank_pdf(),
        "04_fake.pdf": b"This is text pretending to be a PDF.",
        "05_corrupt.docx": b"PK this archive is broken",
        "06_password_protected.pdf": _pdf(
            encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="demo", owner_pw="owner"
        ),
        "07_javascript.pdf": _script_pdf(),
        "08_macro.docx": _macro_docx(),
        "09_too_large.txt": b"large file line\n" * 270_000,  # about 4.1 MB
        "10_urdu_and_symbols.txt": URDU.encode("utf-8"),
    }
    OUT.mkdir(exist_ok=True)
    for name, data in files.items():
        (OUT / name).write_bytes(data)
    print(f"Wrote {len(files)} files to {OUT}")


if __name__ == "__main__":
    main()
