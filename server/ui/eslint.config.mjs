import js from '@eslint/js';
import jsxA11y from 'eslint-plugin-jsx-a11y-x';
import react from 'eslint-plugin-react';
import reactHooks from 'eslint-plugin-react-hooks';
import globals from 'globals';

export default [
    {
        ignores: ['dist/**'],
    },
    {
        files: ['src/**/*.{js,jsx}'],
        languageOptions: {
            ecmaVersion: 'latest',
            globals: {
                ...globals.browser,
                ...globals.es2022,
            },
            parserOptions: {
                ecmaFeatures: { jsx: true },
                sourceType: 'module',
            },
        },
        settings: {
            react: { version: '18.3' },
        },
        plugins: {
            'jsx-a11y-x': jsxA11y,
            react,
            'react-hooks': reactHooks,
        },
        rules: {
            ...js.configs.recommended.rules,
            ...react.configs.recommended.rules,
            ...react.configs['jsx-runtime'].rules,
            'react/prop-types': 'off',
            ...jsxA11y.configs.strict.rules,
            'jsx-a11y-x/anchor-ambiguous-text': 'error',
            'jsx-a11y-x/aria-role': ['error', { ignoreNonDOM: true }],
            'jsx-a11y-x/label-has-associated-control': ['error', { controlComponents: ['ToggleSwitch', 'Select'], depth: 3 }],
            'jsx-a11y-x/lang': 'error',
            'jsx-a11y-x/no-aria-hidden-on-focusable': 'error',
            'jsx-a11y-x/media-has-caption': 'off',
            'jsx-a11y-x/no-noninteractive-tabindex': ['error', { roles: ['application'] }],
            'jsx-a11y-x/no-static-element-interactions': ['error', {
                allowExpressionValues: true,
                handlers: ['onClick', 'onMouseDown', 'onMouseUp', 'onKeyPress', 'onKeyDown', 'onKeyUp'],
            }],
            'jsx-a11y-x/prefer-tag-over-role': 'error',
            eqeqeq: ['error', 'always', { null: 'ignore' }],
            'no-console': ['error', { allow: ['warn', 'error'] }],
            'no-unused-vars': ['error', { ignoreRestSiblings: true }],
            'no-var': 'error',
            'prefer-const': 'error',
            ...reactHooks.configs.flat.recommended.rules,
            'react-hooks/set-state-in-effect': 'off',
            // Existing command/context objects intentionally violate the rule's
            // referential-stability assumptions, making it too noisy for agents.
            'react-hooks/exhaustive-deps': 'off',
        },
    },
    {
        files: ['src/**/__tests__/**', 'src/**/*.test.*', 'src/setupTests.js'],
        languageOptions: {
            globals: {
                ...globals.node,
                ...globals.vitest,
            },
        },
    },
    {
        files: ['src/components/primitives/Select.jsx', 'src/components/SlashHint.jsx'],
        rules: {
            'jsx-a11y-x/prefer-tag-over-role': 'off',
        },
    },
];
