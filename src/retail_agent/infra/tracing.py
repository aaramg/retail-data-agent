"""OpenTelemetry tracing: ADK emits a span for every agent run, model call and tool call; this module decides where
they go.

Locally they go to a SQLite file (ADK's own exporter), readable with `retail-agent trace`. The same setup also
honours the standard `OTEL_EXPORTER_OTLP_*` variables, so pointing traces at Cloud Trace, Langfuse or any OTLP
collector is configuration, not code. Prompt and response content is written to spans only when
AGENT_TRACE_CONTENT is on (see `retail_agent.agent.turn`); the conversation itself lives in the session store.
"""

import json
from pathlib import Path
from typing import Any

from google.adk.telemetry.setup import OTelHooks, maybe_set_otel_providers
from google.adk.telemetry.sqlite_span_exporter import SqliteSpanExporter
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from retail_agent.domain.trace import TraceReader, TraceSpan

INVOCATION_ID_ATTRIBUTE = "gcp.vertex.agent.invocation_id"
# OpenTelemetry GenAI attributes that carry content, and the labels the trace view shows them under.
CONTENT_LABELS = {
    "gen_ai.system_instructions": "system prompt",
    "gen_ai.input.messages": "input",
    "gen_ai.output.messages": "output",
    "gen_ai.tool.call.arguments": "arguments",
    "gen_ai.tool.call.result": "result",
}


def enable_local_tracing(db_path: Path) -> None:
    exporter = SqliteSpanExporter(db_path=str(db_path))
    maybe_set_otel_providers([OTelHooks(span_processors=[SimpleSpanProcessor(exporter)])])


class SqliteTraceReader(TraceReader):
    def __init__(self, db_path: Path) -> None:
        self._exporter = SqliteSpanExporter(db_path=str(db_path))

    def spans_for(self, session_id: str, invocation_id: str) -> tuple[TraceSpan, ...]:
        spans = self._exporter.get_all_spans_for_session(session_id)
        traces = {span.context.trace_id for span in spans if invocation_of(span) == invocation_id and span.context}
        selected = [span for span in spans if span.context and span.context.trace_id in traces]
        return tuple(sorted((to_trace_span(span) for span in selected), key=lambda span: span.start_ns))


def invocation_of(span: ReadableSpan) -> object:
    return (span.attributes or {}).get(INVOCATION_ID_ATTRIBUTE)


def to_trace_span(span: ReadableSpan) -> TraceSpan:
    context = span.context
    parent = span.parent
    return TraceSpan(
        span_id=format(context.span_id, "016x") if context else "",
        parent_span_id=format(parent.span_id, "016x") if parent else None,
        name=span.name,
        start_ns=span.start_time or 0,
        end_ns=span.end_time or span.start_time or 0,
        error=span.status.description if not span.status.is_ok else None,
        content=content_of(span),
    )


def content_of(span: ReadableSpan) -> dict[str, str]:
    attributes = span.attributes or {}
    return {label: readable(str(attributes[key])) for key, label in CONTENT_LABELS.items() if key in attributes}


def readable(raw: str) -> str:
    """GenAI semantic-convention JSON (a list of messages or instruction parts) as plain lines; other values as is."""
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    if not isinstance(value, list):
        return raw
    return "\n".join(line for item in value if isinstance(item, dict) for line in item_lines(item))


def item_lines(item: dict[str, Any]) -> list[str]:
    if "parts" in item:
        return [f"{item.get('role', '?')}: {part_text(part)}" for part in item["parts"]]
    return [part_text(item)]


def part_text(part: dict[str, Any]) -> str:
    kind = part.get("type")
    if kind == "tool_call":
        return f"call {part.get('name')}({part.get('arguments')})"
    if kind == "tool_call_response":
        return f"response {part.get('response')}"
    return str(part.get("content", ""))
