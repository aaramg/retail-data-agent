from retail_agent.infra.tracing import readable


def test_readable_messages_one_line_per_part() -> None:
    raw = (
        '[{"role":"user","parts":[{"content":"Revenue?","type":"text"}]},'
        '{"role":"assistant","parts":[{"name":"run_query","arguments":"{\'sql\': \'SELECT 1\'}","type":"tool_call"}]},'
        '{"role":"user","parts":[{"response":"{\'status\': \'ok\'}","type":"tool_call_response"}]}]'
    )

    assert readable(raw).splitlines() == [
        "user: Revenue?",
        "assistant: call run_query({'sql': 'SELECT 1'})",
        "user: response {'status': 'ok'}",
    ]


def test_readable_system_instructions_joined_and_plain_values_kept() -> None:
    assert readable('[{"content":"You are an analyst.","type":"text"}]') == "You are an analyst."
    assert readable("{'sql': 'SELECT 1'}") == "{'sql': 'SELECT 1'}"
