import { containerFileUrl } from '../../utils/containerFileUrl.js';

export function canOpenFile(item) {
    return !!item.path;
}

export function openFile(item) {
    window.open(containerFileUrl(item.path), '_blank', 'noopener');
}
