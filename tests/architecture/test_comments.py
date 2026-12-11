from collections import Counter
import io
import re
import tokenize

from tests.architecture.source_files import ROOT, main_python_sources, python_files

TOOL_COMMENT = re.compile(r"#\s*(!|noqa|type:|ruff:|mypy:|pyright:|pragma:|fmt:)")


def _comments(source: str) -> list[tuple[int, str]]:
    return [
        (token.start[0], token.string.lstrip("# "))
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and not TOOL_COMMENT.match(token.string)
    ]


def _comments_on_main() -> Counter[str]:
    return Counter(text for source in main_python_sources().values() for _, text in _comments(source))


def test_no_new_comments():
    left = _comments_on_main()
    problems = []
    for path in python_files():
        for line, text in _comments(path.read_text()):
            left[text] -= 1
            if left[text] < 0:
                problems.append(f"{path.relative_to(ROOT)}:{line}: {text}")
    assert problems == [], "Delete these new or changed comments:\n" + "\n".join(problems)
