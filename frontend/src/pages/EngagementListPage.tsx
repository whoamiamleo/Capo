import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import type { EngagementType } from '../api/types'
import { useMe } from '../hooks/auth'
import { useCreateEngagement, useEngagements } from '../hooks/data'
import { engagementTypeLabel } from '../lib/engagementType'
import { EngagementStatusBadge } from '../components/EngagementStatusControl'
import { ErrorBanner, Spinner } from '../components/ui'

const ENGAGEMENT_TYPES: EngagementType[] = [
  'web_app',
  'api',
  'mobile_app',
  'external_network',
  'internal_network',
  'cloud',
  'thick_client',
  'red_team',
]

export function EngagementListPage() {
  const navigate = useNavigate()
  const me = useMe()
  const engagements = useEngagements()
  const create = useCreateEngagement()
  const [clientName, setClientName] = useState('')
  const [type, setType] = useState<EngagementType>('web_app')

  // Leads/admins/root may create engagements; consultants only work assigned ones.
  const canCreate =
    me.data?.role === 'lead' || me.data?.role === 'admin' || me.data?.role === 'root'

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    create.mutate(
      { client_name: clientName, engagement_type: type },
      {
        onSuccess: (eng) => {
          setClientName('')
          navigate(`/engagements/${eng.id}`)
        },
      },
    )
  }

  return (
    <div className="stack">
      <h1 style={{ marginBottom: 0 }}>Engagements</h1>

      {canCreate && (
        <section className="panel">
          <h2 style={{ marginTop: 0, fontSize: 16 }}>New engagement</h2>
          <form className="row" style={{ flexWrap: 'wrap', alignItems: 'flex-end' }} onSubmit={submit}>
            <div style={{ flex: 2, minWidth: 200 }}>
              <label htmlFor="client_name">Client name</label>
              <input
                id="client_name"
                value={clientName}
                onChange={(e) => setClientName(e.target.value)}
                required
              />
            </div>
            <div style={{ flex: 1, minWidth: 160 }}>
              <label htmlFor="engagement_type">Type</label>
              <select
                id="engagement_type"
                value={type}
                onChange={(e) => setType(e.target.value as EngagementType)}
              >
                {ENGAGEMENT_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {engagementTypeLabel(t)}
                  </option>
                ))}
              </select>
            </div>
            <button className="primary" type="submit" disabled={create.isPending}>
              {create.isPending ? 'Creating…' : 'Create'}
            </button>
          </form>
          <ErrorBanner error={create.error} />
        </section>
      )}

      {engagements.isLoading && <Spinner />}
      <ErrorBanner error={engagements.error} />

      {engagements.data && engagements.data.length === 0 && (
        <p className="muted">
          {canCreate
            ? 'No engagements yet. Create one above to get started.'
            : 'No engagements assigned yet.'}
        </p>
      )}

      <div className="grid-cards">
        {engagements.data?.map((eng) => (
          <Link
            key={eng.id}
            to={`/engagements/${eng.id}`}
            className="panel"
            style={{ textDecoration: 'none', color: 'inherit' }}
          >
            <div className="spread">
              <strong>{eng.client_name}</strong>
              <EngagementStatusBadge status={eng.status} />
            </div>
            <p className="muted" data-testid="engagement-type" style={{ margin: '6px 0 0' }}>
              {engagementTypeLabel(eng.engagement_type)}
            </p>
          </Link>
        ))}
      </div>
    </div>
  )
}
