import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { CoverageItem, TestCaseRef } from '../api/types'
import { ChainSuggestions } from './ChainSuggestions'
import type { ChainSuggestion } from '../lib/chain'
import { cssRule } from '../test/css'
import { fixtures, ids } from '../test/utils'

const REASON = 'An IDOR that exposes another user objects frequently enables privilege escalation.'
const OTHER_REASON = 'A different source reaches the same test case for a different reason.'

const PRIV_ITEM = '88888888-8888-4888-8888-888888888888'
const SESS_ITEM = '99999999-9999-4999-8999-999999999999'

const ref = (
  id: string,
  external: string,
  name: string,
  rationale: string | null,
): TestCaseRef => ({
  id,
  external_id: external,
  category: 'Authorization',
  name,
  base_priority: 'critical',
  rationale,
})

const card = (
  id: string,
  testCaseId: string,
  status: CoverageItem['status'] = 'not_started',
): CoverageItem => ({
  ...fixtures.coverageItem,
  id,
  test_case_id: testCaseId,
  status,
})

const priv = ref(ids.testCasePriv, 'WSTG-ATHZ-03', 'Testing for Privilege Escalation', REASON)
const sess = ref('sess-tc', 'WSTG-SESS-02', 'Testing for Cookies Attributes', OTHER_REASON)

const renderList = (suggestions: ChainSuggestion[], onGoTo = vi.fn()) => {
  render(<ChainSuggestions suggestions={suggestions} onGoTo={onGoTo} />)
  return { onGoTo }
}

describe('ChainSuggestions — what a Pwned finding points at next', () => {
  it('numbers each suggestion and names it, with the target card’s status and a Go to', () => {
    renderList([
      { item: card(PRIV_ITEM, ids.testCasePriv, 'completed'), ref: priv },
      { item: card(SESS_ITEM, 'sess-tc'), ref: sess },
    ])

    expect(screen.getByText('Chain suggestions')).toBeInTheDocument()
    const entries = screen.getAllByTestId('chain-suggestion')
    expect(entries).toHaveLength(2)

    expect(within(entries[0]!).getByText('1')).toBeInTheDocument()
    expect(within(entries[1]!).getByText('2')).toBeInTheDocument()

    // Each entry identifies the target and reports the state of ITS single card.
    expect(within(entries[0]!).getByText('WSTG-ATHZ-03')).toBeInTheDocument()
    expect(within(entries[0]!).getByText('Testing for Privilege Escalation')).toBeInTheDocument()
    expect(within(entries[0]!).getByText('Completed')).toBeInTheDocument()
    expect(within(entries[1]!).getByText('Not started')).toBeInTheDocument()

    expect(within(entries[0]!).getByRole('button', { name: 'Go to WSTG-ATHZ-03' })).toBeVisible()
  })

  it('heads the section "Chain suggestions", with no count in the header', () => {
    // The numbered entries already convey how many, so the header stays fixed —
    // no count to read, and no singular/plural to get wrong.
    renderList([{ item: card(PRIV_ITEM, ids.testCasePriv), ref: priv }])
    const head = screen.getByText('Chain suggestions')
    expect(head).toBeVisible()
    expect(head).not.toHaveTextContent(/\d/)
    expect(screen.queryByText(/Unlocked/)).toBeNull()
  })

  it('Go to reports the target’s single card, and copies none of its controls', async () => {
    const user = userEvent.setup()
    const { onGoTo } = renderList([
      { item: card(PRIV_ITEM, ids.testCasePriv), ref: priv },
      { item: card(SESS_ITEM, 'sess-tc'), ref: sess },
    ])

    await user.click(screen.getByRole('button', { name: 'Go to WSTG-SESS-02' }))
    expect(onGoTo).toHaveBeenCalledWith(SESS_ITEM)
    expect(onGoTo).toHaveBeenCalledTimes(1)

    // A suggestion is a pointer, not a copy: the target's state lives on its own
    // card, so none of its controls are duplicated here.
    expect(screen.queryByRole('checkbox', { name: /Pwned/ })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Details' })).toBeNull()
  })

  it('carries the per-EDGE rationale, so the hop can be judged before taking it', () => {
    renderList([
      { item: card(PRIV_ITEM, ids.testCasePriv), ref: priv },
      { item: card(SESS_ITEM, 'sess-tc'), ref: sess },
    ])
    const whys = screen.getAllByTestId('chain-why')
    expect(whys[0]).toHaveTextContent(`Rationale: ${REASON}`)
    expect(whys[1]).toHaveTextContent(`Rationale: ${OTHER_REASON}`)
  })

  it('shows no rationale line for an edge that carries none', () => {
    // API-wired chains author no reasoning; a bare "Rationale:" would be noise.
    renderList([{ item: card(PRIV_ITEM, ids.testCasePriv), ref: { ...priv, rationale: null } }])
    expect(screen.queryByTestId('chain-why')).toBeNull()
  })

  it('renders a malicious rationale as text, never as markup', () => {
    renderList([
      {
        item: card(PRIV_ITEM, ids.testCasePriv),
        ref: { ...priv, rationale: '<img src=x onerror="globalThis.__pwned=true">' },
      },
    ])
    const why = screen.getByTestId('chain-why')
    expect(why).toHaveTextContent(/onerror/)
    expect(why.querySelector('img')).toBeNull()
    expect((globalThis as Record<string, unknown>).__pwned).toBeUndefined()
  })

  it('renders nothing when the finding chains nowhere', () => {
    const { container } = render(<ChainSuggestions suggestions={[]} onGoTo={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('ChainSuggestions — the rationale reads as a labelled note', () => {
  // Real WSTG rationales wrap: 43 of the 45 authored edges are longer than a line
  // and the median is 128 characters. A one-liner hides every problem this block
  // has, so the fixtures here are the real lengths.
  const LONG =
    'Database access collapses authentication by several routes at once. Dump or ' +
    'forge session tokens, read password-reset tokens straight out of the table, or ' +
    'lift the credential store. Injecting the login query is only the most obvious ' +
    'of them.'
  const withRationale = (text: string) =>
    renderList([
      { item: card(PRIV_ITEM, ids.testCasePriv), ref: ref(ids.testCasePriv, 'WSTG-ATHZ-03', 'Priv esc', text) },
    ])

  it('reads as "Rationale: <sentence>" however long the sentence is', () => {
    withRationale(LONG)
    const why = screen.getByTestId('chain-why')
    expect(why).toHaveTextContent(`Rationale: ${LONG}`)
    expect(why.querySelector('.chain-why-label')).toHaveTextContent('Rationale:')
  })

  it('puts the label and the sentence in separate elements', () => {
    // This is what gives the sentence its own column. Inline, line two wraps back
    // under the label and the pair reads as one block of grey.
    withRationale(LONG)
    const why = screen.getByTestId('chain-why')
    const label = why.querySelector('.chain-why-label')!
    const text = why.querySelector('.chain-why-text')!

    expect(label.textContent).toBe('Rationale:')
    expect(text.textContent).toBe(LONG)
    // Neither does the other's job.
    expect(label.textContent).not.toContain('Database access')
    expect(text.textContent).not.toContain('Rationale')
  })

  it('holds up at one line and at several', () => {
    for (const text of ['Short one.', LONG]) {
      cleanup()
      withRationale(text)
      const why = screen.getByTestId('chain-why')
      expect(why.querySelector('.chain-why-label')).toHaveTextContent('Rationale:')
      expect(why.querySelector('.chain-why-text')).toHaveTextContent(text)
    }
  })
})

describe('the stylesheet sets the rationale as a labelled note, not a grey lump', () => {
  const rule = cssRule

  it('gives the sentence its own column, so wrapped lines line up', () => {
    // The label must not sit inline in the sentence: with 43 of 45 rationales
    // wrapping, line two running back under the label is the normal case.
    expect(rule('.chain-why')).toMatch(/display:\s*flex/)
    expect(rule('.chain-why .chain-why-text')).toMatch(/flex:\s*1/)
    expect(rule('.chain-why .chain-why-label')).toMatch(/flex:\s*0 0 auto/)
  })

  it('keeps the label in the body face — the face was the clash, not the label', () => {
    // The original defect was the stencil face mid-sentence. Now that the label is
    // its own column, a small tracked micro-label is fine; a second FACE is not.
    const label = rule('.chain-why .chain-why-label')
    expect(label).not.toMatch(/font-family/)
    expect(rule('.chain-why .chain-why-text')).not.toMatch(/font-family/)
  })

  it('separates label from sentence on more than colour', () => {
    // The two used to be near-identical greys, which is what read as one lump.
    const label = rule('.chain-why .chain-why-label')
    expect(label).toMatch(/font-size:\s*10px/)
    expect(label).toMatch(/font-weight:\s*700/)
    expect(label).toMatch(/text-transform:\s*uppercase/)
    expect(label).toMatch(/letter-spacing/)
    expect(label).toMatch(/color:\s*var\(--text-muted\)/)
    // …and the sentence is the brighter of the two: it is the content.
    expect(rule('.chain-why .chain-why-text')).toMatch(/color:\s*var\(--text-secondary\)/)
  })

  it('gives the sentence room to be read', () => {
    expect(rule('.chain-why .chain-why-text')).toMatch(/line-height:\s*1\.[6-9]/)
    // Breathing room above, so the note is not crowding the finding it belongs to.
    const margin = /margin:\s*(\d+)px/.exec(rule('.chain-why'))
    expect(margin, '.chain-why has no top margin').toBeTruthy()
    expect(Number(margin![1])).toBeGreaterThanOrEqual(10)
  })

  it('lets the sentence run to the card edge, capping its width nowhere', () => {
    // A measure here left the right half of every suggestion empty: the entry
    // already has a column, and that column is what should decide where a line
    // breaks. Worse, the font-size lives on the child, so a `ch` cap resolved
    // against the inherited 14px and came out narrower than it read.
    for (const selector of ['.chain-why', '.chain-why .chain-why-text']) {
      const body = rule(selector)
      expect(body, `${selector} caps the sentence width`).not.toMatch(/max-width/)
      // `width:` on its own — min-width: 0 is the flex-shrink idiom, not a cap.
      expect(body, `${selector} fixes the sentence width`).not.toMatch(/(^|[\s;])width:/)
    }
    // The sentence takes whatever the entry's column gives it.
    expect(rule('.chain-why .chain-why-text')).toMatch(/flex:\s*1/)
    expect(rule('.chain-why .chain-why-text')).toMatch(/min-width:\s*0/)
  })
})
