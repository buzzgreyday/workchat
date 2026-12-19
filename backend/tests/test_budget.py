"""
The history budget: which earlier tool results go back to the model.
"""
from app.services.chat.budget import ResultsBudget, fit_tool_results, omitted_note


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


def within(chars: int) -> ResultsBudget:
    """A budget that trims to just under its limit, as the tests before trim-to assumed."""
    return ResultsBudget(limit_chars=chars, trim_to_chars=chars)


def tool_contents(history: list[dict]) -> list[str]:
    return [m["content"] for m in history if m["role"] == "tool"]


def test_a_history_within_budget_is_untouched():
    assert fit_tool_results(HISTORY, within(3000)) == HISTORY


def test_over_budget_the_oldest_results_go_first():
    fitted = fit_tool_results(HISTORY, within(2200))
    assert tool_contents(fitted) == [omitted_note("github_get_file_contents"), "b" * 1000, "c" * 1000]


def test_as_many_go_as_it_takes():
    fitted = fit_tool_results(HISTORY, within(1300))
    assert tool_contents(fitted) == [omitted_note("github_get_file_contents"), omitted_note("search_entry_index"), "c" * 1000]


def test_questions_replies_and_calls_are_always_kept():
    """The conversation, and the call-and-result pairing the model's API requires."""
    fitted = fit_tool_results(HISTORY, within(0))
    assert [m["role"] for m in fitted] == [m["role"] for m in HISTORY]
    assert [m["content"] for m in fitted if m["role"] != "tool"] == [m["content"] for m in HISTORY if m["role"] != "tool"]
    assert [m.get("tool_call_id") for m in fitted] == [m.get("tool_call_id") for m in HISTORY]
    assert all(content.startswith("[An earlier result of") for content in tool_contents(fitted))


def test_the_history_the_client_sent_is_not_changed():
    """Its signature is over what was sent; fitting makes new messages instead."""
    before = [dict(m) for m in HISTORY]
    fit_tool_results(HISTORY, within(0))
    assert HISTORY == before


def test_a_result_shorter_than_its_note_is_kept():
    history = [{"role": "tool", "tool_call_id": "short", "content": "{\"count\": 0}"}]
    assert fit_tool_results(history, within(0)) == history


def test_a_result_whose_call_is_missing_is_still_named():
    history = [{"role": "tool", "tool_call_id": "orphan", "content": "x" * 500}]
    assert tool_contents(fit_tool_results(history, within(0))) == [omitted_note("a tool")]



def test_over_the_limit_it_trims_well_below_it():
    """So the rewrite, which costs a prompt-cache miss, does not happen again next round."""
    fitted = fit_tool_results(HISTORY, ResultsBudget(limit_chars=2900, trim_to_chars=1500))
    assert tool_contents(fitted) == [omitted_note("github_get_file_contents"), omitted_note("search_entry_index"), "c" * 1000]


def test_under_the_limit_nothing_is_trimmed_even_above_the_mark():
    """Between the mark and the limit, the history is left alone — that is the point of the gap."""
    assert fit_tool_results(HISTORY, ResultsBudget(limit_chars=3000, trim_to_chars=1000)) == HISTORY


def test_the_mark_is_a_share_of_the_limit():
    assert ResultsBudget.of(40_000, 0.5) == ResultsBudget(limit_chars=40_000, trim_to_chars=20_000)
