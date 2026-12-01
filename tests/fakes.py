"""Test doubles for ports, shared by tests in several layers."""

from retail_agent.domain.report_library import Report, ReportStore
from retail_agent.domain.turn_metrics import MetricsStore, TurnRecord


class InMemoryReportStore(ReportStore):
    def __init__(self) -> None:
        self.reports: dict[str, Report] = {}

    def save(self, report: Report) -> None:
        self.reports[report.report_id] = report

    def for_owner(self, owner_id: str) -> tuple[Report, ...]:
        owned = [report for report in self.reports.values() if report.owner_id == owner_id]
        return tuple(sorted(owned, key=lambda report: report.created_at, reverse=True))

    def delete(self, owner_id: str, report_ids: frozenset[str]) -> int:
        doomed = [rid for rid in report_ids if rid in self.reports and self.reports[rid].owner_id == owner_id]
        for report_id in doomed:
            del self.reports[report_id]
        return len(doomed)


class InMemoryMetricsStore(MetricsStore):
    def __init__(self) -> None:
        self.turns: list[TurnRecord] = []

    def record(self, turn: TurnRecord) -> None:
        self.turns.append(turn)

    def recent(self, limit: int) -> tuple[TurnRecord, ...]:
        return tuple(reversed(self.turns))[:limit]
