from datetime import UTC, datetime, timedelta
from itertools import count

import pytest

from retail_agent.domain.report_library import Report, ReportLibrary
from retail_agent.domain.result_sanitizer import REDACTED
from tests.fakes import InMemoryReportStore


@pytest.fixture
def library() -> ReportLibrary:
    ticks = count()
    ids = count(1)
    return ReportLibrary(
        InMemoryReportStore(),
        clock=lambda: datetime(2026, 12, 1, tzinfo=UTC) + timedelta(minutes=next(ticks)),
        new_id=lambda: f"r{next(ids)}",
    )


def save(library: ReportLibrary, owner: str, title: str, conversation: str = "c1", content: str = "Body") -> Report:
    report = library.draft(owner, conversation, title, "question", ("SELECT 1",), content)
    library.save(report)
    return report


def test_report_library_save_scrubs_emails_from_content(library: ReportLibrary) -> None:
    report = save(library, "ann", "Top customers", content="Contact jo@example.com for details")

    assert report.content == f"Contact {REDACTED} for details"


def test_report_library_list_shows_only_own_reports_newest_first(library: ReportLibrary) -> None:
    save(library, "ann", "First")
    save(library, "bob", "Bob's")
    save(library, "ann", "Second")

    assert [report.title for report in library.list("ann")] == ["Second", "First"]


def test_report_library_find_matches_text_case_insensitively(library: ReportLibrary) -> None:
    save(library, "ann", "Outerwear trends", content="Driven by ACME Wear")
    save(library, "ann", "Swim season")

    assert [report.title for report in library.find("ann", "acme wear", None)] == ["Outerwear trends"]


def test_report_library_find_limited_to_one_conversation(library: ReportLibrary) -> None:
    save(library, "ann", "Old", conversation="c0")
    save(library, "ann", "New", conversation="c1")

    assert [report.title for report in library.find("ann", "", "c1")] == ["New"]


def test_report_library_delete_ignores_other_owners_reports(library: ReportLibrary) -> None:
    mine = save(library, "ann", "Mine")
    theirs = save(library, "bob", "Theirs")

    deleted = library.delete("ann", frozenset({mine.report_id, theirs.report_id}))

    assert deleted == 1
    assert [report.title for report in library.list("bob")] == ["Theirs"]
