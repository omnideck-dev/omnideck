const PARTS = /[\p{L}\p{M}]+|\d+/gu;
const SEPARATORS = /[^\p{L}\p{M}\d]+/gu;

function normalize(text) {
    return (text || '').toLowerCase().replace(SEPARATORS, ' ');
}

function isNumber(part) {
    return /^\d/.test(part);
}

function partPattern(match, index, matches) {
    const part = match[0];
    const previous = matches[index - 1];
    const next = matches[index + 1];
    if (!isNumber(part)) {
        const touchesPrevious = previous && previous.index + previous[0].length === match.index;
        const gap = previous && !touchesPrevious ? ' ?' : '';
        const wholeStart = next && isNumber(next[0]) ? '(?<!\\p{L})' : '';
        return `${gap}${wholeStart}${part}`;
    }
    const wholeEnd = !next && part.length < 3 ? '(?!\\d)' : '';
    if (!previous) return `(?<!\\d)${part}${wholeEnd}`;
    return `${isNumber(previous[0]) ? ' ' : ' ?'}${part}${wholeEnd}`;
}

function wordPattern(word) {
    const parts = [...word.matchAll(PARTS)];
    return parts.length ? new RegExp(parts.map(partPattern).join(''), 'u') : null;
}

function matchesEveryWord(model, patterns) {
    let texts = [normalize(model.display_name), normalize(model.name)];
    return patterns.every((pattern) => {
        if (!texts.some((text) => pattern.test(text))) return false;
        texts = texts.map((text) => text.replace(pattern, (found) => found.replace(/\d+/g, ' ')));
        return true;
    });
}

export function searchModels(models, query) {
    const patterns = query.toLowerCase().split(/\s+/).map(wordPattern).filter(Boolean);
    return patterns.length ? models.filter((model) => matchesEveryWord(model, patterns)) : models;
}
