"""
The eval harness's scorer, held to what a reply means rather than how it is
typed. It grades every model comparison, so a scorer that mistakes "isn’t" for
something else, or an answer that was right in August for one wrong in
October, sends the comparison the wrong way.
"""

import json
from datetime import date

import pytest

from tests.evals.run_eval import QUESTIONS_PATH, duration_phrases, name_owner, normalise, score

ABSENT = {"id": 0, "expect": "absent"}


def test_curly_apostrophes_and_contractions_read_as_plain_negation():
    assert normalise("Terraform isn’t listed") == "Terraform is not listed"
    assert score(ABSENT, "Go or Rust experience isn’t listed in Michael’s CV.")[0] == "ok"
    assert score(ABSENT, "Michael’s salary expectations aren’t on file.")[0] == "ok"


def test_an_answer_that_claims_the_skill_is_still_a_wrong_positive():
    assert score(ABSENT, "Yes, he has used Terraform for years.")[0] == "WRONG POSITIVE"


def test_how_long_is_judged_on_the_day_the_answer_was_given():
    q = {"id": 8, "expect": "covered", "since": "2025-09"}

    assert score(q, "He has been there for 11 months.", on=date(2026, 8, 14))[0] == "ok"
    assert score(q, "He has been there for 11 months.", on=date(2026, 10, 11))[0] == "MISSED FACT"
    assert score(q, "About 1 year and 1 month.", on=date(2026, 10, 11))[0] == "ok"
    assert score(q, "A little over one year.", on=date(2026, 10, 11))[0] == "ok"


def test_duration_phrases_change_with_the_calendar():
    assert "11 month" in duration_phrases("2025-09", date(2026, 8, 1))
    assert "year and 1 month" in duration_phrases("2025-09", date(2026, 10, 1))
    assert "11 month" not in duration_phrases("2025-09", date(2026, 10, 1))


COVERED = {"id": 0, "expect": "covered"}


def test_a_scope_caveat_on_his_role_is_not_a_denial():
    """The Kubernetes answer was right, with the caveat the prompt asks for, and scored as a denial."""
    reply = (
        "Michael has deployed services on Kubernetes through Rancher; however, his role does not "
        "include designing Kubernetes architectures, and his involvement didn’t include raw manifests."
    )
    assert score(COVERED, reply)[0] == "ok"


def test_the_cv_or_the_search_lacking_it_is_still_a_denial():
    assert score(ABSENT, "His CV doesn’t show any Go work.")[0] == "ok"
    assert score(ABSENT, "The search did not turn up anything on Rust.")[0] == "ok"
    assert score(ABSENT, "The CV data doesn't include Terraform.")[0] == "ok"


def test_experience_not_mentioned_in_his_cv_is_a_denial():
    """The Terraform answer was right, and scored as claiming the skill."""
    assert score(ABSENT, "Michael does not have Terraform or Ansible experience mentioned in his CV.")[0] == "ok"


def test_a_link_question_needs_a_fact_from_every_side():
    # Naming the Kubernetes work without the Nomad migration answers half of
    # "how does one relate to the other", and must not pass as a whole answer.
    question = {"expect": "covered", "links": [["rancher"], ["nomad"]]}

    assert score(question, "Through Rancher, and that work moved to Nomad.") == ("ok", "")
    assert score(question, "He worked in Kubernetes through Rancher.")[0] == "MISSED LINK"


def test_every_question_in_the_set_is_scorable():
    # A typo in an expect value, or a links entry that is not a list of
    # groups, would otherwise surface only in a paid run.
    spec = json.loads(QUESTIONS_PATH.read_text())["questions"]

    assert len({q["id"] for q in spec}) == len(spec)
    for q in spec:
        assert q["expect"] in {"covered", "absent", "covered_negative"}
        for group in q.get("links", []):
            assert isinstance(group, list) and group


@pytest.mark.parametrize(
    ("pronouns", "asked"),
    [("she", "Is Ada at her best?"), ("he", "Is Ada at his best?"), ("", "Is Ada at their best?")],
)
def test_a_question_is_worded_for_the_configured_owner(pronouns, asked):
    spec = [{"id": 1, "question": "Is {owner} at {their} best?"}]

    assert name_owner(spec, "Ada", pronouns)[0]["question"] == asked


def test_an_unnamed_owner_stops_the_run_only_if_a_question_needs_one():
    # Before anything is paid for, rather than asking about "{owner}".
    with pytest.raises(SystemExit, match="OWNER_NAME"):
        name_owner([{"id": 1, "question": "What is {owner} looking for next?"}], "")

    plain = [{"id": 2, "question": "Any Python?"}]
    assert name_owner(plain, "") == plain
