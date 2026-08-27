/**
 * Return `url` only if it is a safe, absolute http(s) link; otherwise null.
 *
 * Defense-in-depth for any value rendered as an anchor `href`: React does NOT
 * sanitize hrefs, so a `javascript:` or `data:` URL would execute on click. The
 * server already rejects a non-http(s) `reference_url` (shared validator on every
 * write path), so this is the second layer — a bad value can never render as a
 * clickable link even if something upstream regresses.
 *
 * Parses with the URL API and no base, so a relative or scheme-relative value
 * (`/x`, `//evil`) fails rather than being coerced into an origin-relative link.
 */
export function safeHttpUrl(url: string | null | undefined): string | null {
  if (!url) return null
  try {
    const parsed = new URL(url)
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') return url
  } catch {
    // Not a parseable absolute URL (relative, scheme-relative, or garbage).
  }
  return null
}
