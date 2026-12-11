import io
import re
import tokenize

from tests.architecture.source_files import ROOT, is_app, python_files

SILENCER = re.compile(r"#\s*(type:\s*ignore|mypy:|pyright:|(ruff:\s*)?noqa:[^#]*\b(ANN401|TID251)\b)")


def test_no_type_checker_silencers():
    problems = [
        f"{path.relative_to(ROOT)}:{token.start[0]}"
        for path in python_files()
        if is_app(path)
        for token in tokenize.generate_tokens(io.StringIO(path.read_text()).readline)
        if token.type == tokenize.COMMENT and SILENCER.match(token.string)
    ]
    assert problems == [], "Fix the type error instead of silencing it:\n" + "\n".join(problems)
