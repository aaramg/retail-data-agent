from datetime import date, datetime, time
from decimal import Decimal

import pytest
from google.api_core import exceptions as google_exceptions
from requests.exceptions import ConnectionError as RequestsConnectionError

from retail_agent.domain.warehouse import InvalidQueryError, WarehouseError, WarehouseUnavailableError
from retail_agent.infra.bigquery_warehouse import to_cell_value, to_query_result, translate_bigquery_errors


def google_error(
    error_type: type[google_exceptions.GoogleAPICallError], message: str, details: tuple[str, ...] = ()
) -> Exception:
    return error_type(message, errors=[{"message": detail, "reason": "invalidQuery"} for detail in details])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("Texas", "Texas"),
        (42, 42),
        (1.5, 1.5),
        (True, True),
        (Decimal("10.25"), Decimal("10.25")),
        (date(2026, 1, 31), date(2026, 1, 31)),
        (datetime(2026, 1, 31, 12, 0), datetime(2026, 1, 31, 12, 0)),
        (time(9, 30), "09:30:00"),
        (b"\x01\x02", "AQI="),
        ([1, 2], "[1, 2]"),
        ({"b": 1, "a": 2}, '{"a": 2, "b": 1}'),
    ],
)
def test_to_cell_value_bigquery_type_converted_to_domain_value(value: object, expected: object) -> None:
    assert to_cell_value(value) == expected


def test_to_query_result_more_rows_than_limit_truncated() -> None:
    result = to_query_result(["n"], [(1,), (2,), (3,)], max_rows=2)

    assert result.rows == ((1,), (2,))
    assert result.truncated is True


def test_to_query_result_rows_within_limit_not_truncated() -> None:
    result = to_query_result(["n"], [(1,), (2,)], max_rows=2)

    assert result.truncated is False


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (google_error(google_exceptions.BadRequest, "Unrecognized name: foo"), InvalidQueryError),
        (google_error(google_exceptions.NotFound, "Not found: Table x"), InvalidQueryError),
        (google_error(google_exceptions.ServiceUnavailable, "backend error"), WarehouseUnavailableError),
        (google_error(google_exceptions.TooManyRequests, "rate limit"), WarehouseUnavailableError),
        (google_error(google_exceptions.Forbidden, "quota exceeded"), WarehouseUnavailableError),
        (TimeoutError(), WarehouseUnavailableError),
        (RequestsConnectionError("connection refused"), WarehouseUnavailableError),
    ],
)
def test_translate_bigquery_errors_vendor_error_mapped_to_domain_error(
    raised: Exception, expected: type[WarehouseError]
) -> None:
    with pytest.raises(expected), translate_bigquery_errors():
        raise raised


def test_translate_bigquery_errors_query_error_drops_request_url() -> None:
    error = google_error(
        google_exceptions.BadRequest,
        "POST https://bigquery.googleapis.com/projects/p/jobs: Unrecognized name: foo",
        details=("Unrecognized name: foo",),
    )

    with pytest.raises(InvalidQueryError) as raised, translate_bigquery_errors():
        raise error

    assert str(raised.value) == "Unrecognized name: foo"


def test_translate_bigquery_errors_query_error_keeps_message_for_the_model() -> None:
    with pytest.raises(InvalidQueryError, match="Unrecognized name: foo"), translate_bigquery_errors():
        raise google_error(google_exceptions.BadRequest, "Unrecognized name: foo")
