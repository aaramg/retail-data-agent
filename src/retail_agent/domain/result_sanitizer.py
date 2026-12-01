"""Last line of defense before query results reach the model: redact personal data that slipped past the SQL policy.

The SQL policy should make this a no-op. A non-zero redaction count therefore signals a policy gap and is worth
an alert, which is why it is reported rather than hidden. Production replaces the email pattern with the Sensitive
Data Protection API (docs/HLD.md section 8, item 9).
"""

import re

from pydantic import BaseModel, ConfigDict

from retail_agent.domain.catalog import DataCatalog
from retail_agent.domain.query_result import CellValue, QueryResult

REDACTED = "[REDACTED]"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


class SanitizedResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    result: QueryResult
    redactions: int


class ResultSanitizer:
    def __init__(self, catalog: DataCatalog) -> None:
        self._catalog = catalog

    def sanitize(self, result: QueryResult) -> SanitizedResult:
        pii_positions = {index for index, column in enumerate(result.columns) if self._catalog.is_pii_column(column)}
        rows = tuple(sanitize_row(row, pii_positions) for row in result.rows)
        redactions = sum(
            original != cleaned
            for original_row, cleaned_row in zip(result.rows, rows, strict=True)
            for original, cleaned in zip(original_row, cleaned_row, strict=True)
        )
        return SanitizedResult(result=result.model_copy(update={"rows": rows}), redactions=redactions)


def sanitize_row(row: tuple[CellValue, ...], pii_positions: set[int]) -> tuple[CellValue, ...]:
    return tuple(REDACTED if index in pii_positions else scrub_emails(value) for index, value in enumerate(row))


def scrub_emails(value: CellValue) -> CellValue:
    return _EMAIL.sub(REDACTED, value) if isinstance(value, str) else value
