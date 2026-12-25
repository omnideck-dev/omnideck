import { forwardRef } from 'react';
import Spinner from './Spinner.jsx';
import styles from './Button.module.css';

/**
 * Canonical 32px text button matching the SIGNAL design language.
 *
 * Variants:
 *   outline (default) — secondary actions (Back, legacy Cancel).
 *   filled            — single primary action per surface (Save, Connect).
 *   ghost             — quiet actions (Skip, dismiss, Cancel alongside Save).
 *   danger            — destructive (Delete, Disconnect).
 *   menuItem          — left-aligned action menu row (caller supplies role).
 *
 * Icon API is children-based: <Button><Icon /> Label</Button>.
 * Async actions use `loading` and an optional concise `loadingLabel`; the
 * button supplies the standard spinner, busy semantics, and disabled state.
 * `wrap` lets content-driven labels wrap while retaining a 32px minimum height.
 *
 * `type` defaults to "button" so this primitive does not accidentally
 * submit forms when dropped into a <form>.
 */
const Button = forwardRef(function Button({
    variant = 'outline',
    type = 'button',
    className,
    children,
    loading = false,
    loadingLabel = 'Loading…',
    disabled = false,
    wrap = false,
    ...rest
}, ref) {
    const cls = [styles.btn, styles[variant], wrap && styles.wrap, className].filter(Boolean).join(' ');
    return (
        <button
            ref={ref}
            type={type === 'submit' ? 'submit' : 'button'}
            className={cls}
            disabled={disabled || loading}
            aria-busy={loading || undefined}
            {...rest}
        >
            {loading ? (
                <>
                    <Spinner />
                    {loadingLabel}
                </>
            ) : children}
        </button>
    );
});

export default Button;
