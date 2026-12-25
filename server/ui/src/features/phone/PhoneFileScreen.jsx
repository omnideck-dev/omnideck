import { useEffect, useRef, useState } from 'react';

import FileContentRenderer from '../../components/FileContentRenderer.jsx';
import Button from '../../components/primitives/Button.jsx';
import IconButton from '../../components/primitives/IconButton.jsx';
import Menu from '../../components/primitives/Menu.jsx';
import { useToast } from '../../components/ToastProvider.jsx';
import useFileContent from '../../hooks/useFileContent.js';
import { canOpenFile, openFile } from './openFile.js';
import PhoneHeader from './PhoneHeader.jsx';
import PhoneShareButton from './PhoneShareButton.jsx';
import { canShareFiles } from './shareFile.js';
import styles from './PhoneFileScreen.module.css';

function MoreMenu({ item, file, onOpenConversation }) {
    const { addToast } = useToast();
    const triggerRef = useRef(null);
    const [open, setOpen] = useState(false);
    const showingSource = file.viewMode === 'source';
    const copy = async () => {
        if (await file.handleCopy()) addToast('Copied');
    };
    const items = [
        file.showToggle && {
            id: 'view', label: showingSource ? 'Show preview' : 'Show source',
            icon: showingSource ? 'bi-eye' : 'bi-code-slash',
            onSelect: () => file.setViewMode(showingSource ? 'preview' : 'source'), testId: 'phone-file-toggle-view',
        },
        file.canCopy && {
            id: 'copy', label: 'Copy text', icon: 'bi-copy', onSelect: copy, testId: 'phone-file-copy',
        },
        canOpenFile(item) && {
            id: 'open', label: 'Open in browser', icon: 'bi-box-arrow-up-right',
            onSelect: () => openFile(item), testId: 'phone-file-open',
        },
        onOpenConversation && {
            id: 'chat', label: 'Go to chat', icon: 'bi-chat-left-text',
            onSelect: onOpenConversation, testId: 'phone-file-open-conversation',
        },
    ].filter(Boolean);
    if (!items.length) return null;

    return (
        <>
            <IconButton
                ref={triggerRef}
                size="lg"
                onClick={() => setOpen((v) => !v)}
                aria-label="More"
                aria-haspopup="menu"
                aria-expanded={open}
                data-testid="phone-file-more"
            >
                <i className="bi bi-three-dots" aria-hidden="true" />
            </IconButton>
            {open && (
                <Menu triggerRef={triggerRef} onClose={() => setOpen(false)} items={items} label="File actions" align="end" />
            )}
        </>
    );
}

export default function PhoneFileScreen({ item, backLabel, onBack, onOpenConversation }) {
    const file = useFileContent(item);
    const openPdf = file.isPdf && canOpenFile(item);
    const { stale, refresh } = file;

    useEffect(() => {
        if (stale) refresh();
    }, [stale, refresh]);

    return (
        <div className={styles.screen} data-testid="phone-file">
            <PhoneHeader
                onBack={onBack}
                backLabel={backLabel}
                title={item.filename || 'File'}
                actions={(
                    <>
                        {canShareFiles() && <PhoneShareButton item={item} size="lg" />}
                        <MoreMenu item={item} file={file} onOpenConversation={onOpenConversation} />
                    </>
                )}
            />
            <div className={styles.content}>
                {openPdf ? (
                    <div className={styles.pdf} data-testid="phone-file-pdf">
                        <i className={`bi bi-file-earmark-pdf ${styles.pdfIcon}`} aria-hidden="true" />
                        <div className={styles.pdfName}>{item.filename}</div>
                        <Button variant="filled" onClick={() => openFile(item)} data-testid="phone-file-open-pdf">
                            Open PDF
                        </Button>
                    </div>
                ) : (
                    <FileContentRenderer
                        item={item}
                        viewMode={file.viewMode}
                        text={file.text}
                        draft={file.text}
                        isMarkdown={file.isMarkdown}
                        isHtml={file.isHtml}
                        isImageFile={file.isImageFile}
                        isPdf={file.isPdf}
                        isAudio={file.isAudio}
                        iframeSrc={file.iframeSrc}
                        pdfSrc={file.pdfSrc}
                        imageSrc={file.imageSrc}
                        audioSrc={file.audioSrc}
                        readOnly
                    />
                )}
            </div>
        </div>
    );
}
