import type { ChainSuggestion } from '../lib/chain'
import { StatusBadge } from './ui'

interface Props {
  /** The target cards this finding chains to, in authored order. */
  suggestions: ChainSuggestion[]
  /** Navigate the board to a suggested test case's card. */
  onGoTo: (itemId: string) => void
}

/**
 * What a Pwned finding suggests looking at next.
 *
 * Each entry points at the target test case's ONE card — it is a pointer, not a
 * copy, and not a new finding: the card already exists in its own category with
 * its own state, and "Go to" navigates there. A chain is therefore walked one hop
 * at a time between single cards, to any depth, and a test case chained to from
 * several sources shows up in several of these lists while still being one card.
 *
 * The rationale rides along on each entry because this is where the tester
 * decides whether the hop is worth taking — and it is per-edge, so it belongs to
 * the suggestion rather than to the target card, which may be suggested by
 * several sources for entirely different reasons.
 */
export function ChainSuggestions({ suggestions, onGoTo }: Props) {
  if (suggestions.length === 0) return null

  return (
    <section className="unlocked" data-testid="chain-suggestions">
      {/* No count: the numbered entries below already carry it. */}
      <h4 className="unlocked-head">Chain suggestions</h4>
      <ol className="unlocked-list">
        {suggestions.map(({ item, ref }, i) => {
          const label = ref.external_id || ref.name

          return (
            <li key={item.id} className="unlocked-entry" data-testid="chain-suggestion">
              {/* The <ol> already conveys position to assistive tech; this is the
                  visible counterpart for a list rendered without markers. */}
              <span className="unlocked-num" aria-hidden>
                {i + 1}
              </span>
              {/* The identity and the controls share the top row; the rationale sits
                  BELOW that row rather than beside it, so the sentence gets the whole
                  entry to wrap in instead of only the strip left of the buttons. */}
              <div className="unlocked-body">
                <div className="unlocked-entry-head">
                  <div className="unlocked-main">
                    <div className="code">{ref.external_id ?? '—'}</div>
                    <div className="unlocked-name">{ref.name}</div>
                  </div>
                  <div className="unlocked-actions">
                    <StatusBadge status={item.status} />
                    <button
                      type="button"
                      className="unlocked-goto"
                      aria-label={`Go to ${label}`}
                      onClick={() => onGoTo(item.id)}
                    >
                      Go to
                    </button>
                  </div>
                </div>
                {ref.rationale && (
                  // Label and sentence are separate columns, not one run of text:
                  // most rationales wrap, and a bare inline label lets line two run
                  // back underneath it, which is what made the whole thing read as
                  // a single grey block.
                  <p className="chain-why" data-testid="chain-why">
                    <span className="chain-why-label">Rationale:</span>{' '}
                    <span className="chain-why-text">{ref.rationale}</span>
                  </p>
                )}
              </div>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
