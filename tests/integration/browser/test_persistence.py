import asyncio
import json
from urllib.parse import urlparse

from aiohttp import web

from browser import BrowserHost
from browser import BrowserProfileStore
from settings import BrowserToolsConfig


class _Session:
    """A browser that closes its own host when it closes."""

    def __init__(self, host, browser):
        self.host = host
        self.browser = browser

    def __getattr__(self, name):
        return getattr(self.browser, name)

    async def close(self):
        try:
            await self.browser.close()
        finally:
            await self.host.close()


async def _start(*, config, headless, storage_state=None):
    host = await BrowserHost.start(config=config, headless=headless)
    return _Session(host, await host.create_session(storage_state=storage_state))


async def _open(browser, url):
    tab = await browser.new_tab()
    result = await browser.navigate(url, tab=tab)
    return tab, result.navigation_response


async def _wait_for(tab, expression):
    for _ in range(200):
        if await tab.evaluate(expression):
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"Timed out waiting for {expression}")


_READY = "document.body.dataset.ready === 'true'"
_REPORTED = "document.body.textContent.startsWith('{')"

_SEED_PAGE = """<!doctype html>
<html><body>seed<script>
const value = new URLSearchParams(location.search).get('value');
document.cookie = `visible=${value}; path=/; SameSite=Lax`;
localStorage.setItem('profile-value', value);
const request = indexedDB.open('profile-db', 1);
request.onupgradeneeded = () => request.result.createObjectStore('values');
request.onsuccess = () => {
  const tx = request.result.transaction('values', 'readwrite');
  tx.objectStore('values').put(value, 'saved');
  tx.oncomplete = () => document.body.dataset.ready = 'true';
};
</script></body></html>"""

_REPORT_PAGE = """<!doctype html>
<html><body><script>
const request = indexedDB.open('profile-db');
request.onsuccess = () => {
  const tx = request.result.transaction('values');
  const read = tx.objectStore('values').get('saved');
  read.onsuccess = () => {
    document.body.textContent = JSON.stringify({
      local: localStorage.getItem('profile-value'),
      indexed: read.result,
    });
  };
};
</script></body></html>"""


async def test_explicit_snapshot_survives_chromium_restart_and_ignores_unsaved_changes(
    aiohttp_server,
    tmp_path,
):
    async def seed(_request):
        response = web.Response(text=_SEED_PAGE, content_type="text/html")
        response.set_cookie("http_only", _request.query["value"], httponly=True)
        return response

    async def report(request):
        response = web.Response(text=_REPORT_PAGE, content_type="text/html")
        response.headers["X-Seen-Cookies"] = json.dumps(dict(request.cookies))
        return response

    app = web.Application()
    app.router.add_get("/seed", seed)
    app.router.add_get("/report", report)
    server = await aiohttp_server(app)
    base = str(server.make_url("/")).rstrip("/")

    store = BrowserProfileStore(tmp_path / "profiles")
    store.ensure_default()

    browser = await _start(config=BrowserToolsConfig(), headless=True)
    page, _ = await _open(browser, f"{base}/seed?value=alpha")
    await _wait_for(page, _READY)
    store.save_state("default", await browser.capture_storage_state())

    # Change every storage surface but do not explicitly save again.
    await browser.navigate(f"{base}/seed?value=beta", tab=page)
    await _wait_for(page, _READY)
    await browser.close()

    restored = await _start(
        config=BrowserToolsConfig(),
        storage_state=store.load_state("default"),
        headless=True,
    )
    restored_page, response = await _open(restored, f"{base}/report")
    assert response is not None
    await _wait_for(restored_page, _REPORTED)
    browser_values = json.loads(await restored_page.evaluate("document.body.textContent"))
    seen_cookies = json.loads((await response.all_headers())["x-seen-cookies"])

    assert browser_values == {"local": "alpha", "indexed": "alpha"}
    assert seen_cookies["http_only"] == "alpha"
    assert seen_cookies["visible"] == "alpha"
    await restored.close()


async def test_saved_profiles_restore_into_isolated_browser_contexts(
    aiohttp_server,
    tmp_path,
):
    """Two saved profiles preserve distinct state on every storage surface."""

    async def seed(request):
        response = web.Response(text=_SEED_PAGE, content_type="text/html")
        response.set_cookie("http_only", request.query["value"], httponly=True)
        return response

    async def report(request):
        response = web.Response(text=_REPORT_PAGE, content_type="text/html")
        response.headers["X-Seen-Cookies"] = json.dumps(dict(request.cookies))
        return response

    app = web.Application()
    app.router.add_get("/seed", seed)
    app.router.add_get("/report", report)
    server = await aiohttp_server(app)
    base = str(server.make_url("/")).rstrip("/")
    store = BrowserProfileStore(tmp_path / "profiles")
    store.ensure_default()

    profile_ids = {}
    for value in ("alpha", "beta"):
        source = await _start(config=BrowserToolsConfig(), headless=True)
        page, _ = await _open(source, f"{base}/seed?value={value}")
        await _wait_for(page, _READY)
        profile = store.create(
            name=value.title(),
            icon="bi-globe2",
            storage_state=await source.capture_storage_state(),
        )
        profile_ids[value] = profile.id
        await source.close()

    restored = {
        value: await _start(
        config=BrowserToolsConfig(),
            storage_state=store.load_state(profile_id),
            headless=True,
        )
        for value, profile_id in profile_ids.items()
    }
    try:
        for value, browser in restored.items():
            page, response = await _open(browser, f"{base}/report")
            assert response is not None
            await _wait_for(page, _REPORTED)
            browser_values = json.loads(await page.evaluate("document.body.textContent"))
            seen_cookies = json.loads((await response.all_headers())["x-seen-cookies"])

            assert browser_values == {"local": value, "indexed": value}
            assert seen_cookies["http_only"] == value
            assert seen_cookies["visible"] == value
    finally:
        for browser in restored.values():
            await browser.close()


async def test_removing_one_domain_and_clearing_state_survive_chromium_restart(
    aiohttp_server,
    tmp_path,
):
    async def seed(request):
        response = web.Response(text=_SEED_PAGE, content_type="text/html")
        response.set_cookie("http_only", request.query["value"], httponly=True)
        return response

    app = web.Application()
    app.router.add_get("/seed", seed)
    server = await aiohttp_server(app)
    numeric_base = str(server.make_url("/")).rstrip("/")
    named_base = f"http://localhost:{server.port}"
    removed_domain = urlparse(numeric_base).hostname
    kept_domain = urlparse(named_base).hostname
    assert removed_domain and kept_domain and removed_domain != kept_domain

    source = await _start(config=BrowserToolsConfig(), headless=True)
    page = await source.new_tab()
    for base, value in ((numeric_base, "remove"), (named_base, "keep")):
        await source.navigate(f"{base}/seed?value={value}", tab=page)
        await _wait_for(page, _READY)

    store = BrowserProfileStore(tmp_path / "profiles")
    profile = store.create(
        name="Two sites",
        icon="bi-globe2",
        storage_state=await source.capture_storage_state(),
    )
    await source.close()

    store.remove_domains(profile.id, [removed_domain])
    restored = await _start(config=BrowserToolsConfig(), storage_state=store.load_state(profile.id), headless=True)
    remaining = await restored.capture_storage_state()
    await restored.close()

    assert {cookie["domain"].lstrip(".") for cookie in remaining["cookies"]} == {kept_domain}
    assert {urlparse(origin["origin"]).hostname for origin in remaining["origins"]} == {kept_domain}

    store.clear_state(profile.id)
    empty = await _start(config=BrowserToolsConfig(), storage_state=store.load_state(profile.id), headless=True)
    assert await empty.capture_storage_state() == {"cookies": [], "origins": []}
    await empty.close()


async def test_invalid_indexeddb_keys_do_not_block_profile_login(aiohttp_server):
    async def report(request):
        response = web.Response(text="<html><body>restored</body></html>", content_type="text/html")
        response.headers["X-Seen-Cookies"] = json.dumps(dict(request.cookies))
        return response

    app = web.Application()
    app.router.add_get("/report", report)
    server = await aiohttp_server(app)
    base = str(server.make_url("/")).rstrip("/")
    state = {
        "cookies": [
            {
                "name": "session",
                "value": "signed-in",
                "domain": urlparse(base).hostname,
                "path": "/",
                "expires": -1,
                "httpOnly": True,
                "secure": False,
                "sameSite": "Lax",
            }
        ],
        "origins": [
            {
                "origin": base,
                "localStorage": [{"name": "profile-value", "value": "saved"}],
                "indexedDB": [
                    {
                        "name": "cache",
                        "version": 1,
                        "stores": [
                            {
                                "name": "records",
                                "keyPath": "id",
                                "autoIncrement": False,
                                "indexes": [],
                                "records": [
                                    {
                                        "valueEncoded": {
                                            "o": [
                                                {"k": "id", "v": {"o": [], "id": 2}},
                                                {"k": "payload", "v": "broken cache"},
                                            ],
                                            "id": 1,
                                        }
                                    },
                                    {"value": {"id": "good", "payload": "retained"}},
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    original = json.dumps(state)
    browser = await _start(config=BrowserToolsConfig(), storage_state=state, headless=True)
    try:
        page, response = await _open(browser, f"{base}/report")
        seen_cookies = json.loads((await response.all_headers())["x-seen-cookies"])
        assert seen_cookies["session"] == "signed-in"
        assert await page.evaluate("localStorage.getItem('profile-value')") == "saved"
        assert "session=" not in await page.evaluate("document.cookie")
        restored = await browser.capture_storage_state()
        database = restored["origins"][0]["indexedDB"][0]
        assert database["stores"][0]["records"] == [{"value": {"id": "good", "payload": "retained"}}]
    finally:
        await browser.close()
    assert json.dumps(state) == original
    assert len(state["origins"][0]["indexedDB"][0]["stores"][0]["records"]) == 2


async def test_binary_indexeddb_keys_and_values_survive_profile_export(aiohttp_server, tmp_path):
    async def report(request):
        response = web.Response(text="<html><body>binary profile</body></html>", content_type="text/html")
        response.headers["X-Seen-Cookies"] = json.dumps(dict(request.cookies))
        return response

    async def seed(_request):
        response = web.Response(text="<html><body>binary profile</body></html>", content_type="text/html")
        response.set_cookie("session", "saved", httponly=True)
        return response

    app = web.Application()
    app.router.add_get("/", report)
    app.router.add_get("/seed", seed)
    server = await aiohttp_server(app)
    base = str(server.make_url("/"))
    store = BrowserProfileStore(tmp_path / "profiles")

    source = await _start(config=BrowserToolsConfig(), headless=True)
    try:
        page, _ = await _open(source, f"{base}seed")
        await page.evaluate("""async () => {
            localStorage.setItem('profile-value', 'saved');
            const db = await new Promise((resolve, reject) => {
                const request = indexedDB.open('binary-db', 1);
                request.onupgradeneeded = () => {
                    request.result.createObjectStore('inline', {keyPath: 'id'});
                    request.result.createObjectStore('out-of-line');
                    request.result.createObjectStore('compound', {keyPath: ['id', 'version']});
                };
                request.onsuccess = () => resolve(request.result);
                request.onerror = () => reject(request.error);
            });
            await new Promise((resolve, reject) => {
                const tx = db.transaction([...db.objectStoreNames], 'readwrite');
                const buffer = bytes => new Uint8Array(bytes).buffer;
                tx.objectStore('inline').add({
                    id: buffer([0, 1, 255]),
                    payload: buffer([5, 0, 254]),
                    nested: {empty: new ArrayBuffer(0), typed: new Uint8Array([8, 9])},
                });
                tx.objectStore('out-of-line').add(buffer([7, 6, 5]), buffer([2, 3]));
                tx.objectStore('compound').add({id: buffer([4, 5]), version: 1, payload: buffer([9, 8])});
                tx.oncomplete = resolve;
                tx.onerror = () => reject(tx.error);
            });
            db.close();
        }""")
        profile = store.create(name="Binary keys", icon="bi-globe2", storage_state=await source.capture_storage_state())
    finally:
        await source.close()

    # Reopen from the saved JSON after stopping the original Chromium process.
    restored = await _start(config=BrowserToolsConfig(), storage_state=store.load_state(profile.id), headless=True)
    try:
        page, response = await _open(restored, base)
        assert json.loads((await response.all_headers())["x-seen-cookies"])["session"] == "saved"
        assert await page.evaluate("localStorage.getItem('profile-value')") == "saved"
        actual = await page.evaluate("""async () => {
            const request = indexedDB.open('binary-db');
            const db = await new Promise((resolve, reject) => {
                request.onsuccess = () => resolve(request.result);
                request.onerror = () => reject(request.error);
            });
            const read = (name, key) => new Promise((resolve, reject) => {
                const request = db.transaction(name).objectStore(name).get(key);
                request.onsuccess = () => resolve(request.result);
                request.onerror = () => reject(request.error);
            });
            const buffer = bytes => new Uint8Array(bytes).buffer;
            const inline = await read('inline', buffer([0, 1, 255]));
            const outOfLine = await read('out-of-line', buffer([2, 3]));
            const compound = await read('compound', [buffer([4, 5]), 1]);
            const bytes = value => value instanceof ArrayBuffer ? [...new Uint8Array(value)] : null;
            const result = {
                inlineKey: bytes(inline?.id),
                inlinePayload: bytes(inline?.payload),
                emptyBuffer: bytes(inline?.nested.empty),
                typedArray: inline?.nested.typed instanceof Uint8Array ? [...inline.nested.typed] : null,
                outOfLinePayload: bytes(outOfLine),
                compoundKey: bytes(compound?.id),
                compoundPayload: bytes(compound?.payload),
            };
            db.close();
            return result;
        }""")
        assert actual == {
            "inlineKey": [0, 1, 255],
            "inlinePayload": [5, 0, 254],
            "emptyBuffer": [],
            "typedArray": [8, 9],
            "outOfLinePayload": [7, 6, 5],
            "compoundKey": [4, 5],
            "compoundPayload": [9, 8],
        }
    finally:
        await restored.close()
