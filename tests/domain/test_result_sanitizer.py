import pytest

from retail_agent.domain.query_result import QueryResult
from retail_agent.domain.result_sanitizer import REDACTED, ResultSanitizer
from retail_agent.domain.thelook import THELOOK_CATALOG


@pytest.fixture
def sanitizer() -> ResultSanitizer:
    return ResultSanitizer(THELOOK_CATALOG)


def test_result_sanitizer_clean_result_unchanged(sanitizer: ResultSanitizer) -> None:
    result = QueryResult(columns=("state", "revenue"), rows=(("Texas", 1200.5), ("Ohio", 800.0)))

    sanitized = sanitizer.sanitize(result)

    assert sanitized.result == result
    assert sanitized.redactions == 0


def test_result_sanitizer_pii_column_redacted(sanitizer: ResultSanitizer) -> None:
    result = QueryResult(columns=("user_id", "Email"), rows=((1, "a@b.com"), (2, "c@d.org")))

    sanitized = sanitizer.sanitize(result)

    assert sanitized.result.rows == ((1, REDACTED), (2, REDACTED))
    assert sanitized.redactions == 2


def test_result_sanitizer_email_inside_text_scrubbed(sanitizer: ResultSanitizer) -> None:
    result = QueryResult(columns=("note",), rows=(("contact jane.doe+x@mail.example.com today",),))

    sanitized = sanitizer.sanitize(result)

    assert sanitized.result.rows == ((f"contact {REDACTED} today",),)
    assert sanitized.redactions == 1


def test_query_result_row_width_mismatch_rejected() -> None:
    with pytest.raises(ValueError, match="one value per column"):
        QueryResult(columns=("a", "b"), rows=((1,),))
