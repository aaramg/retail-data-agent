from google.adk.events import Event
from google.genai import types

from retail_agent.agent.inspection import MAX_TEXT, messages_of


def event(author: str, *parts: types.Part) -> Event:
    return Event(author=author, invocation_id="e-1", content=types.Content(role="model", parts=list(parts)))


def test_messages_of_shows_tool_call_with_its_sql() -> None:
    call = types.FunctionCall(name="run_query", args={"sql": "SELECT 1"})

    messages = messages_of(event("analyst", types.Part(function_call=call)))

    assert [(m.kind, m.text) for m in messages] == [("tool_call", 'run_query({"sql": "SELECT 1"})')]


def test_messages_of_summarizes_tool_result_status_and_message() -> None:
    response = types.FunctionResponse(name="run_query", response={"status": "rejected", "message": "Only SELECT."})

    messages = messages_of(event("analyst", types.Part(function_response=response)))

    assert [(m.author, m.kind, m.text) for m in messages] == [("tool", "tool_result", "status=rejected Only SELECT.")]


def test_messages_of_labels_thoughts_and_clips_long_text() -> None:
    thought = types.Part(text="Checking the date range first.", thought=True)
    answer = types.Part(text="x" * (MAX_TEXT + 50))

    messages = messages_of(event("analyst", thought, answer))

    assert [message.kind for message in messages] == ["thought", "text"]
    assert messages[1].text.endswith("…")


def test_messages_of_shows_confirmation_decision() -> None:
    response = types.FunctionResponse(name="adk_request_confirmation", response={"confirmed": True, "payload": {}})

    messages = messages_of(event("user", types.Part(function_response=response)))

    assert [m.text for m in messages] == ["confirmed=true"]
