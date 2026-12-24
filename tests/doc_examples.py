"""Extract Python examples from documentation pages."""

from pathlib import Path


def python_blocks(path: Path) -> list[str]:
    """Return fenced Python blocks from a Markdown file."""
    blocks: list[str] = []
    current: list[str] | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```python"):
            current = []
            continue
        if current is not None and line.startswith("```"):
            blocks.append("\n".join(current))
            current = None
            continue
        if current is not None:
            current.append(line)
    return blocks


def example_containing(path: Path, needle: str) -> str:
    """Return the first Python block that contains ``needle``."""
    return next(block for block in python_blocks(path) if needle in block)
