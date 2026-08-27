// Jump to a coverage item's card on the board and flash it briefly, so the reader
// sees where they landed. Used by "Go to" on a chain suggestion. Guards for
// environments without layout (jsdom/tests).
export function scrollToAnchor(domId: string): void {
  if (typeof document === 'undefined') return
  const el = document.getElementById(domId)
  if (!el) return
  el.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
  el.classList.add('jump-flash')
  window.setTimeout(() => el.classList.remove('jump-flash'), 1200)
}
