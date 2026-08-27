import { describe, expect, it } from 'vitest'
import { safeHttpUrl } from './url'

describe('safeHttpUrl — defense-in-depth href guard', () => {
  it('returns http and https URLs unchanged', () => {
    expect(safeHttpUrl('https://owasp.org/wstg')).toBe('https://owasp.org/wstg')
    expect(safeHttpUrl('http://example.com/ref')).toBe('http://example.com/ref')
  })

  it('rejects javascript:, data:, and every other scheme', () => {
    for (const u of [
      'javascript:alert(1)',
      'javascript:alert(document.cookie)',
      'JavaScript:alert(1)', // case tricks normalize to javascript:
      '   javascript:alert(1)', // leading whitespace does not sneak past
      'data:text/html,<script>alert(1)</script>',
      'vbscript:msgbox(1)',
      'file:///etc/passwd',
    ]) {
      expect(safeHttpUrl(u)).toBeNull()
    }
  })

  it('rejects relative, scheme-relative, empty, and nullish values', () => {
    expect(safeHttpUrl('/relative/path')).toBeNull()
    expect(safeHttpUrl('//evil.example')).toBeNull()
    expect(safeHttpUrl('not a url')).toBeNull()
    expect(safeHttpUrl('')).toBeNull()
    expect(safeHttpUrl(null)).toBeNull()
    expect(safeHttpUrl(undefined)).toBeNull()
  })
})
