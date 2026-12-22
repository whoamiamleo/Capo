import { useCallback, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { chainSuggestionsFor, indexItemsByTestCase } from '../lib/chain'
import { groupByCategory } from '../lib/grouping'
import { scrollToAnchor } from '../lib/scroll'
import { useMe } from '../hooks/auth'
import {
  useBootstrap,
  useCoverageItems,
  useCoverageSummary,
  useEngagement,
  useMembers,
  useMethodologies,
  useNotesPolicy,
  useTestCaseMap,
  useUpdateCoverageItem,
} from '../hooks/data'
import { useCoverageSocket } from '../hooks/useCoverageSocket'
import { engagementTypeLabel } from '../lib/engagementType'
import { EngagementStatusControl } from '../components/EngagementStatusControl'
import { ChainSuggestions } from '../components/ChainSuggestions'
import { CoverageItemRow } from '../components/CoverageItemRow'
import { DeleteEngagement } from '../components/DeleteEngagement'
import { MembersPanel } from '../components/MembersPanel'
import { SummaryPanel } from '../components/SummaryPanel'
import { ErrorBanner, Spinner } from '../components/ui'

// Engagement ids are UUIDs. Anything else in the address is not one, so it is
// answered here without sending it to the API.
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export function CoverageBoardPage() {
  const { id = '' } = useParams()
  if (!UUID_RE.test(id)) {
    return (
      <div className="stack">
        <p role="alert">There is no engagement at this address.</p>
        <Link to="/engagements">← Back to engagements</Link>
      </div>
    )
  }
  return <CoverageBoard id={id} />
}

function CoverageBoard({ id }: { id: string }) {
  const me = useMe()
  const engagement = useEngagement(id)
  const items = useCoverageItems(id)
  const summary = useCoverageSummary(id)
  const testCaseMap = useTestCaseMap()
  const methodologies = useMethodologies()
  const update = useUpdateCoverageItem(id)
  const bootstrap = useBootstrap(id)
  // No live channel once access is gone (the engagement query errors).
  const socket = useCoverageSocket(id, { enabled: !engagement.error })
  const notesPolicy = useNotesPolicy().data
  const membersQ = useMembers(id)

  const [methodologyId, setMethodologyId] = useState('')

  const coverageItems = useMemo(() => items.data ?? [], [items.data])

  // The board is simply every bootstrapped test case, one card each, in
  // methodology order. There is nothing else to render: chains suggest, they do
  // not duplicate.
  const groups = useMemo(
    () => groupByCategory(coverageItems, testCaseMap.data),
    [coverageItems, testCaseMap.data],
  )

  // Resolves a chain edge's target test case to its single card.
  const itemByTestCase = useMemo(() => indexItemsByTestCase(coverageItems), [coverageItems])

  const goToItem = useCallback((itemId: string) => scrollToAnchor(`board-item-${itemId}`), [])

  if (engagement.isLoading) return <Spinner label="Loading engagement…" />
  if (engagement.error) {
    return (
      <div className="stack">
        <ErrorBanner error={engagement.error} />
        <Link to="/engagements">← Back to engagements</Link>
      </div>
    )
  }

  const currentUserId = me.data?.id ?? ''
  // Bootstrapping is a manager action (owner, granted manager, or instance
  // admin/root). Mirrors the server gate, which remains the enforcement point.
  const myMembership = (membersQ.data ?? []).find((m) => m.user_id === currentUserId)
  const canManage =
    me.data?.role === 'admin' ||
    me.data?.role === 'root' ||
    currentUserId === engagement.data?.created_by ||
    (myMembership?.is_manager ?? false)
  const chosenMethodology = methodologyId || methodologies.data?.[0]?.id || ''

  return (
    <div className="stack">
      <div className="spread">
        <div>
          <Link to="/engagements" className="muted">
            ← Engagements
          </Link>
          <h1 style={{ margin: '4px 0 0' }}>{engagement.data?.client_name}</h1>
          {engagement.data && (
            <div className="row" style={{ gap: 8, marginTop: 6, flexWrap: 'wrap' }}>
              <span className="badge not_started" data-testid="engagement-type">
                {engagementTypeLabel(engagement.data.engagement_type)}
              </span>
              <EngagementStatusControl
                engagementId={id}
                status={engagement.data.status}
                ownerId={engagement.data.created_by ?? null}
                currentUserId={currentUserId}
                currentUserRole={me.data?.role}
              />
            </div>
          )}
        </div>
        <span className="row" style={{ gap: 6 }} title={socket.connected ? 'Live' : 'Reconnecting…'}>
          <span className={`live-dot ${socket.connected ? 'on' : ''}`} />
          <span className="muted" style={{ fontSize: 13 }}>
            {socket.connected ? 'Live' : 'Offline'}
          </span>
        </span>
      </div>

      {summary.data && <SummaryPanel summary={summary.data} />}

      <MembersPanel
        engagementId={id}
        ownerId={engagement.data?.created_by ?? null}
        currentUserId={currentUserId}
        currentUserRole={me.data?.role}
      />

      <section className="panel stack">
        <h2 style={{ margin: 0, fontSize: 16 }}>Coverage board</h2>
        {socket.chainEvents[0] && (
          <div className="banner" role="status">
            Live: confirming{' '}
            <strong>
              {socket.chainEvents[0].source.external_id
                ? `${socket.chainEvents[0].source.external_id} ${socket.chainEvents[0].source.name}`
                : socket.chainEvents[0].source.name}
            </strong>{' '}
            surfaced {socket.chainEvents[0].suggestions.length} related test
            {socket.chainEvents[0].suggestions.length === 1 ? '' : 's'}.
          </div>
        )}
        <ErrorBanner error={items.error || update.error} />

        {items.isLoading && <Spinner />}

        {items.data && items.data.length === 0 && !canManage && (
          <p className="muted">
            No coverage items yet. Ask an engagement manager to bootstrap it against a
            methodology.
          </p>
        )}

        {items.data && items.data.length === 0 && canManage && (
          <div className="stack">
            <p className="muted">
              No coverage items yet. Bootstrap this engagement against a methodology to
              generate its full test-case set.
            </p>
            <div className="row" style={{ gap: 8 }}>
              <select
                aria-label="Methodology"
                value={chosenMethodology}
                onChange={(e) => setMethodologyId(e.target.value)}
                style={{ width: 'auto' }}
              >
                {methodologies.data?.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} v{m.version}
                  </option>
                ))}
              </select>
              <button
                className="primary"
                disabled={!chosenMethodology || bootstrap.isPending}
                onClick={() => bootstrap.mutate(chosenMethodology)}
              >
                {bootstrap.isPending ? 'Bootstrapping…' : 'Bootstrap coverage'}
              </button>
            </div>
            <ErrorBanner error={bootstrap.error || methodologies.error} />
          </div>
        )}

        {groups.map((group) => (
          <div className="cov-category" key={group.category}>
            <h3>{group.category}</h3>
            {group.items.map(({ item, testCase }) => {
              // Only a Pwned finding suggests anything, and only its IMMEDIATE
              // next hops — each pointing at that test case's single card.
              const suggestions = item.chaining_flag
                ? chainSuggestionsFor(testCase, itemByTestCase)
                : []

              return (
                <div id={`board-item-${item.id}`} key={item.id} className="board-row">
                  <CoverageItemRow
                    item={item}
                    testCase={testCase}
                    currentUserId={currentUserId}
                    pending={update.pendingIds.has(item.id)}
                    onUpdate={(patch) => update.mutate({ id: item.id, patch })}
                    notesPolicy={notesPolicy}
                    suggestions={
                      suggestions.length > 0 ? (
                        <ChainSuggestions suggestions={suggestions} onGoTo={goToItem} />
                      ) : undefined
                    }
                  />
                </div>
              )
            })}
          </div>
        ))}
      </section>

      {engagement.data &&
        (currentUserId === engagement.data.created_by ||
          me.data?.role === 'admin' ||
          me.data?.role === 'root') && (
          <DeleteEngagement engagementId={id} name={engagement.data.client_name} />
        )}
    </div>
  )
}
