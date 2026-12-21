import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { CoverageItemRow } from './CoverageItemRow'
import type { CoverageItem, NotesPolicy } from '../api/types'
import { installFetchMock } from '../test/mockFetch'
import { cssRule, stylesheet } from '../test/css'
import { fixtures, ids, renderWithProviders } from '../test/utils'

const policy = (acknowledged: boolean): NotesPolicy => ({
  version: '1',
  enabled: true,
  acknowledged,
  reminder: '⚠️ Never put sensitive data in notes. No real credentials or tokens.',
  text: 'Notes Policy\n\nNever put sensitive data in notes.\n\nThis acknowledgment is recorded.',
})

const XSS = '<img src=x onerror="globalThis.__pwned=true">'

describe('CoverageItemRow — user content is rendered as text (no XSS)', () => {
  it('escapes malicious test-case names and notes', async () => {
    const user = userEvent.setup()
    const item = { ...fixtures.coverageItem, notes: `finding ${XSS}` }
    const testCase = { ...fixtures.testCase, name: `Name ${XSS}` }

    const { container } = render(
      <CoverageItemRow
        item={item}
        testCase={testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
      />,
    )

    // The name payload is present as literal text in the title...
    expect(screen.getByText(/Name .*onerror/)).toBeInTheDocument()
    // ...and notes round-trip into the textarea as a plain string value.
    await user.click(screen.getByRole('button', { name: 'Details' }))
    expect(screen.getByLabelText('Notes')).toHaveValue(`finding ${XSS}`)
    // Nothing was ever parsed into a real element or executed.
    expect(container.querySelector('img')).toBeNull()
    expect((globalThis as Record<string, unknown>).__pwned).toBeUndefined()
  })

  it('toggles the chaining flag through onUpdate', async () => {
    const user = userEvent.setup()
    const onUpdate = vi.fn()
    render(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={onUpdate}
        pending={false}
      />,
    )
    await user.click(screen.getByLabelText(/pwned/i))
    expect(onUpdate).toHaveBeenCalledWith({ chaining_flag: true })
  })

  it('shows a fire emoji on the Pwned label only when flagged', () => {
    const { rerender } = render(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
      />,
    )
    expect(screen.getByText(/Pwned/)).not.toHaveTextContent('🔥')

    rerender(
      <CoverageItemRow
        item={{ ...fixtures.coverageItem, chaining_flag: true }}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
      />,
    )
    expect(screen.getByText(/Pwned/)).toHaveTextContent('🔥')
  })

  it('claims the item for the current user', async () => {
    const user = userEvent.setup()
    const onUpdate = vi.fn()
    render(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={onUpdate}
        pending={false}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Claim' }))
    expect(onUpdate).toHaveBeenCalledWith({ assigned_to: ids.user })
  })

  it('shows the reference link only in Details, opening in a new tab', async () => {
    const user = userEvent.setup()
    render(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
      />,
    )
    // Not cluttering the collapsed row.
    expect(screen.queryByRole('link', { name: /View reference/ })).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Details' }))
    const link = screen.getByRole('link', { name: /View reference/ })
    expect(link).toHaveAttribute('href', fixtures.testCase.reference_url)
    expect(link).toHaveAttribute('target', '_blank')
    expect(link.getAttribute('rel')).toContain('noopener')
    // Methodology-neutral: reference_url is whatever the methodology authored, so
    // the label must not name one. A PTES or ATT&CK case is not OWASP guidance.
    expect(link).not.toHaveTextContent(/OWASP|WSTG/)
  })

  it('never renders a non-http(s) reference_url as a link (href guard)', async () => {
    // Defense-in-depth: the server rejects a hostile scheme, but if a bad value
    // ever reached the client it must NOT become a clickable href (React does not
    // sanitize hrefs, so a javascript: URL would execute on click).
    const user = userEvent.setup()
    const testCase = { ...fixtures.testCase, reference_url: 'javascript:alert(document.cookie)' }
    const { container } = render(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Details' }))
    // No reference link at all — the hostile URL is refused, not rendered.
    expect(screen.queryByRole('link', { name: /View reference/ })).toBeNull()
    // And no anchor anywhere carries the javascript: scheme.
    const hostile = Array.from(container.querySelectorAll('a')).filter((a) =>
      (a.getAttribute('href') ?? '').toLowerCase().startsWith('javascript:'),
    )
    expect(hostile).toHaveLength(0)
  })

  it('shows the notes reminder and gates notes behind acknowledgment', async () => {
    const fetchMock = installFetchMock([
      { method: 'POST', url: '/api/v1/notes-policy/acknowledge', status: 201, json: {} },
    ])
    const user = userEvent.setup()
    renderWithProviders(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
        notesPolicy={policy(false)}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Details' }))

    // Reminder is shown, the notes editor is gated, the agree button starts disabled.
    expect(screen.getByText(/No real credentials or tokens/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Notes')).toBeNull()
    const agree = screen.getByRole('button', { name: 'I understand and agree' })
    expect(agree).toBeDisabled()

    await user.click(screen.getByRole('checkbox', { name: /I understand and agree/ }))
    expect(agree).toBeEnabled()
    await user.click(agree)

    await waitFor(() => {
      const post = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'POST' && String(url).endsWith('/notes-policy/acknowledge'),
      )
      expect(post).toBeTruthy()
    })
  })

  it('offers an always-available "View notes policy" affordance showing the full text', async () => {
    const user = userEvent.setup()
    renderWithProviders(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
        notesPolicy={policy(true)} // already acknowledged: ack block is gone…
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Details' }))

    // …yet the full policy text is still reachable on demand.
    const view = screen.getByRole('button', { name: 'View notes policy' })
    expect(screen.queryByText(/This acknowledgment is recorded/)).toBeNull()
    await user.click(view)
    expect(screen.getByRole('region', { name: 'Notes policy' })).toHaveTextContent(
      /This acknowledgment is recorded/,
    )
    expect(screen.getByRole('button', { name: 'Hide notes policy' })).toBeInTheDocument()
  })

  it('allows notes editing once acknowledged, with the reminder still shown', async () => {
    const user = userEvent.setup()
    renderWithProviders(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
        notesPolicy={policy(true)}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Details' }))

    expect(screen.getByText(/No real credentials or tokens/)).toBeInTheDocument()
    expect(screen.getByLabelText('Notes')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'I understand and agree' })).toBeNull()
  })
})

describe('CoverageItemRow — the chain suggestions slot', () => {
  const renderRow = (props: Partial<Parameters<typeof CoverageItemRow>[0]> = {}) =>
    render(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
        {...props}
      />,
    )

  it('renders the section inside the card, below the finding it belongs to', () => {
    const { container } = renderRow({
      suggestions: <div data-testid="slot">Chain suggestions</div>,
    })
    const card = container.querySelector('.cov-item') as HTMLElement
    const slot = screen.getByTestId('slot')
    // Contained by the finding's own card — that is what keeps the section
    // attached to the finding that suggests it.
    expect(card.contains(slot)).toBe(true)
    // …and last, after the finding's own controls.
    expect(card.lastElementChild).toBe(slot)
  })

  it('renders no section when the board supplies none', () => {
    renderRow()
    expect(screen.queryByTestId('slot')).toBeNull()
  })

  it('carries no chain provenance of its own — a card is just a test case', () => {
    // One card per test case: it may be suggested by several sources for several
    // reasons, so no single "reached via" or rationale belongs on the card. Both
    // live on the per-edge suggestion entries instead.
    renderRow()
    expect(screen.queryByTestId('chain-trail')).toBeNull()
    expect(screen.queryByTestId('chain-why')).toBeNull()
    expect(screen.queryByText(/Reached via/)).toBeNull()
    expect(screen.queryByRole('button', { name: /^Back to / })).toBeNull()
    expect(screen.queryByRole('button', { name: /^Delete / })).toBeNull()
  })
})

describe('CoverageItemRow — the notes editor is user-resizable', () => {
  const openNotes = async () => {
    const user = userEvent.setup()
    const onUpdate = vi.fn()
    render(
      <CoverageItemRow
        item={fixtures.coverageItem}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={onUpdate}
        pending={false}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Details' }))
    return { user, onUpdate, notes: screen.getByLabelText('Notes') }
  }

  it('hooks the notes textarea up to the resizable style, with nothing locking it inline', async () => {
    const { notes } = await openNotes()
    expect(notes.tagName).toBe('TEXTAREA')
    expect(notes).toHaveClass('notes-input')
    // An inline `resize: none` would defeat the stylesheet rule regardless.
    expect(notes.style.resize).not.toBe('none')
  })

  it('makes .notes-input drag-resizable (never resize:none) with a floor in the shipped stylesheet', () => {
    // jsdom does not apply index.css, so assert against the artifact that ships.
    const css = stylesheet()
    const rule = /\.notes-input\s*\{([^}]*)\}/.exec(css)
    expect(rule, '.notes-input rule is missing from index.css').toBeTruthy()

    const declarations = rule![1]
    expect(declarations).toMatch(/resize:\s*(vertical|both)\s*;/)
    expect(declarations).not.toMatch(/resize:\s*none/)
    // A floor so a drag can shrink it but never collapse it to nothing.
    expect(declarations).toMatch(/min-height:\s*\d+px/)

    // No later rule may re-lock the notes editor.
    expect(css).not.toMatch(/textarea[^{]*\{[^}]*resize:\s*none/)
  })

  it('still saves notes unchanged — the editor is only resizable, not rewired', async () => {
    const { user, onUpdate, notes } = await openNotes()

    // Save is inert until the text actually changes...
    const save = screen.getByRole('button', { name: 'Save notes' })
    expect(save).toBeDisabled()

    await user.clear(notes)
    await user.type(notes, 'SSRF confirmed via IMDS')
    expect(save).toBeEnabled()
    await user.click(save)

    expect(onUpdate).toHaveBeenCalledWith({ notes: 'SSRF confirmed via IMDS' })
  })
})

describe('CoverageItemRow — the card is coloured by claim state', () => {
  const OTHER_USER = '77777777-7777-4777-8777-777777777777'
  const card = (container: HTMLElement) => container.querySelector('.cov-item') as HTMLElement

  const renderCard = (item: Partial<CoverageItem> = {}) =>
    render(
      <CoverageItemRow
        item={{ ...fixtures.coverageItem, ...item }}
        testCase={fixtures.testCase}
        currentUserId={ids.user}
        onUpdate={() => {}}
        pending={false}
      />,
    )

  it('leaves an unclaimed card in the default resting state', () => {
    const { container } = renderCard({ assigned_to: null })
    expect(card(container)).toHaveClass('claim-open')
    expect(card(container)).not.toHaveClass('claim-mine')
    expect(card(container)).not.toHaveClass('claim-taken')
  })

  it('marks a card assigned to me as mine', () => {
    const { container } = renderCard({ assigned_to: ids.user })
    expect(card(container)).toHaveClass('claim-mine')
    expect(card(container)).not.toHaveClass('claim-open')
  })

  it('marks a card assigned to a teammate as taken', () => {
    const { container } = renderCard({ assigned_to: OTHER_USER })
    expect(card(container)).toHaveClass('claim-taken')
    expect(card(container)).not.toHaveClass('claim-open')
    expect(card(container)).not.toHaveClass('claim-mine')
  })

  it('gives the three states three distinct classes', () => {
    const seen = [null, ids.user, OTHER_USER].map((assigned_to) => {
      cleanup()
      const { container } = renderCard({ assigned_to })
      return [...card(container).classList].find((c) => c.startsWith('claim-'))
    })
    expect(new Set(seen).size).toBe(3)
  })

  it('does NOT colour the card for pwned — the checkbox and flame already say it', () => {
    // Pwning must not change the card's surface: claim state owns it. An unclaimed
    // pwned card stays the plain default card, because it is still free to pick up.
    const { container } = renderCard({ assigned_to: null, chaining_flag: true })
    expect(card(container)).toHaveClass('claim-open')
    expect(screen.getByLabelText(/pwned/i)).toBeChecked()
    expect(screen.getByText(/Pwned/)).toHaveTextContent('🔥')
  })

  it('keeps claim state independent of pwned in every combination', () => {
    for (const chaining_flag of [true, false]) {
      for (const [assigned_to, expected] of [
        [null, 'claim-open'],
        [ids.user, 'claim-mine'],
        [OTHER_USER, 'claim-taken'],
      ] as const) {
        cleanup()
        const { container } = renderCard({ assigned_to, chaining_flag })
        expect(card(container), `pwned=${chaining_flag} assigned=${assigned_to}`).toHaveClass(
          expected,
        )
      }
    }
  })

  it('states the claim in text too, so colour is never the only channel', () => {
    const { container } = renderCard({ assigned_to: null })
    expect(screen.getByText('Unassigned')).toBeInTheDocument()
    cleanup()
    renderCard({ assigned_to: ids.user })
    expect(screen.getByText('Assigned to you')).toBeInTheDocument()
    cleanup()
    renderCard({ assigned_to: OTHER_USER })
    expect(screen.getByText('Assigned to a teammate')).toBeInTheDocument()
    expect(container).toBeDefined()
  })

  it('leaves the status, severity and pwned indicators alone', () => {
    const { container } = renderCard({ assigned_to: OTHER_USER, status: 'in_progress' })
    // Claim state owns the card; these still say what they always said. (Scoped to
    // the badge: "In progress" is also an option in the status select.)
    expect(container.querySelector('.badge.in_progress')).toHaveTextContent('In progress')
    expect(container.querySelector('.badge.high')).toHaveTextContent('high')
    expect(screen.getByLabelText(/pwned/i)).toBeInTheDocument()
  })
})

describe('the stylesheet spends the card surface on claim state, not pwned', () => {
  const css = stylesheet()
  const rule = (state: string) => cssRule(`.cov-item.${state}`)

  it('no longer colours a whole card because it is pwned', () => {
    // The old rule tinted the entire card off the Pwned checkbox. Pwned is already
    // said twice (checkbox + flame); the card is needed for the claim question.
    expect(css).not.toMatch(/\.cov-item:has\([^)]*checked/)
  })

  it('leaves the unclaimed card entirely unstyled — resting state gets no mark', () => {
    // Marking the most common state would put the loudest signal on a fresh board's
    // 97 identical cards. Only the deviations from resting earn a mark.
    expect(css).not.toMatch(/\.cov-item\.claim-open\s*\{/)
  })

  it('styles the two states that deviate from resting', () => {
    for (const state of ['claim-mine', 'claim-taken']) {
      expect(css, `.cov-item.${state} is not styled`).toMatch(
        new RegExp(`\\.cov-item\\.${state}\\s*\\{`),
      )
    }
  })

  it('carries each mark on a rail as well as a surface, so hue is never alone', () => {
    for (const state of ['claim-mine', 'claim-taken']) {
      expect(rule(state), `${state} has no rail`).toMatch(/border-left-color/)
      expect(rule(state), `${state} has no surface`).toMatch(/background/)
    }
    // The rail slot exists on the base card, so claiming one never reflows it.
    expect(css).toMatch(/\.cov-item\s*\{[^}]*border-left:\s*2px solid transparent/)
  })

  it('makes the teammate card obviously different from the plain unclaimed one', () => {
    // The whole point: you must be able to tell "someone is on this" from "this is
    // free" by glancing, never by reading the label. A surface change alone was not
    // enough — one step darker on a near-black board is a difference you find by
    // comparing. So the content dims and desaturates as well.
    const taken = rule('claim-taken')
    expect(taken, 'teammate has no rail').toMatch(/border-left-color/)
    expect(taken, 'teammate has no surface change').toMatch(/background/)
    expect(taken, 'teammate content is not dimmed').toMatch(/opacity:/)
    expect(taken, 'teammate content is not desaturated').toMatch(/filter:\s*saturate/)

    // The dimming has to be enough to see. A token at 0.9+ is a no-op to the eye.
    const dim = /--claim-taken-dim:\s*([\d.]+)/.exec(css)
    expect(dim, '--claim-taken-dim is not defined').toBeTruthy()
    expect(Number(dim![1])).toBeLessThan(0.8)
    // …but not so far that the card stops being readable.
    expect(Number(dim![1])).toBeGreaterThan(0.5)

    const sat = /--claim-taken-saturation:\s*([\d.]+)/.exec(css)
    expect(sat, '--claim-taken-saturation is not defined').toBeTruthy()
    expect(Number(sat![1])).toBeLessThan(0.5) // badges visibly lose their colour

    // Unclaimed has none of it — that gap IS the differentiation.
    expect(css).not.toMatch(/\.cov-item\.claim-open\s*\{/)
  })

  it('restores a teammate card in full on hover, so dimming never costs legibility', () => {
    const hover = rule('claim-taken:hover')
    expect(hover).toMatch(/opacity:\s*1/)
    expect(hover).toMatch(/filter:\s*none/)
  })

  it('separates the teammate rail from the card border it sits against', () => {
    // --border-strong is a hairline on a near-black card and read as no rail at all.
    expect(css).toMatch(/--claim-taken-rail:\s*var\(--hairline\)/)
    expect(css).not.toMatch(/--claim-taken-rail:\s*var\(--border-strong\)/)
  })

  it('puts the brand red on MINE and greys the teammate', () => {
    // Red is the app's attention colour, and the one thing on the board that is
    // specifically the reader's is what deserves it.
    expect(css).toMatch(/--claim-mine-rail:\s*var\(--accent\)/)
    expect(css).toMatch(/--claim-mine-wash:\s*rgba\(212, 0, 29/)
    // Taken is neutral: a visible grey rail and the sunken surface.
    expect(css).toMatch(/--claim-taken-rail:\s*var\(--hairline\)/)
    expect(css).toMatch(/--claim-taken-surface:\s*var\(--surface-sunken\)/)
    // No claim state may borrow a status hue.
    expect(css).not.toMatch(/--claim-[\w-]*(?:rail|wash):\s*#2dd4bf/)
  })
})

describe('CoverageItemRow — notes follow the server', () => {
  const renderRow = (notes: string | null) => {
    const props = {
      testCase: fixtures.testCase,
      currentUserId: ids.user,
      onUpdate: () => {},
      pending: false,
    }
    const view = render(<CoverageItemRow item={{ ...fixtures.coverageItem, notes }} {...props} />)
    return {
      ...view,
      serverNotes: (next: string | null) =>
        view.rerender(<CoverageItemRow item={{ ...fixtures.coverageItem, notes: next }} {...props} />),
    }
  }

  it('shows a teammate’s new note when there is no local edit', async () => {
    const user = userEvent.setup()
    const { serverNotes } = renderRow('first')
    await user.click(screen.getByRole('button', { name: 'Details' }))
    serverNotes('teammate wrote this')
    expect(screen.getByLabelText('Notes')).toHaveValue('teammate wrote this')
    expect(screen.queryByText(/updated these notes/i)).toBeNull()
  })

  it('keeps an unsaved local edit, flags the remote change, and can load it', async () => {
    const user = userEvent.setup()
    const { serverNotes } = renderRow('first')
    await user.click(screen.getByRole('button', { name: 'Details' }))
    await user.clear(screen.getByLabelText('Notes'))
    await user.type(screen.getByLabelText('Notes'), 'my draft')
    serverNotes('teammate wrote this')

    expect(screen.getByLabelText('Notes')).toHaveValue('my draft')
    expect(screen.getByText(/updated these notes/i)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Load latest' }))
    expect(screen.getByLabelText('Notes')).toHaveValue('teammate wrote this')
    expect(screen.queryByText(/updated these notes/i)).toBeNull()
  })

  it('clears the notice once the local draft is saved', async () => {
    const user = userEvent.setup()
    const { serverNotes } = renderRow('first')
    await user.click(screen.getByRole('button', { name: 'Details' }))
    await user.type(screen.getByLabelText('Notes'), ' plus mine')
    serverNotes('teammate wrote this')
    expect(screen.getByText(/updated these notes/i)).toBeInTheDocument()
    serverNotes('first plus mine') // our save landed
    expect(screen.queryByText(/updated these notes/i)).toBeNull()
    expect(screen.getByLabelText('Notes')).toHaveValue('first plus mine')
  })
})
