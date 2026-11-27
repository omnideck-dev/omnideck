# Setup Readiness Gate

Some subsystems (like scheduled goals and routines) need user-driven setup to complete
before they can do real work.  The setup module provides a readiness gate
that lets these subsystems wait without knowing what "setup" actually
involves.

## How it works

The aiohttp app (`server/_aiohttp_app.py`) owns all the wiring. The gate is
an `asyncio.Event` stored as `app["ready"]`, and the app itself registers
the startup hooks that create it and the per-subsystem background tasks
that wait on it. Subsystem packages (`tasks/`, etc.) stay ignorant of the
ready signal.

### Startup flow

Before either service starts, container bootstrap runs the unified data migration
plan as root, restores file ownership, then launches the broker and app under
their respective users. See [Data Migrations](migrations.md).

During `app.on_startup` (before the server begins accepting requests):

```
1. _configure_routines configures runtime services against migrated state
2. _init_ready_signal creates app["ready"] and checks setup.is_ready(settings)
   - If True:  app["ready"] is set immediately
   - If False: app["ready"] stays unset
3. _start_deferred_subsystems waits for app["ready"], then starts
   the shared Scheduler with goal and routine work sources
```

Then the server begins accepting requests. If `ready` wasn't set, the
background tasks block:

```
4. User completes the setup wizard in the browser
5. Settings handler calls setup.mark_ready(app, settings)
6. app["ready"] fires, waiting tasks proceed
```

If the setup wizard was already completed in a previous session,
step 2 sets the event immediately and subsystems start without waiting.

### Adding a new deferred subsystem

Add a startup hook in `server/_aiohttp_app.py` that spawns a background
task and waits on `app["ready"]` before initializing the subsystem, plus
a cleanup hook that cancels the init task. See `_start_deferred_subsystems` /
`_stop_deferred_subsystems` in `server/_aiohttp_app.py` for the reference
implementation.

## The setup module

The `setup` package re-exports two functions:

- **`is_ready(settings) -> bool`** — Returns True if all prerequisites are met.
  Today this checks `setup_complete` in settings.  To add a new
  prerequisite, add another check here.

- **`mark_ready(app, settings)`** — Called when a prerequisite is fulfilled (e.g.
  the settings handler detects `setup_complete` just flipped to True).
  Re-checks `is_ready(settings)` before firing the event, so the signal only
  fires when *all* prerequisites are satisfied.

Both are defined in `server/_setup/_gate.py` and re-exported from
`server/_setup/__init__.py`.

## Adding a new prerequisite

1. Add a check in `is_ready()` (in `server/_setup/_gate.py`):

   ```python
   def is_ready(settings: SettingsReader) -> bool:
       if not settings.load().get("setup_complete"):
           return False
       if not _model_is_available():  # new check
           return False
       return True
   ```

2. Call `setup.mark_ready(app, settings)` from wherever that prerequisite gets
   fulfilled.  The `mark_ready` function is safe to call multiple times —
   it only fires the event when `is_ready()` returns True.

## Relationship to migrations

Migrations and setup are different things:

| | Migrations | Setup |
|---|---|---|
| **When** | Before server starts | After server is running |
| **Blocking** | Yes — app won't start | No — HTTP works, subsystems wait |
| **User interaction** | None | May require (e.g. setup wizard) |
| **Purpose** | Transform stored data | Ensure runtime prerequisites |

Both run at startup, but migrations are a hard gate on the entire app while
setup is a soft gate on optional subsystems.
