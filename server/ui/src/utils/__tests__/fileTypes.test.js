import { describe, expect, it } from 'vitest';
import { canPreviewFile, isMakefile, isSourceFile } from '../fileTypes.js';

const OCTET_STREAM = 'application/octet-stream';

describe('canPreviewFile', () => {
    it.each([
        'Makefile',
        'makefile',
        'GNUmakefile',
        'Dockerfile',
        'Containerfile',
        'Justfile',
        'Procfile',
        'Gemfile',
        'Rakefile',
        'Vagrantfile',
    ])('previews extensionless text file %s served as octet-stream', (filename) => {
        expect(canPreviewFile(OCTET_STREAM, filename)).toBe(true);
    });

    it('previews an extensionless text file when the content type is missing', () => {
        expect(canPreviewFile(undefined, 'Makefile')).toBe(true);
    });

    it.each([
        '/home/omnideck/project/Makefile',
        'C:\\work\\project\\Makefile',
    ])('matches the basename of path %s', (filename) => {
        expect(canPreviewFile(OCTET_STREAM, filename)).toBe(true);
    });

    it.each(['LICENSE', 'README', 'Dockerfile.dev', 'Dockerfile.prod', 'Makefile.am', 'Containerfile.build'])(
        'previews common extensionless or suffixed text file %s',
        (filename) => {
            expect(canPreviewFile(OCTET_STREAM, filename)).toBe(true);
        },
    );

    it.each(['web.dockerfile', 'rules.makefile', '.dockerfile', '.makefile', '.dockerignore'])(
        'keeps previewing %s, which the extension patterns already matched',
        (filename) => {
            expect(canPreviewFile(OCTET_STREAM, filename)).toBe(true);
        },
    );

    it.each(['Makefile.o', 'Dockerfile.zip', 'Containerfile.exe', 'Makefile.tar.gz'])(
        'downloads %s: a build-file name with a binary suffix',
        (filename) => {
            expect(canPreviewFile(OCTET_STREAM, filename)).toBe(false);
        },
    );

    it.each(['mymakefile', 'Dockerfilefoo', 'archive.bin', 'notes', 'program'])(
        'still downloads unknown octet-stream file %s',
        (filename) => {
            expect(canPreviewFile(OCTET_STREAM, filename)).toBe(false);
        },
    );

    it('keeps previewing files that were already supported', () => {
        expect(canPreviewFile(OCTET_STREAM, 'config.toml')).toBe(true);
        expect(canPreviewFile(OCTET_STREAM, '.editorconfig')).toBe(true);
        expect(canPreviewFile(OCTET_STREAM, 'app.log')).toBe(true);
        expect(canPreviewFile('image/png', 'photo.png')).toBe(true);
        expect(canPreviewFile('application/pdf', 'doc.pdf')).toBe(true);
        expect(canPreviewFile('text/html', 'page.html')).toBe(true);
    });

    it('does not preview when there is no content type or filename', () => {
        expect(canPreviewFile(undefined, undefined)).toBe(false);
    });
});

describe('isMakefile', () => {
    it.each(['Makefile', 'makefile', 'GNUmakefile', 'Makefile.am', 'rules.makefile', '/work/app/Makefile'])(
        'recognizes %s',
        (filename) => {
            expect(isMakefile(filename)).toBe(true);
        },
    );

    it.each(['Dockerfile', 'mymakefile', 'build.py', 'Makefile.py', 'Makefile.o', '', undefined])(
        'does not recognize %s',
        (filename) => {
            expect(isMakefile(filename)).toBe(false);
        },
    );
});

describe('isSourceFile', () => {
    it.each([
        'Makefile', 'Dockerfile', 'Dockerfile.dev', 'web.dockerfile', 'rules.makefile', 'app.py', 'notes.md',
    ])('gives %s the source icon', (filename) => {
        expect(isSourceFile(OCTET_STREAM, filename)).toBe(true);
    });

    it.each(['.dockerignore', '.gitignore', 'config.toml', 'build.sh', '.editorconfig', 'index.html'])(
        'gives previewable code or config file %s the source icon',
        (filename) => {
            expect(isSourceFile(OCTET_STREAM, filename)).toBe(true);
        },
    );

    it('gives every file the preview treats as code the source icon too', () => {
        // The icon and the preview decision share one extension list, so a file that
        // opens in the editor by extension never shows the generic icon.
        const codeNames = ['a.js', 'a.py', 'a.json', 'a.md', 'a.sql', 'a.env', 'a.eslintrc', 'a.cfg'];
        for (const name of codeNames) {
            expect(canPreviewFile(OCTET_STREAM, name)).toBe(true);
            expect(isSourceFile(OCTET_STREAM, name)).toBe(true);
        }
    });

    it('gives any text content type the source icon', () => {
        expect(isSourceFile('text/plain', 'anything')).toBe(true);
    });

    it.each(['archive.bin', 'photo.png', 'mymakefile', undefined])('keeps the generic icon for %s', (filename) => {
        expect(isSourceFile(OCTET_STREAM, filename)).toBe(false);
    });
});
