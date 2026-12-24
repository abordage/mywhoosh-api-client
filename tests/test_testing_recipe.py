from pathlib import Path

import pytest
from doc_examples import example_containing

from mywhoosh_api_client import ActivityPage


def test_testing_example_lists_one_activity(capsys: pytest.CaptureFixture[str]) -> None:
    path = Path(__file__).parents[1] / "docs" / "testing.md"
    namespace: dict[str, object] = {}
    exec(compile(example_containing(path, "list_activities"), "docs/testing.md", "exec"), namespace)  # noqa: S102
    captured = capsys.readouterr()
    assert captured.out == "activity-1 Morning ride\n"
    page = namespace.get("page")
    assert isinstance(page, ActivityPage)
    assert page.activities[0].id == "activity-1"
