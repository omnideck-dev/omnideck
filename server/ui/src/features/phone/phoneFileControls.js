import PhoneFileCardAction from './PhoneFileCardAction.jsx';

export const PHONE_FILE_CONTROLS = {
    card: {
        Actions: PhoneFileCardAction,
        open: ({ item, onPreview }) => onPreview?.(item),
    },
};
