import { useImperativeHandle, useLayoutEffect, useRef } from 'react';

export default function TextArea({
    maxHeight,
    minHeight = 0,
    grow = true,
    onGrownChange,
    ref,
    ...rest
}) {
    const inner = useRef(null);
    useImperativeHandle(ref, () => inner.current);
    useLayoutEffect(() => {
        const el = inner.current;
        if (!grow) {
            el.style.height = '';
            el.style.overflowY = 'auto';
            return;
        }
        el.style.height = 'auto';
        const height = Math.max(minHeight, Math.min(el.scrollHeight, maxHeight));
        el.style.height = `${height}px`;
        el.style.overflowY = el.scrollHeight > maxHeight ? 'auto' : 'hidden';
        onGrownChange?.(height > minHeight);
    });
    return <textarea ref={inner} {...rest} />;
}
