from collections import Counter
import io
import re
import subprocess
import tarfile
import tokenize

from tests.architecture.source_files import ROOT, python_files

TOOL_COMMENT = re.compile(r"#\s*(!|noqa|type:|ruff:|mypy:|pyright:|pragma:|fmt:)")


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def _comments(source: str) -> list[tuple[int, str]]:
    return [
        (token.start[0], token.string.lstrip("# "))
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and not TOOL_COMMENT.match(token.string)
    ]


def _comments_on_main() -> Counter[str]:
    base = _git("merge-base", "origin/main", "HEAD").decode().strip()
    archive = tarfile.open(fileobj=io.BytesIO(_git("archive", base)))
    files = [archive.extractfile(member) for member in archive if member.name.endswith(".py") and member.isfile()]
    return Counter(text for file in files if file for _, text in _comments(file.read().decode()))


def test_no_new_comments():
    left = _comments_on_main()
    problems = []
    for path in python_files():
        for line, text in _comments(path.read_text()):
            left[text] -= 1
            if left[text] < 0:
                problems.append(f"{path.relative_to(ROOT)}:{line}: {text}")
    assert problems == [], "Delete these new or changed comments:\n" + "\n".join(problems)
