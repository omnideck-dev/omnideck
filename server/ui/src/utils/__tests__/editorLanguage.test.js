import { EditorSelection, EditorState } from '@codemirror/state';
import { indentMore, insertNewlineAndIndent } from '@codemirror/commands';
import { describe, expect, it } from 'vitest';
import { editorIndentExtension } from '../editorLanguage.js';

const RECIPE = 'build:\n\tgcc -o app main.c';

// Run an editing command with the cursor at the end of the document and
// return the resulting text.
function run(filename, command) {
    const extension = editorIndentExtension({ filename });
    let state = EditorState.create({
        doc: RECIPE,
        selection: EditorSelection.cursor(RECIPE.length),
        extensions: extension ? [extension] : [],
    });
    command({ state, dispatch: (transaction) => { state = transaction.state; } });
    return state.doc.toString();
}

describe('editorIndentExtension', () => {
    it('keeps tab indentation when Enter is pressed after a Makefile recipe line', () => {
        expect(run('Makefile', insertNewlineAndIndent)).toBe(`${RECIPE}\n\t`);
    });

    it('indents a Makefile line with a tab', () => {
        expect(run('Makefile', indentMore)).toBe('build:\n\t\tgcc -o app main.c');
    });

    it('leaves other files on the editor default', () => {
        expect(editorIndentExtension({ filename: 'app.py' })).toBeNull();
        expect(editorIndentExtension({})).toBeNull();
        // Without the Makefile rule the new line is indented with spaces, not a tab.
        expect(run('notes.txt', insertNewlineAndIndent)).toMatch(/\n {2,}$/);
    });
});
