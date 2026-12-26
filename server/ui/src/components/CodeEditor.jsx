import { useMemo } from 'react';
import CodeMirror from '@uiw/react-codemirror';
import { EditorView } from '@codemirror/view';
import { editorIndentExtension, editorLanguageExtension } from '../utils/editorLanguage.js';
import { useTheme } from '../contexts/Theme.jsx';
import styles from './CodeEditor.module.css';

/**
 * A source-code editor for the preview panel. Wraps CodeMirror with the file's
 * language mode (syntax highlighting, auto-indent, bracket matching) and wires
 * its value up to the caller's edit buffer. Editable unless `readOnly` is set.
 */
export default function CodeEditor({ value, onChange, filename, contentType, readOnly = false }) {
    const { dark } = useTheme();
    const extensions = useMemo(() => {
        const exts = [EditorView.lineWrapping];
        const lang = editorLanguageExtension({ filename, contentType });
        if (lang) exts.push(lang);
        const indent = editorIndentExtension({ filename });
        if (indent) exts.push(indent);
        return exts;
    }, [filename, contentType]);

    return (
        <CodeMirror
            className={styles.editor}
            value={value ?? ''}
            onChange={onChange}
            extensions={extensions}
            editable={!readOnly}
            readOnly={readOnly}
            theme={dark ? 'dark' : 'light'}
            height="100%"
            basicSetup={{
                lineNumbers: true,
                highlightActiveLine: !readOnly,
                highlightActiveLineGutter: !readOnly,
                bracketMatching: true,
                closeBrackets: true,
                autocompletion: false,
                foldGutter: true,
            }}
            data-testid="code-editor"
        />
    );
}
