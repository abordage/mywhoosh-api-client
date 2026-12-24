from pathlib import Path

import pytest

from mywhoosh_api_client import ActivityPage


def _example() -> str:
    text = (Path(__file__).parents[1] / "docs" / "testing.md").read_text(encoding="utf-8")
    blocks: list[str] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("```python"):
            current = []
            continue
        if current is not None and line.startswith("```"):
            blocks.append("\n".join(current))
            current = None
            continue
        if current is not None:
            current.append(line)
    return next(block for block in blocks if "list_activities" in block)


def test_testing_example_lists_one_activity(capsys: pytest.CaptureFixture[str]) -> None:
    namespace: dict[str, object] = {}
    exec(compile(_example(), "docs/testing.md", "exec"), namespace)  # noqa: S102
    captured = capsys.readouterr()
    assert captured.out == "activity-1 Morning ride\n"
    page = namespace.get("page")
    assert isinstance(page, ActivityPage)
    assert page.activities[0].id == "activity-1"
