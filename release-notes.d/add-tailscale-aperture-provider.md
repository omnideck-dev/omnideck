---
target: app
type: added
area: providers
---

Tailscale Aperture can now be added as a provider using only its gateway URL.
It is experimental. Turn it on in Settings under Experimental, and it then
appears when you add a provider. omnideck finds the models your Tailscale
identity can use and the request format each one needs. A model served by
more than one upstream is listed once for each, so you choose which one
handles your requests.

An agent's model settings now show only what the chosen model accepts, and
omnideck sends only those values. Thinking is one menu with the levels the
model offers. Changing the model resets these settings to Auto. The Balanced,
Creative, Precise and Code presets are gone.

Vision, compaction and title generation each have their own model settings,
with Save and Discard. Temperature, Top K and Top P are no longer offered for
vision.

The model picker shows prices when the provider lists them. Its search now
finds models by the name you see, with the words in any order.

Closing Settings or Agents with unsaved changes now asks first.
