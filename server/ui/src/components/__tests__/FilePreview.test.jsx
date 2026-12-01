import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import FilePreview from '../FilePreview.jsx';
import { ThemeProvider } from '../../contexts/Theme.jsx';

const ITEM = { filename: 'notes.txt', content_type: 'text/plain', content: btoa('hello') };

// The source icon's path starts with a code-bracket stroke; the generic file icon's does not.
const SOURCE_ICON_PATH = 'M4 5l-3 3';

function toolbarIconPath(filename) {
    const content = btoa('FROM alpine\n');
    const { container } = render(
        <ThemeProvider>
            <FilePreview item={{ filename, content, content_type: 'application/octet-stream' }} />
        </ThemeProvider>,
    );
    return container.querySelector('svg path').getAttribute('d');
}

it.each(['Makefile', 'Dockerfile', 'web.dockerfile', '.dockerignore'])(
    'shows the source icon in the preview tab for %s',
    (filename) => {
        expect(toolbarIconPath(filename)).toContain(SOURCE_ICON_PATH);
    },
);

it('keeps the generic icon in the preview tab for an unknown binary file', () => {
    expect(toolbarIconPath('archive.bin')).not.toContain(SOURCE_ICON_PATH);
});

it('downloads the file from its Download button', () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    render(<FilePreview item={ITEM} />);
    fireEvent.click(screen.getByTestId('file-download'));
    expect(click).toHaveBeenCalledOnce();
    click.mockRestore();
});
