"""Saved reports: saved only on request, visible only to their author, deleted only after the user confirms.

Ownership is enforced twice: the library filters every lookup by owner, and the store deletes only rows that
belong to the owner, so a report id from someone else is ignored rather than deleted.
"""

import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict

from retail_agent.domain.result_sanitizer import scrub_emails


class Report(BaseModel):
    model_config = ConfigDict(frozen=True)

    report_id: str
    owner_id: str
    conversation_id: str
    title: str
    question: str
    sql: tuple[str, ...]
    content: str
    created_at: datetime


class ReportStore(ABC):
    @abstractmethod
    def save(self, report: Report) -> None:
        """Stores a new report."""

    @abstractmethod
    def for_owner(self, owner_id: str) -> tuple[Report, ...]:
        """Every report of `owner_id`, newest first."""

    @abstractmethod
    def delete(self, owner_id: str, report_ids: frozenset[str]) -> int:
        """Deletes the given reports that belong to `owner_id`; returns how many were deleted."""


class ReportLibrary:
    def __init__(
        self,
        store: ReportStore,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        new_id: Callable[[], str] = lambda: uuid.uuid4().hex[:12],
    ) -> None:
        self._store = store
        self._clock = clock
        self._new_id = new_id

    def draft(
        self, owner_id: str, conversation_id: str, title: str, question: str, sql: tuple[str, ...], content: str
    ) -> Report:
        """A new report with its id and time, personal data scrubbed from the content. Nothing is stored yet."""
        return Report(
            report_id=self._new_id(),
            owner_id=owner_id,
            conversation_id=conversation_id,
            title=title.strip(),
            question=question,
            sql=sql,
            content=str(scrub_emails(content)),
            created_at=self._clock(),
        )

    def save(self, report: Report) -> None:
        self._store.save(report)

    def list(self, owner_id: str) -> tuple[Report, ...]:
        return self._store.for_owner(owner_id)

    def find(self, owner_id: str, mentioning: str, conversation_id: str | None) -> tuple[Report, ...]:
        """Reports of `owner_id` that mention the text (any report when empty), optionally from one conversation."""
        return tuple(
            report
            for report in self._store.for_owner(owner_id)
            if mentions(report, mentioning) and conversation_id in (None, report.conversation_id)
        )

    def delete(self, owner_id: str, report_ids: frozenset[str]) -> int:
        return self._store.delete(owner_id, report_ids)


def mentions(report: Report, text: str) -> bool:
    needle = text.strip().casefold()
    return not needle or any(needle in field.casefold() for field in (report.title, report.question, report.content))
