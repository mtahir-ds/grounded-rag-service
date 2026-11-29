"""Application errors. Each carries the HTTP status and a stable error code."""


class AppError(Exception):
    """Base class for errors that are safe to show to the client."""

    status_code = 500
    code = "internal_error"
    default_message = "An unexpected error occurred."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.default_message
        super().__init__(self.message)


class EmptyFileError(AppError):
    status_code, code = 400, "empty_file"
    default_message = "The file is empty."


class NoTextError(AppError):
    status_code, code = 400, "no_extractable_text"
    default_message = "No readable text could be extracted from the file."


class CorruptFileError(AppError):
    status_code, code = 400, "corrupt_file"
    default_message = "The file is corrupt or cannot be opened."


class UnsafeFileError(AppError):
    status_code, code = 400, "unsafe_file"
    default_message = "The file was rejected because it contains unsafe content."


class BlockedQuestionError(AppError):
    status_code, code = 400, "blocked_question"
    default_message = (
        "This question was blocked because it tries to change the assistant's rules "
        "or access protected information. Ask about the content of your documents."
    )


class UnauthorizedError(AppError):
    status_code, code = 401, "unauthorized"
    default_message = "Authentication is required."


class UsernameTakenError(AppError):
    status_code, code = 409, "username_taken"
    default_message = "This username is already registered."


class DocumentNotFoundError(AppError):
    status_code, code = 404, "document_not_found"
    default_message = "Document not found."


class DuplicateDocumentError(AppError):
    status_code, code = 409, "duplicate_document"
    default_message = "This document has already been uploaded."


class FileTooLargeError(AppError):
    status_code, code = 413, "file_too_large"
    default_message = "The file or document is too large."


class UnsupportedFileTypeError(AppError):
    status_code, code = 415, "unsupported_file_type"
    default_message = "This file type is not supported."


class RateLimitedError(AppError):
    status_code, code = 429, "rate_limited"
    default_message = "Rate limit exceeded. Please wait a moment and try again."


class ServiceUnavailableError(AppError):
    status_code, code = 503, "service_unavailable"
    default_message = "A required service is unavailable. Please try again later."
