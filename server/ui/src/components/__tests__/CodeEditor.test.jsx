import { render } from '@testing-library/react';
import { indentUnit } from '@codemirror/language';
import { EditorView } from '@codemirror/view';
import { expect, it } from 'vitest';
import CodeEditor from '../CodeEditor.jsx';
import { ThemeProvider } from '../../contexts/Theme.jsx';

function indentUnitFor(filename) {
    const { container } = render(
        <ThemeProvider>
            <CodeEditor value={'build:\n\tgcc -o app main.c'} onChange={() => {}} filename={filename} />
        </ThemeProvider>,
    );
    const view = EditorView.findFromDOM(container.querySelector('.cm-editor'));
    return view.state.facet(indentUnit);
}

it('indents a Makefile with tabs so recipe lines stay valid', () => {
    expect(indentUnitFor('Makefile')).toBe('\t');
    expect(indentUnitFor('Makefile.am')).toBe('\t');
});

it('leaves other files on the editor default indentation', () => {
    expect(indentUnitFor('app.py')).not.toBe('\t');
    expect(indentUnitFor('Dockerfile')).not.toBe('\t');
});
