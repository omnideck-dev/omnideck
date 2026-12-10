# Repository guide

Before you finish, run `just check` and the tests for what you changed. `just --list` shows every command.

## Rule files

`.importlinter`, `ruff.toml`, `tests/ruff.toml`, `mypy.ini` and `tests/architecture/` hold the rules that `just check` enforces.

- Never edit them without asking the user first.
- Never change a rule, an override or an ignore list to make a check pass.
- When a check fails, fix the code. If you cannot, stop and ask the user.

## Packages

`just check` enforces these.

- A package imports only packages in lower rows of the layers list in `.importlinter`. Imports never form a loop.
- A leading `_` means internal. On a file or folder, internal to its package. On a function, class or constant, internal to its file. On a method or attribute, internal to its class and subclasses.
- Every Python file and folder inside a package starts with `_`. `__init__.py` and `__main__.py` are the exceptions.
- Every package has `__all__` in `__init__.py`. It lists the public names. None of them starts with `_`.
- `__init__.py` holds only imports and `__all__`.
- Code outside a package uses only the names in its `__all__`. Tests too.
- If another file imports a name, that name has no `_`.

These have no check:

- `__all__` is the package's public interface, even if the app does not use every name today.
- Never add a name, parameter or hook only for tests.
- A public type that a public function takes or returns may be exported, even if only tests use it.
- A single file does not need `__all__`. Do not add one.
- Never reach another package's private files through text names, `sys.modules` or `vars()`.

## Passing things in

Code gets its settings, folders and services from its caller. It never looks them up itself. Then a test can pass in its own without patching anything.

Bad. The browser looks up its own settings:

```python
class Browser:
    async def new_tab(self) -> Tab:
        limit = load_config().tools.browser.max_open_tabs
```

Good. Whoever creates the browser passes the settings in:

```python
class Browser:
    def __init__(self, config: BrowserToolsConfig) -> None:
        self._config = config

    async def new_tab(self) -> Tab:
        limit = self._config.max_open_tabs
```

## Tests

- Tests patch only the operating system and outside libraries. A check enforces this.
- Pass fakes in through arguments. Never replace a method on one of our objects, such as `store.load = fake`.
- Test private code by calling the package's public functions.
- If that is too hard, and the private code does a whole job by itself, make it public. Give it a clear name and add it to `__all__`.
- Tests never check log messages, such as `assert "goal saved" in caplog.text`. Check the result instead, such as the value a function returns or the file it saves.
- Never change app code just to make a test pass.

## Code

- When new code replaces old code, delete the old code in the same change.
- Fix a type error by giving values their real types. Never add `# type: ignore` or `cast()`. Ruff and a check enforce this.
- Never use `Any` as a whole parameter or return type. Use the library's real type, or `object` and an `isinstance` check. Ruff enforces this.
- Catch only the errors that can happen. Never add `# noqa: BLE001` or `contextlib.suppress(Exception)`. Only the files listed for BLE001 in `ruff.toml` may catch every error. Ask the user before adding a file to that list. Ruff and a check enforce this.
- Log with `logger.info("saved %s", name)`, never an f-string. Ruff checks this.
- Never add code comments, in Python or in the web UI. Delete a comment your change makes wrong.
- Do not add docstrings that describe code.
- Some functions are tools the AI agent can call. The model reads the tool's docstring to learn how to use it. Each tool docstring needs one line saying what the tool does, and an `Args:` section with one line per parameter. `just tool-docs` checks this.

## UI

- Before a UI change, read `docs/design/design_language.md` and reuse the patterns in `docs/design/design_language.html`.
