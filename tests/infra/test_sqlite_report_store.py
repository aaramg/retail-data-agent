from datetime import UTC, datetime
from pathlib import Path

from retail_agent.domain.report_library import Report
from retail_agent.infra.sqlite_report_store import SqliteReportStore


def report(report_id: str, owner_id: str, minute: int) -> Report:
    return Report(
        report_id=report_id,
        owner_id=owner_id,
        conversation_id="c1",
        title=f"Report {report_id}",
        question="How many orders?",
        sql=("SELECT COUNT(*) FROM orders", "SELECT 1"),
        content="| a |\n|---|\n| 1 |",
        created_at=datetime(2026, 12, 1, 12, minute, tzinfo=UTC),
    )


def test_sqlite_report_store_round_trip_keeps_every_field(tmp_path: Path) -> None:
    store = SqliteReportStore(tmp_path / "reports.db")
    original = report("r1", "ann", 0)

    store.save(original)

    assert store.for_owner("ann") == (original,)


def test_sqlite_report_store_lists_newest_first_per_owner(tmp_path: Path) -> None:
    store = SqliteReportStore(tmp_path / "reports.db")
    for saved in (report("r1", "ann", 1), report("r2", "bob", 2), report("r3", "ann", 3)):
        store.save(saved)

    assert [saved.report_id for saved in store.for_owner("ann")] == ["r3", "r1"]


def test_sqlite_report_store_delete_only_removes_owned_reports(tmp_path: Path) -> None:
    store = SqliteReportStore(tmp_path / "reports.db")
    store.save(report("r1", "ann", 1))
    store.save(report("r2", "bob", 2))

    deleted = store.delete("ann", frozenset({"r1", "r2"}))

    assert deleted == 1
    assert [saved.report_id for saved in store.for_owner("bob")] == ["r2"]


def test_sqlite_report_store_survives_reopening(tmp_path: Path) -> None:
    SqliteReportStore(tmp_path / "reports.db").save(report("r1", "ann", 1))

    assert len(SqliteReportStore(tmp_path / "reports.db").for_owner("ann")) == 1
