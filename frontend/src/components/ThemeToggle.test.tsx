import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { ThemeToggle } from './ThemeToggle'
import { THEME_STORAGE_KEY } from '../lib/theme'

const themeAttr = () => document.documentElement.getAttribute('data-theme')

describe('ThemeToggle', () => {
  beforeEach(() => {
    localStorage.clear()
    document.documentElement.removeAttribute('data-theme')
  })
  afterEach(() => {
    localStorage.clear()
    document.documentElement.removeAttribute('data-theme')
  })

  it('starts dark — the signature look is the default', () => {
    render(<ThemeToggle />)
    expect(themeAttr()).toBe('dark')
    // Labelled by what it does, not by what is showing.
    expect(screen.getByRole('button', { name: 'Switch to light theme' })).toBeInTheDocument()
  })

  it('switches to light and back, driving the stylesheet each time', async () => {
    const user = userEvent.setup()
    render(<ThemeToggle />)

    await user.click(screen.getByRole('button', { name: 'Switch to light theme' }))
    expect(themeAttr()).toBe('light')

    await user.click(screen.getByRole('button', { name: 'Switch to dark theme' }))
    expect(themeAttr()).toBe('dark')
  })

  it('persists an explicit choice', async () => {
    const user = userEvent.setup()
    render(<ThemeToggle />)
    await user.click(screen.getByRole('button', { name: 'Switch to light theme' }))
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('light')
  })

  it('restores the stored choice on next load', () => {
    localStorage.setItem(THEME_STORAGE_KEY, 'light')
    render(<ThemeToggle />)
    expect(themeAttr()).toBe('light')
    expect(screen.getByRole('button', { name: 'Switch to dark theme' })).toBeInTheDocument()
  })

  it('stores nothing until the user actually chooses', () => {
    // A default is not a choice. This is what keeps web storage empty for anyone
    // who never touches the control, which the login flow asserts.
    render(<ThemeToggle />)
    expect(localStorage.length).toBe(0)
  })

  it('ignores a corrupt stored value rather than rendering an unknown theme', () => {
    localStorage.setItem(THEME_STORAGE_KEY, 'neon')
    render(<ThemeToggle />)
    expect(themeAttr()).toBe('dark')
  })

  it('reports the current theme to assistive tech', async () => {
    const user = userEvent.setup()
    render(<ThemeToggle />)
    const button = screen.getByRole('button', { name: /Switch to/ })
    expect(button).toHaveAttribute('aria-pressed', 'true') // dark
    await user.click(button)
    expect(screen.getByRole('button', { name: /Switch to/ })).toHaveAttribute(
      'aria-pressed',
      'false',
    )
  })
})
