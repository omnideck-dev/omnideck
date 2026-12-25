import { useLayoutEffect, useRef } from 'react';

export default function useLatestRef(value) {
    const ref = useRef(value);
    useLayoutEffect(() => {
        ref.current = value;
    });
    return ref;
}
