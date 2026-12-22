import { renderHook, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import useFileContent from '../useFileContent.js';
import { _reset as resetFileWatch } from '../../utils/fileWatchStore.js';

async function renderFile(useValue, ms = 0) {
    let view;
    await act(async () => {
        view = renderHook(useValue);
        await vi.advanceTimersByTimeAsync(ms);
    });
    return view.result;
}

function makeResponse({ etag, body = '' }) {
    return {
        ok: true,
        text: async () => body,
        headers: { get: (h) => (h.toLowerCase() === 'etag' ? etag : null) },
    };
}

let currentEtag;

beforeEach(() => {
    vi.useFakeTimers();
    currentEtag = 'v1';
    global.fetch = vi.fn((url, opts) => {
        const isHead = opts && opts.method === 'HEAD';
        return Promise.resolve(
            makeResponse({ etag: currentEtag, body: isHead ? '' : `body@${currentEtag}` }),
        );
    });
});

afterEach(() => {
    delete window.omnideckHost;
    vi.useRealTimers();
    vi.restoreAllMocks();
    resetFileWatch();
});

const textItem = {
    filename: 'analysis.md',
    content_type: 'text/markdown',
    path: '/home/user/analysis.md',
};

describe('useFileContent disk-change watcher', () => {
    it('downloads a disk-backed artifact through its native-streamable path', async () => {
        window.omnideckHost = Object.freeze({});
        const anchor = document.createElement('a');
        anchor.click = vi.fn();
        vi.spyOn(document, 'createElement').mockReturnValue(anchor);
        const result = await renderFile(() => useFileContent(textItem));

        act(() => result.current.handleDownload());

        expect(anchor.href).toContain(textItem.path);
        expect(anchor.download).toBe(textItem.filename);
        expect(anchor.click).toHaveBeenCalledTimes(1);
    });

    it('flags stale when the file changes on disk', async () => {
        const result = await renderFile(() => useFileContent(textItem)); // seed baseline + initial text fetch
        expect(result.current.stale).toBe(false);

        currentEtag = 'v2'; // someone rewrote the file
        await act(async () => {
            await vi.advanceTimersByTimeAsync(4000); // next poll tick detects it
        });
        expect(result.current.stale).toBe(true);

        // The probe must bypass the browser cache, or it reads a stale validator.
        const headOpts = global.fetch.mock.calls
            .filter(([, opts]) => opts && opts.method === 'HEAD')
            .map(([, opts]) => opts);
        expect(headOpts.length).toBeGreaterThan(0);
        expect(headOpts.every((o) => o.cache === 'no-store')).toBe(true);
    });

    it('refresh clears the flag and refetches with a cache-busting marker', async () => {
        const result = await renderFile(() => useFileContent(textItem));
        currentEtag = 'v2';
        await act(async () => {
            await vi.advanceTimersByTimeAsync(4000);
        });
        expect(result.current.stale).toBe(true);

        await act(async () => {
            result.current.refresh();
            await vi.advanceTimersByTimeAsync(0);
        });
        expect(result.current.stale).toBe(false);

        // The refetch must dodge the browser cache for the updated bytes.
        const getUrls = global.fetch.mock.calls
            .filter(([, opts]) => !opts || opts.method !== 'HEAD')
            .map(([url]) => url);
        expect(getUrls.some((u) => u.includes('v=1'))).toBe(true);
    });

    it('shares stale and refresh across previews of the same file', async () => {
        // Mirrors multiple mounted views of the same artifact.
        const result = await renderFile(() => ({ a: useFileContent(textItem), b: useFileContent(textItem) }));
        currentEtag = 'v2';
        await act(async () => {
            await vi.advanceTimersByTimeAsync(4000);
        });
        expect(result.current.a.stale).toBe(true);
        expect(result.current.b.stale).toBe(true);

        // Refreshing through one view must clear the other.
        await act(async () => {
            result.current.a.refresh();
            await vi.advanceTimersByTimeAsync(0);
        });
        expect(result.current.a.stale).toBe(false);
        expect(result.current.b.stale).toBe(false);
    });

    it('tracks the edit buffer and saves it back with a PUT', async () => {
        const result = await renderFile(() => useFileContent(textItem)); // seed baseline + load text
        expect(result.current.text).toBe('body@v1');
        expect(result.current.draft).toBe('body@v1');
        expect(result.current.isDirty).toBe(false);
        expect(result.current.canSave).toBe(true);

        // Editing the buffer flips the dirty flag without touching disk.
        act(() => result.current.setDraft('edited body'));
        expect(result.current.isDirty).toBe(true);

        // The rewrite lands on disk, so a save reload should read it back.
        currentEtag = 'v2';
        global.fetch.mockImplementation((url, opts) => {
            if (opts && opts.method === 'PUT') return Promise.resolve({ ok: true });
            const isHead = opts && opts.method === 'HEAD';
            return Promise.resolve(
                makeResponse({ etag: currentEtag, body: isHead ? '' : 'edited body' }),
            );
        });

        await act(async () => {
            await result.current.save();
            await vi.advanceTimersByTimeAsync(0); // let the reload settle
        });

        const putCalls = global.fetch.mock.calls.filter(([, o]) => o && o.method === 'PUT');
        expect(putCalls.length).toBe(1);
        expect(putCalls[0][0]).toBe(textItem.path);
        expect(putCalls[0][1].body).toBe('edited body');
        expect(result.current.text).toBe('edited body');
        expect(result.current.isDirty).toBe(false);
    });

    it('does not offer save for inline (base64) content with no path', async () => {
        const inlineItem = {
            filename: 'note.txt',
            content_type: 'text/plain',
            content: btoa('inline body'),
        };
        const result = await renderFile(() => useFileContent(inlineItem));
        expect(result.current.canSave).toBe(false);
        expect(result.current.draft).toBe('inline body');
    });

    it('does not watch inline (base64) content with no disk path', async () => {
        const inlineItem = {
            filename: 'note.txt',
            content_type: 'text/plain',
            content: btoa('inline body'),
        };
        const result = await renderFile(() => useFileContent(inlineItem), 8000);
        expect(result.current.stale).toBe(false);
        expect(global.fetch).not.toHaveBeenCalled();
    });
});

it.each(['Invoice #123', 'Questions?', 'budget%20final', 'Café report'])(
    'uses the exact filename for loading, watching, saving and downloading %s',
    async (stem) => {
        const item = { ...textItem, filename: `${stem}.md`, path: `/home/omnideck/${stem}.md` };
        const expectedUrl = `/home/omnideck/${encodeURIComponent(item.filename)}`;
        const result = await renderFile(() => useFileContent(item));
        expect(global.fetch).toHaveBeenCalledWith(expectedUrl);
        expect(global.fetch).toHaveBeenCalledWith(expectedUrl, { method: 'HEAD', cache: 'no-store' });
        act(() => result.current.setDraft('updated'));
        await act(async () => { await result.current.save(); });
        expect(global.fetch).toHaveBeenCalledWith(expectedUrl, expect.objectContaining({ method: 'PUT' }));
        expect(global.fetch).toHaveBeenCalledWith(`${expectedUrl}?v=1`);

        window.omnideckHost = {};
        const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function () {
            expect(this.getAttribute('href')).toBe(expectedUrl);
        });
        act(() => result.current.handleDownload());
        expect(click).toHaveBeenCalledOnce();
    },
);

it.each([
    ['image/png', 'png', 'imageSrc'],
    ['application/pdf', 'pdf', 'pdfSrc'],
    ['text/html', 'html', 'iframeSrc'],
])('preserves special characters in %s preview URLs', async (content_type, ext, source) => {
    const item = { filename: `report #1.${ext}`, content_type, path: `/home/omnideck/report #1.${ext}` };
    const result = await renderFile(() => useFileContent(item));
    expect(result.current[source]).toBe(`/home/omnideck/report%20%231.${ext}`);
});
