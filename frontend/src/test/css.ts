import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

/**
 * The shipped stylesheet, for guards that assert what it does (jsdom does not
 * apply index.css, so the artifact itself is the only thing worth asserting on).
 *
 * COMMENTS ARE STRIPPED, always. Three test files each grew their own copy of
 * this read, and only one of them stripped comments — because that was the one
 * where it bit: a guard asserting `max-width` was absent failed on the comment
 * explaining why `max-width` was absent. A guard that cannot tell prose from a
 * declaration fires on its own documentation, and worse, a presence-guard can be
 * satisfied by a comment while the rule is gone. One reader, one behaviour.
 */
export function stylesheet(): string {
  const css = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf-8')
  return css.replace(/\/\*[\s\S]*?\*\//g, '')
}

/**
 * The declarations of one rule, by exact selector — comments already stripped.
 * Throws with the selector name if the rule is missing, so a renamed selector
 * fails loudly instead of quietly matching nothing.
 */
export function cssRule(selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const match = new RegExp(`${escaped}\\s*\\{([^}]*)\\}`).exec(stylesheet())
  if (!match) throw new Error(`stylesheet has no rule for "${selector}"`)
  return match[1]!
}
