from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def _example() -> str:
    text = (Path(__file__).parents[1] / "docs" / "cache.md").read_text(encoding="utf-8")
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
    return next(block for block in blocks if "class AppCache" in block)


def test_app_cache_example_honors_max_age() -> None:
    namespace: dict[str, Any] = {}
    exec(compile(_example(), "docs/cache.md", "exec"), namespace)  # noqa: S102
    cache = namespace["AppCache"]()
    cache.save("routes", b"catalog")
    assert cache.load("routes", max_age=timedelta(days=1)) == b"catalog"
    saved_at, content = cache._entries["routes"]
    cache._entries["routes"] = (datetime.now(UTC) - timedelta(days=2), content)
    assert saved_at.tzinfo is not None
    assert cache.load("routes", max_age=timedelta(days=1)) is None
    cache.save("fit:one", b"fit")
    cache._entries["fit:one"] = (datetime.now(UTC) - timedelta(days=2), b"fit")
    assert cache.load("fit:one", max_age=None) == b"fit"
