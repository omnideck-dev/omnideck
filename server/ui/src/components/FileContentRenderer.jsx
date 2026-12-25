import { lazy, Suspense } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { PreCodeBlock, InlineCode } from './CodeBlock.jsx';
import MarkdownLink from './MarkdownLink.jsx';
import styles from './FileContentRenderer.module.css';

// Code-split the editor: CodeMirror is heavy and only needed once a text source
// is actually opened, so keep it out of the initial bundle.
const CodeEditor = lazy(() => import('./CodeEditor.jsx'));

const _markdownComponents = {
    pre: (props) => <PreCodeBlock {...props} />,
    code: (props) => <InlineCode {...props} />,
    a: MarkdownLink,
};

export default function FileContentRenderer({
    item,
    viewMode,
    text,
    draft,
    onDraftChange,
    isMarkdown,
    isHtml,
    isImageFile,
    isPdf,
    isAudio,
    iframeSrc,
    pdfSrc,
    imageSrc,
    audioSrc,
    readOnly = false,
}) {
    const { filename, content_type, content } = item;

    return (
        <>
            {isPdf && pdfSrc && (
                <iframe
                    className={styles.pdfFrame}
                    src={pdfSrc}
                    title={filename}
                />
            )}
            {isPdf && !pdfSrc && (
                <div className={styles.statusText}>Loading...</div>
            )}
            {isAudio && (
                <div className={styles.audioContainer}>
                    {audioSrc ? (
                        <audio
                            className={styles.audio}
                            src={audioSrc}
                            controls
                            preload="metadata"
                            data-testid="file-audio"
                        />
                    ) : (
                        <div className={styles.statusText}>Loading...</div>
                    )}
                </div>
            )}
            {!isPdf && !isImageFile && !isAudio && viewMode === 'source' && (
                text == null ? (
                    <pre className={styles.sourceCode}>Loading...</pre>
                ) : (
                    <Suspense fallback={<pre className={styles.sourceCode}>Loading...</pre>}>
                        <CodeEditor
                            value={draft}
                            onChange={onDraftChange}
                            filename={filename}
                            contentType={content_type}
                            readOnly={readOnly}
                        />
                    </Suspense>
                )
            )}
            {!isPdf && viewMode === 'preview' && isMarkdown && text && (
                <div className={styles.markdownContent}>
                    <ReactMarkdown
                        remarkPlugins={[remarkGfm]}
                        components={_markdownComponents}
                    >
                        {text}
                    </ReactMarkdown>
                </div>
            )}
            {!isPdf && viewMode === 'preview' && isMarkdown && !text && (
                <div className={styles.statusText}>Loading...</div>
            )}
            {!isPdf && viewMode === 'preview' && isHtml && iframeSrc && (
                <iframe
                    className={styles.htmlFrame}
                    src={iframeSrc}
                    title={filename}
                    sandbox="allow-scripts allow-same-origin"
                />
            )}
            {!isPdf && viewMode === 'preview' && isHtml && !iframeSrc && (
                <div className={styles.statusText}>Loading...</div>
            )}
            {!isPdf && isImageFile && (
                <div className={styles.imageContainer}>
                    {content && (
                        <img
                            src={`data:${content_type};base64,${content}`}
                            alt={filename}
                            className={styles.image}
                        />
                    )}
                    {imageSrc && !content && (
                        <img src={imageSrc} alt={filename} className={styles.image} />
                    )}
                </div>
            )}
        </>
    );
}
