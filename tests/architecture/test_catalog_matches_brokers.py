import ast
from importlib.util import find_spec
from pathlib import Path

import pytest

from integration_catalog import CatalogEntry, enabled_integrations, model_provider_catalog

SET_BY_SUPERVISOR = frozenset({"BROKER_SOCKET", "OPERATION_GRANTS", "INTEGRATION_ID"})
CATALOG: dict[str, CatalogEntry] = {
    **enabled_integrations(test_integrations=True, external_url="https://omnideck.test"),
    **model_provider_catalog(),
}


def _module(entry: CatalogEntry) -> str:
    python, flag, module = entry.driver.command
    assert (python, flag) == ("python", "-m"), f"{entry.slug} must start its broker with `python -m <module>`"
    return module


def _main_file(entry: CatalogEntry) -> Path:
    spec = find_spec(f"{_module(entry)}.__main__")
    assert spec is not None and spec.origin is not None, f"{entry.slug} names a broker module that does not exist"
    return Path(spec.origin)


def _names(node: ast.expr, constants: dict[str, ast.expr]) -> list[str]:
    if isinstance(node, ast.Name):
        return _names(constants[node.id], constants)
    if isinstance(node, ast.Tuple):
        return [name for item in node.elts for name in _names(item, constants)]
    assert isinstance(node, ast.Constant) and isinstance(node.value, str), ast.dump(node)
    return [node.value]


def _env_names(entry: CatalogEntry) -> tuple[frozenset[str], frozenset[str]]:
    tree = ast.parse(_main_file(entry).read_text())
    constants = {
        target.id: statement.value
        for statement in tree.body if isinstance(statement, ast.Assign)
        for target in statement.targets if isinstance(target, ast.Name)
    }
    required: set[str] = set()
    optional: set[str] = set()
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
            continue
        if call.func.id == "env_required":
            required.update(_names(call.args[0], constants))
        elif call.func.id == "capture_connection_fields":
            required.update(_names(call.args[0], constants))
            if len(call.args) > 1:
                optional.update(_names(call.args[1], constants))
    return frozenset(required), frozenset(optional)


def _provided(entry: CatalogEntry) -> frozenset[str]:
    return frozenset({
        *entry.driver.env_injection.values(),
        *(binding.env_var for binding in entry.driver.host_paths),
        *entry.driver_config,
    })


@pytest.mark.parametrize("slug", sorted(CATALOG))
def test_every_catalog_broker_module_exists(slug: str) -> None:
    assert _main_file(CATALOG[slug]).is_file()


@pytest.mark.parametrize("slug", sorted(CATALOG))
def test_each_driver_sets_only_env_names_its_broker_reads(slug: str) -> None:
    required, optional = _env_names(CATALOG[slug])
    unread = sorted(_provided(CATALOG[slug]) - required - optional)
    assert unread == [], f"{slug} sets env names its broker never reads: {unread}"


@pytest.mark.parametrize("slug", sorted(CATALOG))
def test_each_broker_gets_every_env_name_it_requires(slug: str) -> None:
    required, _ = _env_names(CATALOG[slug])
    missing = sorted(required - _provided(CATALOG[slug]) - SET_BY_SUPERVISOR)
    assert missing == [], f"{slug} broker requires env names nothing sets: {missing}"
