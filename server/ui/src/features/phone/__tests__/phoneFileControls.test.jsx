import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';

import { FileControlsProvider } from '../../../components/FileControls.jsx';
import FileOutput from '../../../components/FileOutput.jsx';
import { ToastProvider } from '../../../components/ToastProvider.jsx';
import { PHONE_FILE_CONTROLS } from '../phoneFileControls.js';

const ZIP = { filename: 'site.zip', path: '/home/omnideck/site.zip', content_type: 'application/zip' };
const OLD = { filename: 'old.zip', content_type: 'application/zip', content: btoa('zip') };

function renderOnPhone(ui) {
    return render(
        <ToastProvider>
            <FileControlsProvider controls={PHONE_FILE_CONTROLS}>{ui}</FileControlsProvider>
        </ToastProvider>,
    );
}

function cannotShare() {
    vi.stubGlobal('navigator', { ...navigator, canShare: undefined, share: undefined });
}

afterEach(() => vi.unstubAllGlobals());

it('opens every file card on its own screen', async () => {
    const onPreview = vi.fn();
    renderOnPhone(<FileOutput item={ZIP} onPreview={onPreview} />);
    await userEvent.click(screen.getByText('site.zip'));
    expect(onPreview).toHaveBeenCalledWith(ZIP);
});

it('gives the file card a Share button when the phone can share files', async () => {
    const share = vi.fn(async () => {});
    vi.stubGlobal('navigator', { ...navigator, canShare: () => true, share });
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, blob: async () => new Blob(['zip']) })));
    const onPreview = vi.fn();
    renderOnPhone(<FileOutput item={ZIP} onPreview={onPreview} />);
    await userEvent.click(screen.getByTestId('phone-file-share'));
    expect(share).toHaveBeenCalledWith(expect.objectContaining({ title: 'site.zip' }));
    expect(onPreview).not.toHaveBeenCalled();
});

it('gives the file card an Open button in place of Download when the phone cannot share', async () => {
    cannotShare();
    const open = vi.spyOn(window, 'open').mockImplementation(() => null);
    const onPreview = vi.fn();
    renderOnPhone(<FileOutput item={ZIP} onPreview={onPreview} />);
    expect(screen.getAllByRole('button')).toEqual([
        screen.getByRole('button', { name: /site\.zip/ }),
        screen.getByTestId('phone-file-open'),
    ]);
    await userEvent.click(screen.getByTestId('phone-file-open'));
    expect(open).toHaveBeenCalledWith('/home/omnideck/site.zip', '_blank', 'noopener');
    expect(onPreview).not.toHaveBeenCalled();
    open.mockRestore();
});

it('gives a file with no saved copy no action button when the phone cannot share', () => {
    cannotShare();
    renderOnPhone(<FileOutput item={OLD} onPreview={vi.fn()} />);
    expect(screen.getAllByRole('button')).toEqual([screen.getByRole('button', { name: /old\.zip/ })]);
});
