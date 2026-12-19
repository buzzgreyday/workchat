"""
The history budget: which earlier tool results go back to the model.
"""
from app.services.chat.budget import fit_tool_results, omitted_note


def turn(call_id: str, tool: str, result: str, reply: str) -> list[dict]:
    """One earlier turn that called a tool: the question, the call, its result, the reply."""
    return [
        {"role": "user", "content": f"question before {call_id}"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": tool, "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": call_id, "content": result},
        {"role": "assistant", "content": reply},
    ]


HISTORY = [
    *turn("call_1", "github_get_file_contents", "a" * 1000, "The first file shows the route."),
    *turn("call_2", "search_entry_index", "b" * 1000, "The CV says so too."),
    *turn("call_3", "github_get_file_contents", "c" * 1000, "And this one the tokens."),
]


def tool_contents(history: list[dict]) -> list[str]:
    return [m["content"] for m in history if m["role"] == "tool"]


def test_a_history_within_budget_is_untouched():
    assert fit_tool_results(HISTORY, 3000) == HISTORY


def test_over_budget_the_oldest_results_go_first():
    fitted = fit_tool_results(HISTORY, 2200)
    assert tool_contents(fitted) == [omitted_note("github_get_file_contents"), "b" * 1000, "c" * 1000]


def test_as_many_go_as_it_takes():
    fitted = fit_tool_results(HISTORY, 1300)
    assert tool_contents(fitted) == [omitted_note("github_get_file_contents"), omitted_note("search_entry_index"), "c" * 1000]


def test_questions_replies_and_calls_are_always_kept():
    """The conversation, and the call-and-result pairing the model's API requires."""
    fitted = fit_tool_results(HISTORY, 0)
    assert [m["role"] for m in fitted] == [m["role"] for m in HISTORY]
    assert [m["content"] for m in fitted if m["role"] != "tool"] == [m["content"] for m in HISTORY if m["role"] != "tool"]
    assert [m.get("tool_call_id") for m in fitted] == [m.get("tool_call_id") for m in HISTORY]
    assert all(content.startswith("[An earlier result of") for content in tool_contents(fitted))


def test_the_history_the_client_sent_is_not_changed():
    """Its signature is over what was sent; fitting makes new messages instead."""
    before = [dict(m) for m in HISTORY]
    fit_tool_results(HISTORY, 0)
    assert HISTORY == before


def test_a_result_shorter_than_its_note_is_kept():
    history = [{"role": "tool", "tool_call_id": "short", "content": "{\"count\": 0}"}]
    assert fit_tool_results(history, 0) == history


def test_a_result_whose_call_is_missing_is_still_named():
    history = [{"role": "tool", "tool_call_id": "orphan", "content": "x" * 500}]
    assert tool_contents(fit_tool_results(history, 0)) == [omitted_note("a tool")]
