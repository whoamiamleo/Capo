// Theme selection.
//
// Dark is the product's signature look and therefore the default: the stylesheet
// declares the dark tokens on :root, so the app renders correctly with no script
// and no stored value. `data-theme="light"` on <html> is the only override.
//
// Persistence is deliberately write-on-choice: a default is not a choice, so
// nothing is stored until the user actually toggles. That keeps web storage empty
// for anyone who never touches the control (the app's only other client-side
// state is the auth cookie, which is httpOnly and never in storage).

export type Theme = 'dark' | 'light'

export const DEFAULT_THEME: Theme = 'dark'

/** The one key Capo ever writes to web storage. */
export const THEME_STORAGE_KEY = 'capo.theme'

const isTheme = (value: unknown): value is Theme => value === 'dark' || value === 'light'

/**
 * The user's stored choice, or null if they have never chosen. Storage access can
 * throw outright (Safari private mode, storage disabled), so a failure to read is
 * treated as "no choice" rather than breaking the render.
 */
function readStoredTheme(): Theme | null {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY)
    return isTheme(stored) ? stored : null
  } catch {
    return null
  }
}

/** Record an explicit choice. Never called for the default. */
export function storeTheme(theme: Theme): void {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // Storage unavailable: the toggle still works for this session, it just
    // won't outlive it. Not worth failing the interaction over.
  }
}

/** Point the stylesheet at a theme's tokens. */
export function applyTheme(theme: Theme): void {
  document.documentElement.setAttribute('data-theme', theme)
}

export function initialTheme(): Theme {
  return readStoredTheme() ?? DEFAULT_THEME
}
