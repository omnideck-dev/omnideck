from tests.architecture.source_files import ROOT, is_app, python_files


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
