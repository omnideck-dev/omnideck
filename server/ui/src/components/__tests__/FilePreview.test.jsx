import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import FilePreview from '../FilePreview.jsx';
import { ThemeProvider } from '../../contexts/Theme.jsx';

const ITEM = { filename: 'notes.txt', content_type: 'text/plain', content: btoa('hello') };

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

it('plays an audio file from disk instead of showing it as text', () => {
    global.fetch = vi.fn(() => Promise.resolve({ ok: true, headers: { get: () => null } }));
    render(<FilePreview item={{ filename: 'song.mp3', content_type: 'audio/mpeg', path: '/home/user/song.mp3' }} />);
    const audio = screen.getByTestId('file-audio');
    expect(audio).toHaveAttribute('src', '/home/user/song.mp3');
    expect(audio).toHaveAttribute('controls');
    expect(screen.queryByTestId('file-view-source-only')).toBeNull();
    expect(global.fetch).not.toHaveBeenCalledWith('/home/user/song.mp3');
});
