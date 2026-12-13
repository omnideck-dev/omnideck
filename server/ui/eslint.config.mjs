import js from '@eslint/js';
import react from 'eslint-plugin-react';
import reactHooks from 'eslint-plugin-react-hooks';
import globals from 'globals';

export default [
    {
        ignores: [
            'dist/**',
            'src/**/__tests__/**',
            'src/**/*.test.*',
            'src/setupTests.js',
        ],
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
            react,
            'react-hooks': reactHooks,
        },
        rules: {
            ...js.configs.recommended.rules,
            ...react.configs.recommended.rules,
            ...react.configs['jsx-runtime'].rules,
            'react/prop-types': 'off',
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
];
