import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import styles from './ModelPicker.module.css';

// Module-level cache: provider name → models array.
// Shared across every ModelPicker instance so switching tabs and
// switching pages doesn't re-fetch lists we've already seen.
const _modelsCache = new Map();
// In-flight fetches per provider — dedupes concurrent requests.
const _inFlight = new Map();
// Mounted pickers subscribe to invalidations so refreshing one open picker
// also updates another open picker showing the same provider.
const _cacheListeners = new Set();

async function _fetchModels(provider) {
    if (_modelsCache.has(provider)) return _modelsCache.get(provider);
    if (_inFlight.has(provider)) return _inFlight.get(provider);
    const p = fetch(`/api/models?provider=${encodeURIComponent(provider)}`)
        .then((r) => r.json().then((data) => ({ ok: r.ok, status: r.status, data })))
        .then(({ ok, data }) => {
            if (!ok) throw new Error(data?.message || data?.error || 'Failed to load models');
            const models = data.models || [];
            _modelsCache.set(provider, models);
            _inFlight.delete(provider);
            return models;
        })
        .catch((err) => {
            _inFlight.delete(provider);
            throw err;
        });
    _inFlight.set(provider, p);
    return p;
}

/** Drop a provider's cached model list (or all of them) so the next fetch re-queries. */
export function invalidateModelCache(provider) {
    if (provider) _modelsCache.delete(provider);
    else _modelsCache.clear();
    _cacheListeners.forEach((listener) => listener(provider || null));
}

function _formatCtx(tokens) {
    if (tokens == null) return null;
    if (tokens >= 1_000_000) return `${Math.round(tokens / 1_000_000 * 10) / 10}M`;
    if (tokens >= 1_000) return `${Math.round(tokens / 1_000)}K`;
    return String(tokens);
}

function _formatDollars(perMillion) {
    if (Number.isInteger(perMillion)) return `$${perMillion}`;
    if (perMillion < 0.01) return '<$0.01';
    return `$${perMillion.toFixed(2)}`;
}

function _formatPrice(model) {
    const { input_price: input, output_price: output } = model;
    if (input == null || output == null) return null;
    if (input === 0 && output === 0) return 'free';
    return `${_formatDollars(input)} / ${_formatDollars(output)}`;
}

/**
 * Provider-aware model picker.
 *
 * Closed state: a select-styled trigger showing `provider / model-name`
 * (or "Choose a model…" when nothing's set).
 *
 * Open state: a popover anchored to the trigger, with a provider tab bar
 * across the top (one tab per configured provider; hidden when there's
 * only one), a search box, and the active provider's model list.
 *
 * Props:
 *  - providers: array of { name, label? } — the configured providers (from
 *    GET /api/providers). Empty array → trigger is disabled.
 *  - selectedProvider: currently chosen provider name (or null/"" when unset).
 *  - selectedModel: currently chosen model name (or null/"" when unset).
 *  - onSelect: (provider, model) => void. Called when the user picks a row.
 *  - onModelResolved: optional (provider, model, ModelInfo|null) callback. When
 *    supplied, the selected model is resolved even while the picker is closed.
 *  - placeholder: trigger text when nothing is selected. Default "Choose a model…".
 *  - capability: optional filter — "vision" hides models without supports_images.
 *  - inline: portal the popover to ``document.body`` with fixed positioning
 *    anchored to the trigger. Use this when an ancestor (modal, card with
 *    overflow:hidden) would otherwise clip the absolutely-positioned popover.
 *    Visually overlays surrounding content instead of pushing it down.
 */
export default function ModelPicker({
    providers,
    selectedProvider,
    selectedModel,
    onSelect,
    onModelResolved,
    placeholder = 'Choose a model…',
    capability,
    defaultOpen = false,
    inline = false,
}) {
    const provs = providers || [];
    const showTabs = provs.length > 1;

    // Saved profiles may reference a removed provider. Browsing must fall back
    // to a configured one without silently changing the parent's saved choice.
    const preferredTab = provs.some((p) => p.name === selectedProvider)
        ? selectedProvider : provs[0]?.name || '';
    const [open, setOpen] = useState(defaultOpen);
    const [browsingTab, setActiveTab] = useState(preferredTab);
    // Derive this during render, including while open, so a removed provider
    // cannot remain active until a later effect or a close/reopen cycle.
    const activeTab = provs.some((p) => p.name === browsingTab) ? browsingTab : preferredTab;
    const [query, setQuery] = useState('');
    const [modelResult, setModelResult] = useState(() => ({
        provider: preferredTab, models: _modelsCache.get(preferredTab) || [],
    }));
    const models = modelResult.provider === activeTab ? modelResult.models : [];
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [cacheRevision, setCacheRevision] = useState(0);

    const wrapperRef = useRef(null);
    const triggerRef = useRef(null);
    const popoverRef = useRef(null);
    const searchRef = useRef(null);

    // Position of the portaled popover in viewport coordinates. Recomputed
    // from the trigger's rect on open and on every scroll/resize.
    const [popoverPos, setPopoverPos] = useState(null);

    const updatePopoverPos = useCallback(() => {
        if (!inline || !triggerRef.current) return;
        const rect = triggerRef.current.getBoundingClientRect();
        // Prefer opening below, but flip above when a trigger near the bottom
        // has more useful space there. A fixed-position popover cannot be
        // scrolled into view with its trigger, so it must fit the viewport on
        // its own (including at increased browser zoom).
        const margin = 8;
        const spaceBelow = window.innerHeight - rect.bottom - margin;
        const spaceAbove = rect.top - margin;
        const placement = spaceBelow < 120 && spaceAbove > spaceBelow ? 'above' : 'below';
        const available = placement === 'above' ? spaceAbove : spaceBelow;
        const maxHeight = Math.min(400, Math.max(120, available));
        setPopoverPos({
            left: rect.left,
            width: rect.width,
            maxHeight,
            placement,
            // Overlap the shared border by one pixel so trigger and popover
            // read as one control in either direction.
            anchor: placement === 'above'
                ? window.innerHeight - rect.top - 1
                : rect.bottom - 1,
        });
    }, [inline]);

    // Track the trigger's position whenever the popover is open in inline mode.
    // ``true`` capture phase on scroll catches every scrollable ancestor.
    useLayoutEffect(() => {
        if (!open || !inline) return;
        updatePopoverPos();
        window.addEventListener('resize', updatePopoverPos);
        window.addEventListener('scroll', updatePopoverPos, true);
        return () => {
            window.removeEventListener('resize', updatePopoverPos);
            window.removeEventListener('scroll', updatePopoverPos, true);
        };
    }, [open, inline, updatePopoverPos]);

    // Re-sync active tab when the parent's selection changes (e.g. a different
    // profile is loaded into ProfileBuilder).
    useEffect(() => {
        if (!open) setActiveTab(preferredTab);
    }, [preferredTab, open]);

    useEffect(() => { setQuery(''); }, [activeTab]);

    // Observe explicit cache invalidations. Closed pickers can wait until their
    // next open; open pickers should immediately re-query the provider they are
    // currently displaying.
    useEffect(() => {
        const onCacheInvalidated = (provider) => {
            if (!provider || provider === activeTab) {
                setCacheRevision((revision) => revision + 1);
            }
        };
        _cacheListeners.add(onCacheInvalidated);
        return () => _cacheListeners.delete(onCacheInvalidated);
    }, [activeTab]);

    // Fetch models for the active tab whenever it changes, the popover opens,
    // or an explicit refresh invalidates the active provider.
    useEffect(() => {
        if (!open || !activeTab) return;
        const cached = _modelsCache.get(activeTab);
        if (cached) {
            setModelResult({ provider: activeTab, models: cached });
            setLoading(false);
            setError(null);
            return;
        }
        let cancelled = false;
        setLoading(true);
        setError(null);
        _fetchModels(activeTab)
            .then((m) => { if (!cancelled) { setModelResult({ provider: activeTab, models: m }); setLoading(false); } })
            .catch((err) => { if (!cancelled) { setError(err.message || 'error'); setLoading(false); } });
        return () => { cancelled = true; };
    }, [activeTab, cacheRevision, open]);

    // Editors need model capabilities before the user opens this picker. Load
    // the selected provider's cached model list in the background and resolve
    // the exact provider/model pair to its ModelInfo descriptor.
    useEffect(() => {
        if (!onModelResolved) return;
        if (!selectedProvider || !selectedModel) return;
        let cancelled = false;
        _fetchModels(selectedProvider)
            .then((list) => {
                if (!cancelled) {
                    const model = list.find((candidate) => candidate.name === selectedModel) || null;
                    if (model) onModelResolved(selectedProvider, selectedModel, model);
                }
            })
            .catch(() => {});
        return () => { cancelled = true; };
    }, [selectedProvider, selectedModel, onModelResolved, cacheRevision]);

    // Close on click-outside / escape. The portaled popover lives outside
    // wrapperRef, so we check both wrapperRef (trigger) and popoverRef
    // (popover) — a click in either is "inside".
    useEffect(() => {
        if (!open) return;
        const onDown = (e) => {
            if (wrapperRef.current?.contains(e.target)) return;
            if (popoverRef.current?.contains(e.target)) return;
            setOpen(false);
        };
        const onKey = (e) => { if (e.key === 'Escape') setOpen(false); };
        document.addEventListener('mousedown', onDown);
        document.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('mousedown', onDown);
            document.removeEventListener('keydown', onKey);
        };
    }, [open]);

    // Focus the search input on open.
    useEffect(() => {
        if (open && searchRef.current) searchRef.current.focus();
    }, [open]);

    // Filter the active tab's models by query + optional capability.
    const filtered = useMemo(() => {
        let list = models;
        if (capability === 'vision') list = list.filter((m) => m.supports_images);
        if (query) {
            const q = query.toLowerCase();
            list = list.filter((m) => m.name.toLowerCase().includes(q));
        }
        return list;
    }, [models, query, capability]);

    const handleOpenToggle = useCallback(() => {
        if (!provs.length) return;
        setOpen((v) => {
            if (!v) {
                // Re-pin to the selected provider every time we open.
                setActiveTab(preferredTab);
                setQuery('');
            }
            return !v;
        });
    }, [provs, preferredTab]);

    const handlePick = useCallback((model) => {
        // Pass through the full ModelInfo so parents can read context_window,
        // parameter_size, capabilities, etc. without re-fetching.
        onSelect?.(activeTab, model.name, model);
        onModelResolved?.(activeTab, model.name, model);
        setOpen(false);
    }, [onSelect, onModelResolved, activeTab]);

    const handleRefresh = useCallback(() => {
        if (!activeTab || loading) return;
        invalidateModelCache(activeTab);
    }, [activeTab, loading]);

    const triggerLabel = (() => {
        if (selectedModel) return null; // structured render below
        if (!provs.length) return 'No providers configured';
        return placeholder;
    })();

    const popoverStyle = inline && popoverPos ? {
        position: 'fixed',
        left: `${popoverPos.left}px`,
        width: `${popoverPos.width}px`,
        maxHeight: `${popoverPos.maxHeight}px`,
        ...(popoverPos.placement === 'above'
            ? { top: 'auto', bottom: `${popoverPos.anchor}px` }
            : { top: `${popoverPos.anchor}px` }),
    } : undefined;

    const popoverNode = open && provs.length > 0 ? (
        <dialog
            open
            ref={popoverRef}
            className={`${styles.popover} ${inline ? styles.popoverInline : ''} ${popoverPos?.placement === 'above' ? styles.popoverAbove : ''}`}
            aria-label="Models"
            data-testid="model-picker-popover"
            style={popoverStyle}
        >
            {showTabs && (
                <div className={styles.tabs} role="tablist">
                    {provs.map((p) => (
                        <button
                            key={p.name}
                            type="button"
                            role="tab"
                            aria-selected={activeTab === p.name}
                            className={`${styles.tab} ${activeTab === p.name ? styles.tabActive : ''}`}
                            onClick={() => { setActiveTab(p.name); setQuery(''); }}
                            data-testid={`model-picker-tab-${p.name}`}
                        >
                            {p.label || p.name}
                        </button>
                    ))}
                </div>
            )}

            <div className={styles.search}>
                <input
                    ref={searchRef}
                    type="text"
                    className={styles.searchInput}
                    placeholder={`Search ${activeTab} models…`}
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                />
                <button
                    type="button"
                    className={styles.refreshButton}
                    onClick={handleRefresh}
                    disabled={loading || !activeTab}
                    aria-label={`Refresh ${activeTab} models`}
                    title={`Refresh models from ${activeTab}`}
                    data-testid="model-picker-refresh"
                >
                    <i className={`bi bi-arrow-clockwise ${loading ? styles.refreshIconLoading : ''}`} />
                </button>
            </div>

            <div className={styles.list}>
                {loading && <div className={styles.empty}>Loading…</div>}
                {error && !loading && (
                    <div className={styles.empty}>Couldn't load models — {error}</div>
                )}
                {!loading && !error && filtered.length === 0 && (
                    <div className={styles.empty}>
                        {query ? `No matches for "${query}"` : 'No models available'}
                    </div>
                )}
                {!loading && !error && filtered.map((m) => {
                    const ctx = _formatCtx(m.context_window);
                    const price = _formatPrice(m);
                    const isSelected = m.name === selectedModel && activeTab === selectedProvider;
                    return (
                        <button
                            key={m.name}
                            type="button"
                            className={`${styles.item} ${isSelected ? styles.itemSelected : ''}`}
                            onClick={() => handlePick(m)}
                            data-testid="model-item"
                            data-model-name={m.name}
                        >
                            <span className={styles.itemName}>{m.display_name || m.name}</span>
                            <span className={styles.badges}>
                                {m.supports_thinking && <span className={styles.capBadge}>think</span>}
                                {m.supports_images && <span className={styles.capBadge}>vision</span>}
                                {m.wire_api && <span className={styles.badge}>{m.wire_api}</span>}
                                {ctx && <span className={styles.badge}>{ctx}</span>}
                                {m.parameter_size && <span className={styles.badge}>{m.parameter_size}</span>}
                                {price && <span className={styles.badge} title="Input / output price per million tokens">{price}</span>}
                            </span>
                        </button>
                    );
                })}
            </div>
        </dialog>
    ) : null;

    return (
        <div className={styles.wrapper} ref={wrapperRef} data-testid="model-picker">
            <button
                ref={triggerRef}
                type="button"
                className={`${styles.trigger} ${open ? styles.triggerOpen : ''} ${selectedModel ? '' : styles.triggerEmpty} ${inline ? styles.triggerInline : ''} ${popoverPos?.placement === 'above' ? styles.triggerOpenAbove : ''}`}
                onClick={handleOpenToggle}
                disabled={!provs.length}
                aria-haspopup="dialog"
                aria-expanded={open}
                data-testid="model-picker-trigger"
                data-selected-provider={selectedProvider || ''}
                data-selected-model={selectedModel || ''}
            >
                {selectedModel ? (
                    <>
                        {selectedProvider && (
                            <>
                                <span className={styles.triggerProv}>{selectedProvider}</span>
                                <span className={styles.triggerSep}>/</span>
                            </>
                        )}
                        <span className={styles.triggerModel}>{selectedModel}</span>
                    </>
                ) : (
                    <span className={styles.triggerPlaceholder}>{triggerLabel}</span>
                )}
                <span className={styles.triggerCaret} aria-hidden="true">▾</span>
            </button>

            {inline
                ? popoverNode && createPortal(popoverNode, document.body)
                : popoverNode}
        </div>
    );
}
