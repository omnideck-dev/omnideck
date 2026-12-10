---
target: app
type: fixed
area: setup
---

Adding a provider with an API key that fails its connection check no longer
saves the key. Trying again with a corrected key now works in setup and in
Settings instead of failing with "integration already exists".
