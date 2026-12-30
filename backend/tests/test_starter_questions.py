"""
The questions the chat offers under its greeting are ones it is measured on.

They are the frontend's words and the eval set is the backend's, so nothing
else would notice one being reworded without the other. A question nobody
measures is a poor one to hand every visitor first.
"""
import json
import re
from pathlib import Path

from tests.evals.run_eval import QUESTIONS_PATH

COPY = Path(__file__).parents[2] / "frontend" / "src" / "lib" / "copy.ts"


def test_every_starter_is_in_the_eval_set():
    listed = re.search(r"function starterQuestions\(.*?return \[(.*?)\];", COPY.read_text(), re.S)
    assert listed is not None
    starters = [text.replace("${", "{") for text in re.findall(r"`([^`]+)`", listed[1])]
    measured = {question["question"] for question in json.loads(QUESTIONS_PATH.read_text())["questions"]}

    assert starters
    assert set(starters) <= measured
