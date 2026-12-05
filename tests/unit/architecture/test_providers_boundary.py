"""Keep the provider library independent of the agent core and the app.

The provider catalog reads app settings, so it is the one part of the
package that may use the app. The types and format APIs may not, and they
may not use the catalog.
"""

import ast
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / "providers" / "catalog"
# The only first-party package the library may use is the tool schema leaf.
BLOCKED = {
    p.stem if p.is_file() else p.name
    for p in ROOT.iterdir()
    if (p.is_file() and p.suffix == ".py") or (p.is_dir() and (p / "__init__.py").exists())
} - {"providers", "tool_schemas"} | {"providers.catalog"}


def _blocked(module: str) -> bool:
    return any(module == name or module.startswith(f"{name}.") for name in BLOCKED)


def test_provider_library_imports_do_not_cross_into_other_first_party_packages():
    violations = []
    for path in (ROOT / "providers").rglob("*.py"):
        if CATALOG in path.parents:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            modules = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            elif isinstance(node, ast.ImportFrom) and node.level > 0:
                package = path.parent
                for _ in range(node.level - 1):
                    package = package.parent
                target = package / (node.module or "").replace(".", "/")
                if target == CATALOG or CATALOG in target.parents:
                    modules = ["providers.catalog"]
            for module in modules:
                if _blocked(module):
                    violations.append(f"{path.relative_to(ROOT)}:{node.lineno}: {module}")
    assert violations == []


def test_provider_library_imports_with_other_packages_blocked():
    # A fresh interpreter catches indirect imports hidden behind package exports.
    code = r"""
import importlib
import importlib.abc
import pkgutil
import sys

blocked = set(sys.argv[1:])
class Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == name or fullname.startswith(name + ".") for name in blocked):
            raise ImportError("providers attempted a first-party import: " + fullname)
sys.meta_path.insert(0, Blocker())

import providers
import providers.apis
for module in pkgutil.walk_packages(providers.__path__, "providers."):
    if module.name != "providers.catalog" and not module.name.startswith("providers.catalog."):
        importlib.import_module(module.name)
"""
    result = subprocess.run(
        [sys.executable, "-c", code, *sorted(BLOCKED)], cwd=ROOT, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_importing_provider_types_loads_no_provider_sdk():
    # Callers that only need the shared types should not pay for the SDKs.
    code = "import sys, providers; print(sorted(m for m in ('anthropic', 'openai', 'ollama') if m in sys.modules))"
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"
