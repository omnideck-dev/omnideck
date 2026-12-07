import { canOpenFile } from './openFile.js';
import PhoneOpenButton from './PhoneOpenButton.jsx';
import PhoneShareButton from './PhoneShareButton.jsx';
import { canShareFiles } from './shareFile.js';

export default function PhoneFileCardAction({ item }) {
    if (canShareFiles()) return <PhoneShareButton item={item} />;
    if (canOpenFile(item)) return <PhoneOpenButton item={item} />;
    return null;
}
