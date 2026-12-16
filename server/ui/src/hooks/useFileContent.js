import { useState, useMemo, useEffect, useCallback, useSyncExternalStore } from 'react';
import { hasPreviewToggle, isAudioFile, isImageFile, isPdfFile } from '../utils/fileTypes.js';
import { containerFileUrl } from '../utils/containerFileUrl.js';
import * as fileWatch from '../utils/fileWatchStore.js';
import copyToClipboard from '../utils/copyToClipboard.js';
import { base64Bytes, bytesDownload, triggerDownload } from '../utils/downloads.js';

// How often to re-check a disk-backed file for changes while its preview is open.
const POLL_INTERVAL_MS = 4000;

function _decodeText(b64) {
    return new TextDecoder().decode(base64Bytes(b64));
}

// Append a cache-busting marker so the browser refetches an updated file
// rather than serving the stale bytes it already has for this URL.
function _bust(url, nonce) {
    if (!nonce || !url) return url;
    return `${url}${url.includes('?') ? '&' : '?'}v=${nonce}`;
}

export default function useFileContent(item) {
    const { filename, content_type, content, path } = item || {};
    const fileUrl = path ? containerFileUrl(path) : null;

    const [fetchedText, setFetchedText] = useState(null);
    const [draft, setDraft] = useState(null);
    const [saving, setSaving] = useState(false);
    const [saveError, setSaveError] = useState(null);
    const [viewMode, setViewMode] = useState(() =>
        hasPreviewToggle(content_type, filename) ? 'preview' : 'source'
    );

    // Shared across every preview of this file. Inline base64 content has no
    // disk backing, so there's nothing to watch and no key to share.
    const watchKey = !content && path ? path : null;
    const stale = useSyncExternalStore(
        useCallback((cb) => fileWatch.subscribe(watchKey, cb), [watchKey]),
        useCallback(() => fileWatch.getSnapshot(watchKey).stale, [watchKey]),
    );
    const version = useSyncExternalStore(
        useCallback((cb) => fileWatch.subscribe(watchKey, cb), [watchKey]),
        useCallback(() => fileWatch.getSnapshot(watchKey).version, [watchKey]),
    );

    const itemKey = path || content;
    useEffect(() => {
        setFetchedText(null);
        setViewMode(hasPreviewToggle(content_type, filename) ? 'preview' : 'source');
    }, [itemKey, content_type, filename]);

    const isImage = isImageFile(content_type, filename);
    const isPdf = isPdfFile(content_type, filename);
    const isAudio = isAudioFile(content_type, filename);
    const isBinary = isImage || isPdf || isAudio;
    // Fall back to the extension like every other type check, so a file
    // restored from its path alone (no content_type) still renders as HTML.
    const isHtml = content_type === 'text/html' || (!!filename && /\.html?$/i.test(filename));
    const isMarkdown =
        content_type === 'text/markdown' ||
        content_type === 'text/x-markdown' ||
        (!isHtml && filename && (filename.endsWith('.md') || filename.endsWith('.mdx')));
    const showToggle = isHtml || isMarkdown;

    const text = useMemo(() => {
        if (isBinary) return null;
        if (content) return _decodeText(content);
        return fetchedText;
    }, [content, fetchedText, isBinary]);

    // The source view is an edit view: `draft` is the editable buffer. It mirrors
    // the on-disk text until the user types, and re-syncs whenever the text
    // changes underneath it (file switch, external refresh, or a save reload).
    useEffect(() => {
        setDraft(text);
        setSaveError(null);
    }, [text]);

    // Save is offered only for real disk-backed files (a path with no inline
    // base64). Inline snapshots have nowhere to write back to.
    const canSave = !isBinary && !!path && !content;
    const isDirty = draft != null && draft !== text;

    const save = useCallback(async () => {
        if (!canSave || draft == null) return false;
        setSaving(true);
        setSaveError(null);
        try {
            const res = await fetch(fileUrl, {
                method: 'PUT',
                headers: { 'Content-Type': content_type || 'text/plain; charset=utf-8' },
                body: draft,
            });
            if (!res.ok) throw new Error(`Save failed: ${res.status}`);
            // Re-baseline the disk watcher and reload the just-written bytes as
            // the canonical text, so the dirty flag clears and our own write
            // doesn't trip the "changed on disk" prompt.
            if (watchKey) fileWatch.refresh(watchKey);
            else setFetchedText(draft);
            return true;
        } catch (err) {
            setSaveError(err.message);
            return false;
        } finally {
            setSaving(false);
        }
    }, [canSave, draft, fileUrl, content_type, watchKey]);

    useEffect(() => {
        if (isBinary || content || !path) return;
        let cancelled = false;
        fetch(_bust(fileUrl, version)).then(r => {
            if (!r.ok) throw new Error(`Failed to load ${path}: ${r.status}`);
            return r.text();
        }).then(t => {
            if (!cancelled) setFetchedText(t);
        }).catch(err => {
            if (!cancelled) setFetchedText(`Error loading file: ${err.message}`);
        });
        return () => { cancelled = true; };
    }, [content, path, fileUrl, isBinary, version]);

    // Watch the disk-backed file for changes, independent of how it's rendered.
    // The stale flag lives in the shared store so every preview of this file
    // sees it. Idles while the tab is hidden; tears down on unmount/file switch.
    const refresh = useCallback(() => {
        if (watchKey) fileWatch.refresh(watchKey);
    }, [watchKey]);

    useEffect(() => {
        if (!watchKey) return;
        let cancelled = false;
        let baseline = null;

        const probe = async () => {
            // no-store: the backend sends no Cache-Control, so without this the
            // browser serves a cached validator and the change goes unseen until
            // its heuristic freshness window expires.
            const r = await fetch(containerFileUrl(watchKey), { method: 'HEAD', cache: 'no-store' });
            return r.headers.get('ETag') || r.headers.get('Last-Modified');
        };

        probe().then(v => { if (!cancelled) baseline = v; }).catch(() => {});

        const check = async () => {
            if (document.hidden || baseline == null) return;
            try {
                const v = await probe();
                if (!cancelled && v && v !== baseline) fileWatch.markStale(watchKey);
            } catch { /* transient network blip — retry next tick */ }
        };
        const timer = setInterval(check, POLL_INTERVAL_MS);
        // Catch up immediately when the user returns to the tab.
        const onVisible = () => { if (!document.hidden) check(); };
        document.addEventListener('visibilitychange', onVisible);

        return () => {
            cancelled = true;
            clearInterval(timer);
            document.removeEventListener('visibilitychange', onVisible);
        };
        // Re-baseline after a refresh bumps the shared version.
    }, [watchKey, version]);

    // Blob URL for HTML iframe preview
    const iframeSrc = useMemo(() => {
        if (isHtml && path) return _bust(fileUrl, version);
        if (isHtml && text) {
            const blob = new Blob([text], { type: 'text/html' });
            return URL.createObjectURL(blob);
        }
        return null;
    }, [isHtml, path, fileUrl, text, version]);

    // Blob/path URL for PDF preview
    const pdfSrc = useMemo(() => {
        if (!isPdf) return null;
        if (path) return _bust(fileUrl, version);
        if (content) {
            const blob = new Blob([base64Bytes(content)], { type: 'application/pdf' });
            return URL.createObjectURL(blob);
        }
        return null;
    }, [isPdf, path, fileUrl, content, version]);

    // Path URL for image preview (inline base64 content takes precedence).
    const imageSrc = useMemo(() => {
        if (!isImage || content || !path) return null;
        return _bust(fileUrl, version);
    }, [isImage, content, path, fileUrl, version]);

    const audioSrc = useMemo(() => {
        if (!isAudio) return null;
        if (path) return _bust(fileUrl, version);
        if (content) {
            const blob = new Blob([base64Bytes(content)], { type: content_type || 'audio/mpeg' });
            return URL.createObjectURL(blob);
        }
        return null;
    }, [isAudio, path, fileUrl, content, content_type, version]);

    useEffect(() => {
        return () => {
            if (iframeSrc && iframeSrc.startsWith('blob:')) URL.revokeObjectURL(iframeSrc);
            if (pdfSrc && pdfSrc.startsWith('blob:')) URL.revokeObjectURL(pdfSrc);
            if (audioSrc && audioSrc.startsWith('blob:')) URL.revokeObjectURL(audioSrc);
        };
    }, [iframeSrc, pdfSrc, audioSrc]);

    const canCopy = !isBinary && !!text;

    const handleCopy = useCallback(async () => {
        if (!text) return false;
        return copyToClipboard(text);
    }, [text]);

    const handleDownload = useCallback(() => {
        // Prefer the same-origin file route even when its text is already in
        // memory. Native webviews can stream that response directly to their
        // download manager; turning it back into a blob is less portable. A
        // regular browser keeps its existing text-blob behavior.
        const nativeHost = typeof window !== 'undefined' && !!window.omnideckHost;
        if (path && nativeHost) {
            triggerDownload(fileUrl, filename || 'file');
        } else if (text) {
            bytesDownload(text, content_type || 'text/plain', filename || 'file');
        } else if (path) {
            triggerDownload(fileUrl, filename || 'file');
        } else if (content) {
            bytesDownload(base64Bytes(content), content_type, filename || 'file');
        }
    }, [text, content, content_type, path, fileUrl, filename]);

    return {
        text,
        draft,
        setDraft,
        isDirty,
        canSave,
        save,
        saving,
        saveError,
        viewMode,
        setViewMode,
        isHtml,
        isMarkdown,
        showToggle,
        isImageFile: isImage,
        isPdf,
        pdfSrc,
        isAudio,
        audioSrc,
        iframeSrc,
        imageSrc,
        handleDownload,
        handleCopy,
        canCopy,
        stale,
        refresh,
    };
}
