/** Schemes that may become a clickable link.
 *
 * Evidence URLs are retrieved from external sources, so `source_url` is untrusted input that
 * reaches an `href`. `javascript:`, `data:` and `vbscript:` all execute when clicked, so an
 * allowlist is the only safe shape: anything not plainly http(s) is rendered as text.
 */
const ALLOWED = new Set(["http:", "https:"]);

export function safeHref(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    return ALLOWED.has(new URL(url).protocol) ? url : null;
  } catch {
    return null; // not a URL at all, including a scheme-relative or relative value
  }
}
