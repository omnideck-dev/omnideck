import ast

from tests.architecture.source_files import ROOT, init_file, packages, public_names, tree, where


def test_every_package_has_all():
    problems = [
        str(init_file(package).relative_to(ROOT)) for package in sorted(packages()) if public_names(package) is None
    ]
    assert problems == [], (
        "Every package and sub-package lists its public names in a literal `__all__` in `__init__.py`. "
        "Add one to:\n" + "\n".join(problems)
    )


def test_init_files_hold_only_imports_and_all():
    problems = []
    for package in sorted(packages()):
        for index, node in enumerate(tree(init_file(package)).body):
            docstring = index == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            lists_all = isinstance(node, ast.Assign) and [
                target.id for target in node.targets if isinstance(target, ast.Name)
            ] == ["__all__"]
            if not (docstring or lists_all or isinstance(node, (ast.Import, ast.ImportFrom))):
                problems.append(where(init_file(package), node))
    assert problems == [], (
        "An `__init__.py` holds only imports and `__all__`. Move this code into a private module "
        "and import it from there:\n" + "\n".join(problems)
    )
