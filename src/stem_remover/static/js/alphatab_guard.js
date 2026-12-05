'use strict';
// Keeps alphaTab (vendored) inside the page's CSP and Trusted Types.
//
// When its tab view starts, alphaTab writes two blocks of CSS (its music font's
// @font-face and a few layout rules) into new <style> elements through an
// HTML sink, then appends them to <head>. Under `require-trusted-types-for
// 'script'` that assignment throws, and `style-src 'self'` refuses inline
// <style> even when empty. Those rules live in css/tabs.css instead, so the
// strings are dropped and the elements never reach the document.
//
// This file is the only one allowed to name the sink (tests/test_frontend.py),
// and only to turn it into a no-op on <style> elements: nothing is parsed.
// alphaTab also clears its container through the same sink when destroyed;
// tabs.js never destroys its view, it reuses it for every song.
(function guardAlphaTab() {
    const native = Object.getOwnPropertyDescriptor(Element.prototype, 'innerHTML');
    Object.defineProperty(HTMLStyleElement.prototype, 'innerHTML', {
        configurable: true,
        get() { return native.get.call(this); },
        set() { /* dropped: see css/tabs.css */ },
    });
    const append = Node.prototype.appendChild;
    HTMLHeadElement.prototype.appendChild = function appendChild(node) {
        if (node instanceof HTMLStyleElement && node.id.startsWith('alphaTabStyle')) return node;
        return append.call(this, node);
    };
})();
