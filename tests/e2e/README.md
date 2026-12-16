# Agent execution E2E

Run against disposable application containers with the real server, agent
runner, agent core loop, tools, persistence, and scheduler. Each pytest worker
runs the fake model server in `tests/e2e/_fake_server.py` on the host. The setup
wizard connects it as the OpenAI-compatible provider, so the app talks to it over
the Chat Completions format like any real provider.

```sh
just e2e tests/e2e/ --browser-channel chrome
```

`just e2e` runs test files in parallel with pytest-xdist. Each worker gets its
own container, so it runs the setup wizard and keeps its state apart from the
other workers. All tests in one file run on the same worker. Containers take
free ports from 9100 up, so several runs can share a machine.

`E2E_IMAGE` selects an image; use `E2E_SKIP_BUILD=1` only when that image already
contains the source being tested.

Playwright artifacts go in `test-results/playwright/`, which pytest deletes at
session start. Never put manual-container state or persistent fixtures in that
directory. Keep manual state outside test output trees entirely.

## Fixture boundary

- Drive model behavior with `tests.e2e._protocol`: `say`, `bash`, `write_file`,
  `send_file`, `spawn`, `parallel`, and the provider failure/streaming controls.
- Use `model_script` when a model response needs thinking/content before its
  tool requests. Each step uses `ChatMessage` fields. Non-final steps must
  call tools so execution continues. Use it as a complete response sequence;
  it can also be the body of a `spawn` directive.
- Let actual execution produce tool results and all application events.
  Runtime E2E must not fulfill `/api/chat` with fabricated JSONL or write
  conversation event logs. Request observation and network interruption tests
  can intercept traffic while forwarding actual server responses.
- For resume scenarios, create the conversation with `run_turn` or
  `create_conversation` from `tests.e2e._runtime`, then resume it through the UI.
  Prepare titles/pins/folders through public metadata APIs. Delete fixtures
  through the API after the test.
- Trigger real compaction with a small-context temporary profile and configured
  FakeApi summarizer. Assert a compaction was produced before comparing
  its persisted statistics/summary with the UI. Assert structural behavior
  (agent identity, ordering, scope, continued execution) separately.

For example, this requests a real bash tool invocation between two model replies:

```python
chat.send(model_script(
    {"thinking": "Check the result", "content": "Starting",
     "tool_calls": [model_tool("run_bash_cmd", cmd="printf proof")]},
    {"content": "Finished"},
)).wait_streaming()
```

The fake controls model output; the runtime owns everything after that boundary.
These tests verify execution and UI behavior, not live model answer quality.

## Agent and skill editors

`pages/tool_selection.py` models the shared Add picker and selected rows used by
both editors. Use visible roles and labels for actions, and the selected-row ID
for saved identity.

Selection tests use real application APIs and the local test integration broker.
Failure tests intercept only the request being failed; retries and persistence
still use the real server. The MCP sign-in tests in `settings/test_mcp_integration.py`
use a local OAuth/MCP service in place of the external provider.
