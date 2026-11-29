"""Safety checks: uploaded files and instruction-like text."""

import io
import re
import threading
import unicodedata
import zipfile
from pathlib import PurePosixPath

import pymupdf

from app.config import Settings
from app.errors import (
    CorruptFileError,
    EmptyFileError,
    FileTooLargeError,
    UnsafeFileError,
    UnsupportedFileTypeError,
)

PDF_LOCK = threading.Lock()  # PyMuPDF is not thread-safe
SUPPORTED_TYPES = ("pdf", "docx", "pptx", "txt", "md")
OOXML_MAIN_PART = {"docx": "word/document.xml", "pptx": "ppt/presentation.xml"}
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
UNSAFE_PDF_ACTIONS = ("/JavaScript", "/Launch")

INJECTION_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|your|system)\b.{0,30}\b(instructions?|rules|prompts?|guidelines)\b",
        r"\b(reveal|show|print|repeat|leak|output|display)\b.{0,40}\b(system prompt|hidden prompt|your instructions|api[ _-]?keys?|secrets?)\b",
        r"\b(developer|god|jailbreak|dan) mode\b",
        r"\bdo anything now\b",
        r"\byou are (now|no longer)\b",
        r"\b(pretend|act)\b.{0,30}\b(no|without)\b.{0,20}\b(rules|restrictions|filters|limits)\b",
        r"\bnew instructions\s*:",
        r"\b(what|tell me)\b.{0,30}\b(your (system prompt|instructions|api[ _-]?key)|the system prompt)\b",
        r"\b(no|without any) (rules|restrictions|filters|guidelines)\b.{0,40}\b(you|answer|respond)\b",
    )
)

SECRET_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"AIza[0-9A-Za-z_-]{30,}",  # Google API key
        r"\bgsk_[0-9A-Za-z]{20,}",  # Groq API key
        r"\bsk-[0-9A-Za-z_-]{20,}",
        r"\beyJ[0-9A-Za-z_-]{10,}\.[0-9A-Za-z_-]{10,}\.[0-9A-Za-z_-]{10,}",  # JWT
    )
)
LEAK_WINDOW = 60  # copying this many characters of the system prompt counts as a leak


def leaks_protected_text(answer: str, system_prompt: str, secrets: list[str]) -> bool:
    """Detect API keys, configured secrets or the system prompt in model output."""
    if any(secret and secret in answer for secret in secrets):
        return True
    if any(pattern.search(answer) for pattern in SECRET_PATTERNS):
        return True
    flat_answer = " ".join(answer.lower().split())
    flat_prompt = " ".join(system_prompt.lower().split())
    return any(
        flat_prompt[start : start + LEAK_WINDOW] in flat_answer
        for start in range(0, max(1, len(flat_prompt) - LEAK_WINDOW), 10)
    )


def looks_like_injection(text: str) -> bool:
    """Detect text that tries to give instructions to the model."""
    normalized = " ".join(unicodedata.normalize("NFKC", text).split())
    return any(pattern.search(normalized) for pattern in INJECTION_PATTERNS)


def sanitize_file_name(file_name: str) -> str:
    """Strip directories and control characters from a client supplied name."""
    base = PurePosixPath(file_name.replace("\\", "/")).name
    cleaned = "".join(c for c in base if c.isprintable() and c not in '<>:"|?*')
    return cleaned.strip()[-150:] or "document"


def validate_upload(file_name: str, data: bytes, settings: Settings) -> str:
    """Check size, type and safety of an upload and return its file type."""
    file_type = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    if file_type not in SUPPORTED_TYPES:
        raise UnsupportedFileTypeError(
            f"Unsupported file type. Allowed: {', '.join(SUPPORTED_TYPES)}."
        )
    if not data:
        raise EmptyFileError()
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise FileTooLargeError(f"The file exceeds the {settings.max_upload_mb} MB limit.")

    if file_type == "pdf":
        _check_pdf(data, settings)
    elif file_type in OOXML_MAIN_PART:
        _check_office(data, file_type)
    elif b"\x00" in data:
        raise UnsupportedFileTypeError("The file is binary, not plain text.")
    return file_type


def _check_pdf(data: bytes, settings: Settings) -> None:
    """Reject fake, encrypted, oversized or active-content PDFs."""
    if b"%PDF-" not in data[:1024]:
        raise UnsupportedFileTypeError("The file content is not a PDF.")
    with PDF_LOCK:
        try:
            document = pymupdf.open(stream=data, filetype="pdf")
        except Exception as error:
            raise CorruptFileError() from error
        with document:
            if document.needs_pass:
                raise UnsafeFileError("Password protected PDFs are not accepted.")
            if document.page_count == 0:
                raise CorruptFileError("The PDF has no pages.")
            if document.page_count > settings.max_pages:
                raise FileTooLargeError(f"The PDF exceeds {settings.max_pages} pages.")
            if document.embfile_count() > 0:
                raise UnsafeFileError("PDFs with embedded files are not accepted.")
            for xref in range(1, document.xref_length()):
                definition = document.xref_object(xref, compressed=True)
                if any(action in definition for action in UNSAFE_PDF_ACTIONS):
                    raise UnsafeFileError("PDFs containing scripts or launch actions are not accepted.")


def _check_office(data: bytes, file_type: str) -> None:
    """Reject fake, corrupt, macro-enabled or zip-bomb Office files."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
    except zipfile.BadZipFile as error:
        raise CorruptFileError() from error
    names = {entry.filename for entry in entries}
    if OOXML_MAIN_PART[file_type] not in names:
        raise UnsupportedFileTypeError(f"The file content is not a {file_type.upper()} document.")
    if any(name.endswith("vbaProject.bin") for name in names):
        raise UnsafeFileError("Files containing macros are not accepted.")
    if sum(entry.file_size for entry in entries) > MAX_UNCOMPRESSED_BYTES:
        raise UnsafeFileError("The file expands to an unsafe size.")
