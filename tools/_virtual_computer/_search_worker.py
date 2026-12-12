"""Isolated grep worker; stream bounded matches so timeouts retain progress."""

import json
import sys

from ._models import GrepMatch
from ._search_ops import search


def _emit(message: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def _emit_match(match: GrepMatch) -> None:
    _emit({"match": match.model_dump()})


def _emit_progress(searched: int) -> None:
    _emit({"progress": searched})


def main() -> None:
    """Run one search supplied on stdin and emit its completion metadata."""
    arguments = json.load(sys.stdin)
    result = search(**arguments, on_match=_emit_match, on_progress=_emit_progress)
    _emit({"result": result.model_dump(exclude={"matches"})})


if __name__ == "__main__":
    main()
