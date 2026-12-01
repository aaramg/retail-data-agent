"""Why a generated query was refused. The message is written for the model, so it can correct the query."""

from enum import StrEnum


class RejectionReason(StrEnum):
    SYNTAX_ERROR = "syntax_error"
    MULTIPLE_STATEMENTS = "multiple_statements"
    NOT_READ_ONLY = "not_read_only"
    TABLE_NOT_ALLOWED = "table_not_allowed"
    PII_COLUMN = "pii_column"
    ROW_EXPANSION = "row_expansion"
    SCAN_TOO_LARGE = "scan_too_large"


class QueryRejectedError(Exception):
    def __init__(self, reason: RejectionReason, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
