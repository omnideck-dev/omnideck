from collections import Counter
from collections.abc import Iterable
import io
import json
import re
import subprocess
import tokenize

from tests.architecture.source_files import ROOT, UI, main_python_sources, main_ui_sources, python_files, ui_files

TOOL_COMMENT = re.compile(r"#\s*(!|noqa|type:|ruff:|mypy:|pyright:|pragma:|fmt:)")
UI_TOOL_COMMENT = re.compile(
    r"\s*(eslint-disable|eslint-enable|eslint\s|globals?\s|@ts-|/\s*<reference|@vite-ignore|@vitest-environment"
    r"|prettier-ignore|stylelint-disable|stylelint-enable|[@#]__PURE__)"
)
CSS_PART = re.compile(r"""/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""", re.DOTALL)
PARSE_SCRIPT = """
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
const { parse } = createRequire(process.argv[1] + '/package.json')('@babel/parser');
const plugins = (name) => name.endsWith('.ts') ? ['typescript']
    : name.endsWith('.tsx') ? ['typescript', 'jsx'] : ['jsx'];
const sources = JSON.parse(readFileSync(0, 'utf8'));
const comments = sources.map(([name, source]) => parse(source, { sourceType: 'module', plugins: plugins(name) })
    .comments.map((comment) => [comment.loc.start.line, comment.value]));
process.stdout.write(JSON.stringify(comments));
"""


def _comments(source: str) -> list[tuple[int, str]]:
    return [
        (token.start[0], token.string.lstrip("# "))
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and not TOOL_COMMENT.match(token.string)
    ]


def _comment_lines(first_line: int, body: str) -> list[tuple[int, str]]:
    if UI_TOOL_COMMENT.match(body):
        return []
    lines = ((first_line + offset, text.strip().lstrip("*").strip()) for offset, text in enumerate(body.split("\n")))
    return [(line, text) for line, text in lines if text]


def _css_comments(source: str) -> list[tuple[int, str]]:
    return [
        comment
        for part in CSS_PART.finditer(source)
        if part.group().startswith("/*")
        for comment in _comment_lines(source.count("\n", 0, part.start()) + 1, part.group()[2:-2])
    ]


def _ui_comments(sources: dict[str, str]) -> dict[str, list[tuple[int, str]]]:
    scripts = [(name, source) for name, source in sources.items() if not name.endswith(".css")]
    found = subprocess.run(
        ["just", "_node", "offline", str(UI), "ro", "node", "--input-type=module", "-e", PARSE_SCRIPT, "/work"],
        cwd=ROOT, input=json.dumps(scripts), capture_output=True, text=True, check=True,
    ).stdout
    comments = {
        name: [line for first, body in parsed for line in _comment_lines(first, body)]
        for (name, _), parsed in zip(scripts, json.loads(found), strict=True)
    }
    return comments | {name: _css_comments(source) for name, source in sources.items() if name.endswith(".css")}


def _new_comments(found: dict[str, list[tuple[int, str]]], on_main: Iterable[str]) -> list[str]:
    left = Counter(on_main)
    problems = []
    for name, comments in found.items():
        for line, text in comments:
            left[text] -= 1
            if left[text] < 0:
                problems.append(f"{name}:{line}: {text}")
    return problems


def test_no_new_comments():
    on_main = (text for source in main_python_sources().values() for _, text in _comments(source))
    found = {str(path.relative_to(ROOT)): _comments(path.read_text()) for path in python_files()}
    problems = _new_comments(found, on_main)
    assert problems == [], "Delete these new or changed comments:\n" + "\n".join(problems)


def test_no_new_ui_comments():
    on_main = (text for comments in _ui_comments(main_ui_sources()).values() for _, text in comments)
    found = _ui_comments({str(path.relative_to(ROOT)): path.read_text() for path in ui_files()})
    problems = _new_comments(found, on_main)
    assert problems == [], "Delete these new or changed comments:\n" + "\n".join(problems)
