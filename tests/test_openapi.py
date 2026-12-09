import json

from src.studyspace.api import create_app
from src.studyspace.openapi import SPEC_PATH


def test_checked_in_openapi_matches_the_application():
    assert json.loads(SPEC_PATH.read_text(encoding="utf-8")) == create_app().openapi()
