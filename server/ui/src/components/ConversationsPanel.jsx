import { useCallback, useMemo, useState } from 'react';
import { useConversationCatalog } from '../features/conversation/catalog/ConversationCatalog.jsx';
import useConversationListActions from '../features/conversation/catalog/useConversationListActions.js';
import StatusDot from './StatusDot.jsx';
import Spinner from './primitives/Spinner.jsx';
import IconButton from './primitives/IconButton.jsx';
import SearchInput from './primitives/SearchInput.jsx';
import SectionHeader from './ConversationSectionHeader.jsx';
import ArchivedSection from './ConversationArchivedSection.jsx';
import { ConversationMenu, FolderMenu, IconPicker } from './ConversationMenus.jsx';
import { InlineNameInput, RenameRow } from './ConversationInlineEditors.jsx';
import {
    MAX_FOLDER_NAME_LEN,
    DEFAULT_FOLDER_ICON,
    label,
    relativeAge,
    loadCollapsed,
    persistCollapsed,
    buildSections,
} from './conversationSections.js';
import styles from './ConversationsPanel.module.css';
import { useNeedsYou } from '../features/goals/conversationGoals.js';
import ConversationGoalStatus from '../features/goals/ConversationGoalStatus.jsx';

const NEEDS_YOU = 'needs-you';

function pointRect(event) {
    return {
        left: event.clientX,
        right: event.clientX,
        top: event.clientY,
        bottom: event.clientY,
    };
}

/**
 * Inline list of recent conversations for the sidebar: a search box over a
 * grouped, scrollable list. Conversations group into Pinned, custom folders,
 * and Today / Yesterday / Earlier date buckets — every group a collapsible
 * section. A per-row 3-dot menu pins, renames, files-into-a-folder, archives,
 * or deletes; folder headers open a menu to change icon, rename, or delete.
 * Searching drops the structure and shows a flat, recency-sorted list.
 */
export default function ConversationsPanel({ onLoadConversation, onNewConversation, activeConversationId }) {
    const {
        items, loading, deleting, activity,
        folders, createFolder, renameFolder, setFolderIcon, deleteFolder,
    } = useConversationCatalog();
    const actions = useConversationListActions({ activeConversationId, onNewConversation });
    const [query, setQuery] = useState('');
    const needsYou = useNeedsYou(items);
    // Which row's context menu is open, plus the trigger rect to anchor it.
    const [menu, setMenu] = useState(null); // { id, rect } | null
    const [renamingId, setRenamingId] = useState(null);
    const [collapsed, setCollapsed] = useState(loadCollapsed);
    const [creatingFolder, setCreatingFolder] = useState(false);
    const [renamingFolderId, setRenamingFolderId] = useState(null);
    // Which folder's icon picker is open, plus the trigger rect to anchor it.
    const [iconPicker, setIconPicker] = useState(null); // { folderId, rect } | null
    // Which folder's options menu is open, plus the trigger rect to anchor it.
    const [folderMenu, setFolderMenu] = useState(null); // { folderId, rect } | null
    const [showArchived, setShowArchived] = useState(false);

    const closeMenu = useCallback(() => setMenu(null), []);

    const openMenu = useCallback((id, rect) => {
        setMenu((cur) => (cur?.id === id ? null : { id, rect }));
    }, []);

    const folderById = useMemo(() => new Map(folders.map((f) => [f.id, f])), [folders]);

    const searching = query.trim().length > 0;

    // While searching we drop the section structure entirely and show a flat,
    // recency-sorted list of matches (each with an inline age). Sections are
    // only built when not searching.
    const searchResults = useMemo(() => {
        if (!searching) return [];
        const q = query.trim().toLowerCase();
        return items
            .filter((c) => label(c).toLowerCase().includes(q))
            .sort((a, b) => (b.started_at || '').localeCompare(a.started_at || ''));
    }, [items, query, searching]);

    const sections = useMemo(() => {
        if (searching) return [];
        const needsIds = new Set(needsYou.map((item) => item.conversation_id));
        const grouped = buildSections(items.filter((item) => !needsIds.has(item.conversation_id)), folders, folderById, query);
        return needsYou.length ? [{ key: NEEDS_YOU, kind: 'goals', label: `Needs you · ${needsYou.length}`, items: needsYou }, ...grouped] : grouped;
    }, [items, needsYou, folders, folderById, query, searching]);

    const hasRows = sections.some((s) => s.items.length > 0);

    const toggleSection = useCallback((key) => {
        setCollapsed((prev) => {
            const next = new Set(prev);
            if (next.has(key)) next.delete(key); else next.add(key);
            persistCollapsed(next);
            return next;
        });
    }, []);

    const togglePin = useCallback((convo) => {
        closeMenu();
        actions.togglePin(convo);
    }, [closeMenu, actions]);

    const submitRename = useCallback((convo, raw) => {
        setRenamingId(null);
        actions.renameConversation(convo, raw);
    }, [actions]);

    const deleteConversation = useCallback(async (id) => {
        await actions.deleteConversation(id);
        closeMenu();
    }, [actions, closeMenu]);

    const moveToFolder = useCallback((convo, folderId) => {
        actions.moveToFolder(convo, folderId);
        closeMenu();
    }, [actions, closeMenu]);

    const archiveConvo = useCallback((convo) => {
        closeMenu();
        actions.archiveConversation(convo);
    }, [closeMenu, actions]);

    const toggleArchived = useCallback(() => setShowArchived((cur) => !cur), []);

    const submitNewFolder = useCallback((raw) => {
        setCreatingFolder(false);
        const name = raw.trim().slice(0, MAX_FOLDER_NAME_LEN);
        if (name) createFolder(name);
    }, [createFolder]);

    const submitRenameFolder = useCallback((folderId, raw) => {
        setRenamingFolderId(null);
        const name = raw.trim().slice(0, MAX_FOLDER_NAME_LEN);
        if (name) renameFolder(folderId, name);
    }, [renameFolder]);

    const openIconPicker = useCallback((folderId, rect) => {
        setIconPicker((cur) => (cur?.folderId === folderId ? null : { folderId, rect }));
    }, []);

    const pickIcon = useCallback((icon) => {
        setIconPicker((cur) => {
            if (cur) setFolderIcon(cur.folderId, icon);
            return null;
        });
    }, [setFolderIcon]);

    // Toggle so clicking the same folder's 3-dot closes an already-open menu.
    const toggleFolderMenu = useCallback((folderId, rect) => {
        setFolderMenu((cur) => (cur?.folderId === folderId ? null : { folderId, rect }));
    }, []);

    const menuConvo = menu ? items.find((c) => c.conversation_id === menu.id) : null;

    const renderRow = (convo, { showAge = false } = {}) => {
        const id = convo.conversation_id;
        if (renamingId === id) {
            return (
                <RenameRow
                    key={id}
                    convo={convo}
                    onSubmit={(raw) => submitRename(convo, raw)}
                    onCancel={() => setRenamingId(null)}
                />
            );
        }
        const active = id === activeConversationId;
        const menuOpen = menu?.id === id;
        const running = activity.running.has(id);
        const finished = activity.finished.has(id);
        return (
            <div
                key={id}
                className={[
                    styles.item,
                    active ? styles.active : '',
                    menuOpen ? styles.menuOpen : '',
                ].filter(Boolean).join(' ')}
                onContextMenu={(event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    openMenu(id, pointRect(event));
                }}
                data-testid="recent-item"
                data-conversation-id={id}
                data-pinned={convo.pinned ? 'true' : 'false'}
                data-folder-id={convo.folder_id || ''}
            >
                <button
                    type="button"
                    className={styles.itemOpen}
                    onClick={() => onLoadConversation(id)}
                    title={label(convo)}
                    aria-current={active ? 'page' : undefined}
                    data-testid="recent-item-open"
                >
                    {(running || finished) && (
                        <span
                            title={running ? 'Running' : 'Finished'}
                            data-testid="conversation-activity"
                            data-status={running ? 'running' : 'finished'}
                        >
                            {running ? <Spinner /> : <StatusDot status="complete" />}
                            <span className={styles.srOnly}>{running ? 'Running' : 'Finished'}</span>
                        </span>
                    )}
                    <span className={styles.itemBody}>
                        <span className={styles.itemTitle}>{label(convo)}</span>
                        <ConversationGoalStatus conversationId={id} />
                    </span>
                    {showAge && (
                        <span className={styles.itemAge} data-testid="recent-item-age">
                            {relativeAge(convo.started_at)}
                        </span>
                    )}
                </button>
                <button
                    type="button"
                    className={styles.menuBtn}
                    // Stop mousedown reaching the menu's outside-click handler so
                    // re-clicking an open menu's trigger toggles it shut.
                    onMouseDown={(e) => e.stopPropagation()}
                    onClick={(e) => {
                        e.stopPropagation();
                        openMenu(id, e.currentTarget.getBoundingClientRect());
                    }}
                    aria-haspopup="menu"
                    aria-expanded={menuOpen}
                    title="Conversation options"
                    aria-label="Conversation options"
                    data-testid="recent-menu-trigger"
                >
                    <i className="bi bi-three-dots-vertical" />
                </button>
            </div>
        );
    };

    return (
        <div className={styles.recent} data-testid="recent-conversations">
            <div className={styles.sectionHeader}>
                <span>Conversations</span>
                <IconButton
                    onClick={() => setCreatingFolder(true)}
                    title="New folder"
                    aria-label="New folder"
                    data-testid="recent-new-folder"
                >
                    <i className="bi bi-folder-plus" />
                </IconButton>
            </div>

            <div className={styles.primary}>
                <button
                    type="button"
                    className={styles.newChat}
                    onClick={onNewConversation}
                    title="New chat"
                    aria-label="New chat"
                    data-testid="sidebar-new-chat"
                >
                    <span className={styles.newChatIcon}>
                        <i className="bi bi-plus-lg" />
                    </span>
                    <span>New chat</span>
                </button>
            </div>

            <div className={styles.searchRow}>
                <SearchInput
                    className={styles.search}
                    value={query}
                    onChange={setQuery}
                    placeholder="Search conversations…"
                    ariaLabel="Search conversations"
                    testId="recent-search"
                    clearTestId="recent-search-clear"
                />
            </div>

            <div className={styles.list}>
                {creatingFolder && (
                    <InlineNameInput
                        placeholder="Folder name"
                        onSubmit={submitNewFolder}
                        onCancel={() => setCreatingFolder(false)}
                        testId="recent-new-folder-input"
                    />
                )}

                {searching && searchResults.length === 0 && (
                    <div className={styles.empty} data-testid="recent-empty">
                        {`No matches for "${query}"`}
                    </div>
                )}
                {!searching && !loading && !hasRows && !creatingFolder && folders.length === 0 && (
                    <div className={styles.empty} data-testid="recent-empty">
                        No conversations yet
                    </div>
                )}

                {searching && searchResults.map((convo) => renderRow(convo, { showAge: true }))}

                {!searching && sections.map((section) => {
                    const isCollapsed = section.key !== NEEDS_YOU && collapsed.has(section.key);
                    return (
                        <div key={section.key} data-testid="recent-section" data-section={section.key}>
                            {section.kind === 'folder' && renamingFolderId === section.folder.id ? (
                                <div className={styles.folderRename}>
                                    <i className={`bi ${section.folder.icon || DEFAULT_FOLDER_ICON} ${styles.folderGlyph}`} />
                                    <InlineNameInput
                                        seed={section.folder.name}
                                        placeholder="Folder name"
                                        onSubmit={(raw) => submitRenameFolder(section.folder.id, raw)}
                                        onCancel={() => setRenamingFolderId(null)}
                                        testId="recent-folder-rename-input"
                                        bare
                                    />
                                </div>
                            ) : (
                                <SectionHeader
                                    section={section}
                                    collapsed={isCollapsed}
                                    collapsible={section.key !== NEEDS_YOU}
                                    menuOpen={folderMenu?.folderId === section.folder?.id}
                                    onToggle={() => toggleSection(section.key)}
                                    onOpenFolderMenu={(rect) => toggleFolderMenu(section.folder.id, rect)}
                                />
                            )}
                            {!isCollapsed && section.items.map(renderRow)}
                        </div>
                    );
                })}
            </div>

            {menuConvo && (
                <ConversationMenu
                    convo={menuConvo}
                    rect={menu.rect}
                    folders={folders}
                    deleting={deleting === menuConvo.conversation_id}
                    onClose={closeMenu}
                    onTogglePin={() => togglePin(menuConvo)}
                    onRename={() => { setRenamingId(menuConvo.conversation_id); closeMenu(); }}
                    onMoveToFolder={(folderId) => moveToFolder(menuConvo, folderId)}
                    onArchive={() => archiveConvo(menuConvo)}
                    onDelete={() => deleteConversation(menuConvo.conversation_id)}
                />
            )}

            {folderMenu && (
                <FolderMenu
                    rect={folderMenu.rect}
                    onClose={() => setFolderMenu(null)}
                    onChangeIcon={() => { openIconPicker(folderMenu.folderId, folderMenu.rect); setFolderMenu(null); }}
                    onRename={() => { setRenamingFolderId(folderMenu.folderId); setFolderMenu(null); }}
                    onDelete={() => { deleteFolder(folderMenu.folderId); setFolderMenu(null); }}
                />
            )}

            {iconPicker && (
                <IconPicker
                    rect={iconPicker.rect}
                    current={folderById.get(iconPicker.folderId)?.icon}
                    onPick={pickIcon}
                    onClose={() => setIconPicker(null)}
                />
            )}

            <ArchivedSection
                open={showArchived}
                loaded={actions.archivedLoaded}
                items={actions.archived}
                deleting={deleting}
                onToggle={toggleArchived}
                onRestore={actions.restoreArchived}
                onDelete={actions.deleteArchived}
            />
        </div>
    );
}
