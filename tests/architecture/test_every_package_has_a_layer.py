from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parents[2]
NOT_APP_CODE = {"tests", "scripts"}
SINGLE_FILE_MODULES = {"logging_config", "main"}
ADD_PACKAGE = (
    "Add each package to `root_packages` and to one row of the layers contract under "
    "[tool.importlinter] in pyproject.toml. Put it in a row above every package it imports "
    "and below every package that imports it. Packages in the same row cannot import each other."
)


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def _layered_packages() -> list[str]:
    contracts = _pyproject()["tool"]["importlinter"]["contracts"]
    layers = next(contract for contract in contracts if contract["type"] == "layers")["layers"]
    return [name.strip() for row in layers for name in re.split(r"[|:]", row)]


def _packages_on_disk() -> set[str]:
    return {
        path.name
        for path in ROOT.iterdir()
        if path.is_dir() and (path / "__init__.py").exists() and path.name not in NOT_APP_CODE
    }


def test_every_package_is_in_one_layer():
    layered = _layered_packages()
    missing = sorted(_packages_on_disk() - set(layered))
    assert missing == [], f"Packages with no layer: {missing}. {ADD_PACKAGE}"
    gone = sorted(set(layered) - _packages_on_disk())
    assert gone == [], f"The layers contract names packages that do not exist: {gone}. Remove them from pyproject.toml."
    repeated = sorted({name for name in layered if layered.count(name) > 1})
    assert repeated == [], f"Packages listed in more than one layer row: {repeated}. Keep each in exactly one row."


def test_import_linter_reads_every_layered_package():
    root_packages = set(_pyproject()["tool"]["importlinter"]["root_packages"])
    layered = set(_layered_packages())
    assert sorted(layered - root_packages) == [], (
        f"Layered packages missing from `root_packages`: {sorted(layered - root_packages)}. {ADD_PACKAGE}"
    )
    assert sorted(root_packages - layered) == [], (
        f"`root_packages` entries with no layer row: {sorted(root_packages - layered)}. {ADD_PACKAGE}"
    )


def test_layers_contract_ignores_no_imports():
    contracts = _pyproject()["tool"]["importlinter"]["contracts"]
    ignored = [contract["name"] for contract in contracts if contract.get("ignore_imports")]
    assert ignored == [], (
        f"Contracts with `ignore_imports`: {ignored}. Fix the import instead of ignoring it."
    )


def test_every_package_is_installed():
    included = set(_pyproject()["tool"]["setuptools"]["packages"]["find"]["include"])
    expected = {f"{name}*" for name in _packages_on_disk()}
    assert sorted(expected - included) == [], (
        f"Packages missing from [tool.setuptools.packages.find] include in pyproject.toml: "
        f"{sorted(expected - included)}. Processes started with `python -m` cannot find them otherwise."
    )
    assert sorted(included - expected) == [], (
        f"Include entries for packages that do not exist: {sorted(included - expected)}. Remove them."
    )


def test_no_new_single_file_modules_at_the_top_level():
    modules = {path.stem for path in ROOT.glob("*.py")}
    assert sorted(modules - SINGLE_FILE_MODULES) == [], (
        f"New top-level modules: {sorted(modules - SINGLE_FILE_MODULES)}. Put the code in a package "
        f"and give that package a layer. {ADD_PACKAGE}"
    )
    assert sorted(SINGLE_FILE_MODULES - modules) == [], (
        f"Top-level modules that no longer exist: {sorted(SINGLE_FILE_MODULES - modules)}. "
        "Remove them from SINGLE_FILE_MODULES."
    )
