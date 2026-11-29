import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';

import { ToastProvider } from '../../../components/ToastProvider.jsx';
import { ThemeProvider } from '../../../contexts/Theme.jsx';
import * as fileWatch from '../../../utils/fileWatchStore.js';
import PhoneFileScreen from '../PhoneFileScreen.jsx';

const NOTES = { filename: 'notes.md', content_type: 'text/markdown', path: '/home/omnideck/notes.md' };
const PHOTO = { filename: 'field.png', content_type: 'image/png', path: '/home/omnideck/field.png' };
const GUIDE = { filename: 'guide.pdf', content_type: 'application/pdf', path: '/home/omnideck/guide.pdf' };

function renderScreen(props) {
    return render(
        <ThemeProvider>
            <ToastProvider><PhoneFileScreen onBack={() => {}} {...props} /></ToastProvider>
        </ThemeProvider>,
    );
}

function serveText(text) {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, text: async () => text, headers: new Headers() })));
}

async function choose(name) {
    await userEvent.click(screen.getByTestId('phone-file-more'));
    await userEvent.click(screen.getByRole('menuitem', { name }));
}

afterEach(() => {
    fileWatch._reset();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
});

it('shows the file name once, in the header', async () => {
    serveText('# Notes');
    renderScreen({ item: NOTES });
    expect(screen.getByTestId('phone-title')).toHaveTextContent('notes.md');
    expect(await screen.findByRole('heading', { name: 'Notes' })).toBeInTheDocument();
    expect(screen.getAllByText('notes.md')).toHaveLength(1);
    expect(screen.queryByTestId('file-download')).not.toBeInTheDocument();
});

it('puts Share in the header when the phone can share files', () => {
    serveText('# Notes');
    vi.stubGlobal('navigator', { ...navigator, canShare: () => true, share: vi.fn() });
    renderScreen({ item: NOTES });
    expect(screen.getByRole('banner')).toContainElement(screen.getByTestId('phone-file-share'));
});

it('leaves Share out when the phone cannot share files', () => {
    serveText('# Notes');
    vi.stubGlobal('navigator', { ...navigator, canShare: undefined, share: undefined });
    renderScreen({ item: NOTES });
    expect(screen.queryByTestId('phone-file-share')).not.toBeInTheDocument();
});

it('opens the file in the browser from the More menu', async () => {
    serveText('# Notes');
    const open = vi.spyOn(window, 'open').mockImplementation(() => null);
    renderScreen({ item: NOTES });
    await choose('Open in browser');
    expect(open).toHaveBeenCalledWith('/home/omnideck/notes.md', '_blank', 'noopener');
});

it('offers Go to chat only for a file opened from Artifacts', async () => {
    serveText('# Notes');
    const onOpenConversation = vi.fn();
    const { unmount } = renderScreen({ item: NOTES });
    await userEvent.click(screen.getByTestId('phone-file-more'));
    expect(screen.queryByRole('menuitem', { name: 'Go to chat' })).not.toBeInTheDocument();
    unmount();
    renderScreen({ item: NOTES, onOpenConversation });
    await choose('Go to chat');
    expect(onOpenConversation).toHaveBeenCalledOnce();
});

it('switches between the preview and a read-only source from the More menu', async () => {
    serveText('# Notes');
    renderScreen({ item: NOTES });
    expect(await screen.findByRole('heading', { name: 'Notes' })).toBeInTheDocument();
    await choose('Show source');
    await waitFor(() => expect(document.querySelector('.cm-content')).not.toBeNull());
    expect(document.querySelector('.cm-content')).toHaveAttribute('contenteditable', 'false');
    expect(screen.queryByRole('heading', { name: 'Notes' })).not.toBeInTheDocument();
    await choose('Show preview');
    expect(await screen.findByRole('heading', { name: 'Notes' })).toBeInTheDocument();
});

it('copies the text from the More menu', async () => {
    serveText('# Notes');
    const writeText = vi.fn(async () => {});
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    renderScreen({ item: NOTES });
    await screen.findByRole('heading', { name: 'Notes' });
    await choose('Copy text');
    expect(writeText).toHaveBeenCalledWith('# Notes');
    expect(await screen.findByText('Copied')).toBeInTheDocument();
});

it('reloads the file when it changes on disk', async () => {
    serveText('# Notes');
    renderScreen({ item: NOTES });
    await screen.findByRole('heading', { name: 'Notes' });
    serveText('# Updated notes');
    act(() => fileWatch.markStale(NOTES.path));
    expect(await screen.findByRole('heading', { name: 'Updated notes' })).toBeInTheDocument();
});

it('shows an image with only Open in the More menu', async () => {
    renderScreen({ item: PHOTO });
    expect(screen.getByRole('img', { name: 'field.png' })).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('phone-file-more'));
    expect(screen.getAllByRole('menuitem').map((el) => el.textContent)).toEqual(['Open in browser']);
});

it('opens a PDF in the browser in place of showing it inline', async () => {
    const open = vi.spyOn(window, 'open').mockImplementation(() => null);
    renderScreen({ item: GUIDE });
    expect(document.querySelector('iframe')).toBeNull();
    await userEvent.click(screen.getByTestId('phone-file-open-pdf'));
    expect(open).toHaveBeenCalledWith('/home/omnideck/guide.pdf', '_blank', 'noopener');
});
