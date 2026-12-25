const EXTENSIONLESS_TEXT_FILENAMES = new Set([
    'makefile',
    'gnumakefile',
    'dockerfile',
    'containerfile',
    'justfile',
    'procfile',
    'gemfile',
    'rakefile',
    'vagrantfile',
    'license',
    'readme',
]);

const CODE_FILE_EXTENSION = new RegExp(
    '\\.(js|jsx|ts|tsx|py|java|cpp|c|h|go|rs|rb|php|css|json|xml|yaml|yml|md|mdx|txt|csv|log|sh|bash'
    + '|zsh|sql|toml|ini|cfg|env|dockerfile|makefile|gitignore|dockerignore|editorconfig|prettierrc|eslintrc)$',
    'i',
);

const BUILD_FILE_SUFFIXES = 'dev|prod|production|staging|test|ci|build|base|release|local|debug|am|in';
const SUFFIXED_TEXT_FILENAME = new RegExp(
    `^(dockerfile|containerfile|makefile|gnumakefile)\\.(${BUILD_FILE_SUFFIXES})$`,
);
const MAKEFILE_NAME = new RegExp(`^(makefile|gnumakefile)(\\.(${BUILD_FILE_SUFFIXES}))?$`);

function basenameOf(filename) {
    return filename.split(/[\\/]/).pop().toLowerCase();
}

export function hasExtensionlessTextName(filename) {
    if (!filename) return false;
    const basename = basenameOf(filename);
    return EXTENSIONLESS_TEXT_FILENAMES.has(basename) || SUFFIXED_TEXT_FILENAME.test(basename);
}

export function isMakefile(filename) {
    if (!filename) return false;
    const basename = basenameOf(filename);
    return MAKEFILE_NAME.test(basename) || basename.endsWith('.makefile');
}

export function isSourceFile(contentType, filename) {
    if (contentType?.startsWith('text/')) return true;
    if (filename?.match(/\.html?$/i) || filename?.match(CODE_FILE_EXTENSION)) return true;
    return hasExtensionlessTextName(filename);
}

/**
 * Checks if a file can be previewed in the preview panel.
 * If false, the file should be downloaded instead.
 */
export function canPreviewFile(contentType, filename) {
    if (!contentType && !filename) return false;

    // Images
    if (contentType?.startsWith('image/')) return true;
    if (filename?.match(/\.(jpg|jpeg|png|gif|webp|svg|ico|bmp)$/i)) return true;

    if (isAudioFile(contentType, filename)) return true;

    // PDF
    if (contentType === 'application/pdf') return true;
    if (filename?.match(/\.pdf$/i)) return true;

    // HTML
    if (contentType === 'text/html') return true;
    if (filename?.match(/\.(html|htm)$/i)) return true;

    // Any text type
    if (contentType?.startsWith('text/')) return true;

    // Code/config files (may have application/* content types)
    if (contentType === 'application/json' || contentType === 'application/xml') return true;
    if (filename?.match(CODE_FILE_EXTENSION)) return true;

    if (hasExtensionlessTextName(filename)) return true;

    // Everything else: not previewable (download instead)
    return false;
}

/**
 * Checks if the file has a source/preview toggle (markdown or HTML).
 */
export function hasPreviewToggle(contentType, filename) {
    if (contentType === 'text/markdown' || contentType === 'text/x-markdown') return true;
    if (contentType === 'text/html') return true;
    if (filename?.endsWith('.md') || filename?.endsWith('.mdx')) return true;
    if (filename?.endsWith('.html') || filename?.endsWith('.htm')) return true;
    return false;
}

/**
 * Checks if a file is an image.
 */
export function isImageFile(contentType, filename) {
    if (contentType?.startsWith('image/')) return true;
    if (filename?.match(/\.(jpg|jpeg|png|gif|webp|svg|ico|bmp)$/i)) return true;
    return false;
}

/**
 * Checks if a file is a PDF.
 */
export function isPdfFile(contentType, filename) {
    if (contentType === 'application/pdf') return true;
    if (filename?.match(/\.pdf$/i)) return true;
    return false;
}

const AUDIO_EXTENSIONS = /\.(mp3|wav|ogg|oga|opus|m4a|aac|flac|weba)$/i;

export function isAudioFile(contentType, filename) {
    if (contentType?.startsWith('audio/')) return true;
    if (filename?.match(AUDIO_EXTENSIONS)) return true;
    return false;
}
