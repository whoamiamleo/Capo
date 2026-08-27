import { useTheme } from '../hooks/useTheme'

/**
 * Flips between the dark signature look and the light working surface.
 *
 * Labelled by the theme it switches TO, not the one showing: a control names what
 * it does when used. `aria-pressed` carries the current state for assistive tech,
 * so the label never has to do double duty.
 */
export function ThemeToggle() {
  const { theme, toggle } = useTheme()
  const next = theme === 'dark' ? 'light' : 'dark'

  return (
    <button
      type="button"
      className="theme-toggle"
      onClick={toggle}
      aria-pressed={theme === 'dark'}
      aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}
    >
      <span aria-hidden>{theme === 'dark' ? '☾' : '☀'}</span>
    </button>
  )
}
