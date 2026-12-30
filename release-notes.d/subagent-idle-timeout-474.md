---
target: app
type: fixed
area: agents
---
A stalled sub-agent now returns an error to its parent after ten minutes without progress. The parent can continue, and active children can keep working. Adjust the timeout with `parallel.subagent_idle_timeout` in seconds.
