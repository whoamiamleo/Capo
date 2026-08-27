import { useCallback, useEffect, useState } from 'react'
import { applyTheme, initialTheme, storeTheme, type Theme } from '../lib/theme'

interface ThemeState {
  theme: Theme
  toggle: () => void
}

/**
 * The active theme and a way to flip it. Applies the theme to <html> on mount so
 * the stored choice takes effect, and persists only on an explicit toggle.
 */
export function useTheme(): ThemeState {
  const [theme, setTheme] = useState<Theme>(initialTheme)

  useEffect(() => {
    applyTheme(theme)
  }, [theme])

  const toggle = useCallback(() => {
    setTheme((prev) => {
      const next: Theme = prev === 'dark' ? 'light' : 'dark'
      storeTheme(next) // an explicit choice, so it outlives the session
      return next
    })
  }, [])

  return { theme, toggle }
}
