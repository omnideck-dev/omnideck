import ast

from tests.architecture.source_files import ROOT, app_imports, is_app, python_files, tree, where


def test_files_and_folders_in_a_package_start_with_underscore():
    problems = set()
    for path in python_files():
        if not is_app(path) or not (path.parent / "__init__.py").exists():
            continue
        parts = path.relative_to(ROOT).parts
        for index, part in enumerate(parts[1:], start=1):
            if part.startswith("_"):
                continue
            problems.add("/".join(parts[: index + 1]) + ("/" if index < len(parts) - 1 else ""))
            break
    assert sorted(problems) == [], (
        "Everything inside a package except `__init__.py` and `__main__.py` is private, so its name "
        "starts with `_`. Rename these and export what callers need from the package's `__init__.py`:\n"
        + "\n".join(sorted(problems))
    )


def _is_private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def test_underscore_names_are_used_only_in_their_own_file():
    problems = {
        f"{where(path, node)}: {name}"
        for path, node, _target, name, _alias in app_imports()
        if name is not None and _is_private(name)
    }
    for path in filter(is_app, python_files()):
        for node in tree(path).body:
            if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "__all__":
                names = ast.literal_eval(node.value)
                problems |= {f"{where(path, node)}: {name}" for name in names if _is_private(name)}
    assert sorted(problems) == [], (
        "A name that starts with `_` is used only in its own file. Remove the `_` from a name another "
        "file imports, and from a name in `__all__`:\n" + "\n".join(sorted(problems))
    )
