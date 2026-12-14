export function providerAddError(data, fallback) {
    const message = (data.message || data.error || fallback).trim();
    const tried = data.base_url;
    if (!tried || message.includes(tried)) return message;
    const sentence = /[.!?]$/.test(message) ? message : `${message}.`;
    return `${sentence} Tried ${tried}.`;
}
