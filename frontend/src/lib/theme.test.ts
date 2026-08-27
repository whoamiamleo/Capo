import { readFileSync, readdirSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { stylesheet } from '../test/css'
import { describe, expect, it } from 'vitest'
import { DEFAULT_THEME, THEME_STORAGE_KEY } from './theme'

const SRC = resolve(process.cwd(), 'src')
const CSS = stylesheet()

function sourceFiles(dir: string, acc: string[] = []): string[] {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) sourceFiles(path, acc)
    else if (/\.tsx$/.test(entry.name) && !/\.test\.tsx$/.test(entry.name)) acc.push(path)
  }
  return acc
}

describe('theme module', () => {
  it('defaults to dark — the signature look needs no stored choice', () => {
    expect(DEFAULT_THEME).toBe('dark')
  })

  it('names exactly one storage key', () => {
    expect(THEME_STORAGE_KEY).toBe('capo.theme')
  })
})

describe('the design system is the only place colour is decided', () => {
  it('declares both themes', () => {
    // Dark is on :root so the app is correct with no script and no stored value.
    expect(CSS).toMatch(/:root,\s*\n\s*:root\[data-theme='dark'\]\s*\{/)
    expect(CSS).toMatch(/:root\[data-theme='light'\]\s*\{/)
  })

  it('gives every semantic token a value in BOTH themes', () => {
    const block = (selector: RegExp) => {
      const start = CSS.search(selector)
      expect(start, `missing block for ${selector}`).toBeGreaterThan(-1)
      return CSS.slice(start, CSS.indexOf('}', start))
    }
    const names = (css: string) => new Set(css.match(/--[\w-]+(?=\s*:)/g) ?? [])

    const dark = names(block(/:root,\s*\n\s*:root\[data-theme='dark'\]\s*\{/))
    const light = names(block(/:root\[data-theme='light'\]\s*\{/))

    // The light theme may inherit structural tokens (fonts, radii, timing) from
    // :root, but every COLOUR token must be restated or the theme leaks.
    const colourish = [...dark].filter((t) =>
      /(bg|surface|border|hairline|accent|text|tone|focus|shadow|claim)/.test(t),
    )
    const missing = colourish.filter((t) => !light.has(t))
    expect(missing, `light theme never restates: ${missing.join(', ')}`).toEqual([])
  })

  it('lets no component name a colour of its own', () => {
    // Components reference semantic tokens only, which is what makes theming a
    // matter of changing values in one place.
    const offenders: string[] = []
    for (const file of sourceFiles(SRC)) {
      const body = readFileSync(file, 'utf-8')
      // A literal hex anywhere in a .tsx is a colour decision in the wrong place.
      if (/#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?\b/.test(body)) offenders.push(file)
    }
    expect(offenders, `hardcoded colour in: ${offenders.join(', ')}`).toEqual([])
  })

  it('references no token the stylesheet does not define', () => {
    // A var(--gone) silently falls back to nothing (or to a hardcoded default),
    // which is how a theme quietly stops applying to one corner of the app.
    const declared = new Set(CSS.match(/--[\w-]+(?=\s*:)/g) ?? [])
    const dangling = new Set<string>()
    for (const file of [...sourceFiles(SRC), join(SRC, 'index.css')]) {
      for (const ref of readFileSync(file, 'utf-8').match(/var\((--[\w-]+)/g) ?? []) {
        const token = ref.slice(4)
        if (!declared.has(token)) dangling.add(`${token} (${file})`)
      }
    }
    expect([...dangling], 'undefined design tokens referenced').toEqual([])
  })
})
