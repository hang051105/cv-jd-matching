"""Stable failure codes, distinct from warnings on successful parse results."""


class DocumentParserError(ValueError):
    code = "DOCUMENT_PARSER_ERROR"

    def __init__(self, message: str):
        super().__init__(f"{self.code}: {message}")


class InvalidInputError(DocumentParserError):
    code = "INVALID_INPUT"


class UploadTooLargeError(DocumentParserError):
    code = 'UPLOAD_TOO_LARGE'


class PDFPageLimitError(DocumentParserError):
    code = 'PDF_PAGE_LIMIT_EXCEEDED'


class DOCXEntryLimitError(DocumentParserError):
    code = 'DOCX_ENTRY_LIMIT_EXCEEDED'


class DOCXUncompressedLimitError(DocumentParserError):
    code = 'DOCX_UNCOMPRESSED_LIMIT_EXCEEDED'


class UnsupportedFormatError(DocumentParserError):
    code = "UNSUPPORTED_FORMAT"


class FormatMismatchError(DocumentParserError):
    code = "FORMAT_MISMATCH"


class EmptyFileError(DocumentParserError):
    code = "EMPTY_FILE"


class InvalidPDFError(DocumentParserError):
    code = "INVALID_PDF"


class EncryptedPDFError(DocumentParserError):
    code = "ENCRYPTED_PDF"


class EmptyPDFError(DocumentParserError):
    code = "ZERO_PAGE_PDF"


class InvalidDOCXError(DocumentParserError):
    code = "INVALID_DOCX"


class OCRUnavailableError(DocumentParserError):
    code = "OCR_UNAVAILABLE"


class ParserBudgetError(DocumentParserError):
    code = 'PARSER_BUDGET_EXCEEDED'


class ParserTimeoutError(DocumentParserError):
    code = 'PARSER_DEADLINE_EXCEEDED'


class ParserCapacityError(DocumentParserError):
    code = 'PARSER_CAPACITY_UNAVAILABLE'


class ParserWorkerError(DocumentParserError):
    code = 'PARSER_WORKER_FAILED'
