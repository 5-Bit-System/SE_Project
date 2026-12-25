"""Every phrase the suggestion chat tells students to type must be read by the server's own rules."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.recommendation import chat_interpreter

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = """
import {scopeMessage} from './app/static/recommendation-chat-model.mjs';
process.stdout.write(JSON.stringify(['vi', 'en'].flatMap(lang => scopeMessage(lang).items.map(item => item.text))));
"""
COURSE = SimpleNamespace(code="MAT3507", name="Học máy", name_en="Machine learning")
CATALOG = SimpleNamespace(courses=[COURSE], program=None, vocabulary=None)
# A phrase that goes with a course name is read with one.
WITH_NAME = {
    "vì sao không có": "vì sao không có Học máy",
    "why is … not there": "why is Machine learning not there",
}
EXPECTED = ["swap", "add", "drop", "lighter", "credits", "why", "why", "roadmap"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_sample_phrases_are_understood_without_the_model():
    output = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT],
        cwd=ROOT, capture_output=True, check=True, encoding="utf-8",
    ).stdout
    phrases = [phrase for text in json.loads(output) for phrase in re.findall("“([^”]+)”", text)]
    kinds = []
    for phrase in phrases:
        action = chat_interpreter.read_by_rules(
            CATALOG, WITH_NAME.get(phrase, phrase), list_codes=[COURSE.code], question=None)
        assert action, phrase
        kinds.append(action["type"])
    assert kinds == EXPECTED * 2
