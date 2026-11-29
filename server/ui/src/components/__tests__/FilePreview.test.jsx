import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import FilePreview from '../FilePreview.jsx';

const ITEM = { filename: 'notes.txt', content_type: 'text/plain', content: btoa('hello') };

it('downloads the file from its Download button', () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    render(<FilePreview item={ITEM} />);
    fireEvent.click(screen.getByTestId('file-download'));
    expect(click).toHaveBeenCalledOnce();
    click.mockRestore();
});
