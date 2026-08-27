import { useRef, useState } from 'react'
import {
  useAddRegistrationDomain,
  useAddRegistrationEmail,
  useDeleteMethodology,
  useImportMethodology,
  useInstanceSettings,
  useMethodologiesUsage,
  useRemoveRegistrationDomain,
  useRemoveRegistrationEmail,
  useUpdateCompany,
  useUpdateInstanceSettings,
} from '../hooks/data'
import { ApiError } from '../api/client'
import type { MethodologyImportConflict, MethodologyImportResult } from '../api/types'
import { ErrorBanner, Spinner } from '../components/ui'

// Light client-side pre-checks for immediate feedback. The server is authoritative
// (it validates + normalizes with the same logic registration uses).
function looksLikeDomain(value: string): boolean {
  const v = value.trim()
  return v.length > 0 && /^[^\s@/]+\.[^\s@/]+$/.test(v)
}

function looksLikeEmail(value: string): boolean {
  const v = value.trim()
  return v.length > 0 && /^[^\s@]+@[^\s@/]+\.[^\s@/]+$/.test(v)
}

/**
 * Instance settings — root only (route-guarded; the server enforces root on every
 * settings endpoint and is the authoritative boundary). The notes-policy toggle
 * and the registration allowlists (email domains + explicit addresses). Both
 * allowlists are managed as discrete entries (add/remove one at a time), each
 * validated + normalized server-side — no free-text blob. Registration is allowed
 * when an email matches an allowed domain OR is an explicitly allowed address;
 * with both empty, registration is closed.
 */
export function SettingsPage() {
  const settingsQ = useInstanceSettings()
  const update = useUpdateInstanceSettings()
  const updateCompany = useUpdateCompany()
  const addDomain = useAddRegistrationDomain()
  const removeDomain = useRemoveRegistrationDomain()
  const addEmail = useAddRegistrationEmail()
  const removeEmail = useRemoveRegistrationEmail()
  const data = settingsQ.data
  const enabled = data?.notes_policy_enabled ?? false
  const domains = data?.allowed_registration_domains ?? []
  const emails = data?.allowed_registration_emails ?? []

  const [newDomain, setNewDomain] = useState('')
  const [domainError, setDomainError] = useState<string | null>(null)
  const [newEmail, setNewEmail] = useState('')
  const [emailError, setEmailError] = useState<string | null>(null)
  // Draft overlays the server value: null → show the saved company; a string →
  // the in-progress edit. Reset to null on save so it re-syncs to the server.
  const [companyDraft, setCompanyDraft] = useState<string | null>(null)
  const [companyError, setCompanyError] = useState<string | null>(null)
  const companyValue = companyDraft ?? data?.company ?? ''

  const submitCompany = (e: React.FormEvent) => {
    e.preventDefault()
    const candidate = companyValue.trim()
    if (!candidate) {
      setCompanyError('Company name must not be empty.')
      return
    }
    if (candidate.length > 255) {
      setCompanyError('Company name must be at most 255 characters.')
      return
    }
    setCompanyError(null)
    updateCompany.mutate(candidate, { onSuccess: () => setCompanyDraft(null) })
  }

  // --- Methodology import -----------------------------------------------------
  const importMethodology = useImportMethodology()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [importFile, setImportFile] = useState<File | null>(null)
  const [importResult, setImportResult] = useState<MethodologyImportResult | null>(null)
  const [importConflict, setImportConflict] = useState<MethodologyImportConflict | null>(null)
  const [importError, setImportError] = useState<string | null>(null)

  const resetImportFeedback = () => {
    setImportResult(null)
    setImportConflict(null)
    setImportError(null)
  }

  // --- Manage methodologies (list + delete) ----------------------------------
  const methodologiesQ = useMethodologiesUsage()
  const deleteMethodology = useDeleteMethodology()
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const runDelete = (id: string) => {
    setDeleteError(null)
    deleteMethodology.mutate(id, {
      onSuccess: () => setConfirmDeleteId(null),
      onError: (err) => {
        setConfirmDeleteId(null)
        setDeleteError(err instanceof Error ? err.message : 'Delete failed')
      },
    })
  }

  const runImport = (confirm: boolean) => {
    if (!importFile) return
    resetImportFeedback()
    importMethodology.mutate(
      { file: importFile, confirm },
      {
        onSuccess: (res) => {
          setImportResult(res)
          setImportConflict(null)
          setImportFile(null)
          if (fileInputRef.current) fileInputRef.current.value = ''
        },
        onError: (err) => {
          // A 409 carries the in-use conflict preview: surface it and require confirm.
          if (err instanceof ApiError && err.status === 409) {
            const detail = (err.body as { detail?: MethodologyImportConflict } | undefined)
              ?.detail
            if (detail?.requires_confirmation) {
              setImportConflict(detail)
              return
            }
          }
          setImportError(err instanceof Error ? err.message : 'Import failed')
        },
      },
    )
  }

  const submitDomain = (e: React.FormEvent) => {
    e.preventDefault()
    const candidate = newDomain.trim()
    if (!looksLikeDomain(candidate)) {
      setDomainError('Enter a bare domain like example.com.')
      return
    }
    if (domains.some((d) => d.toLowerCase() === candidate.toLowerCase())) {
      setDomainError('That domain is already in the list.')
      return
    }
    setDomainError(null)
    addDomain.mutate(candidate, { onSuccess: () => setNewDomain('') })
  }

  const submitEmail = (e: React.FormEvent) => {
    e.preventDefault()
    const candidate = newEmail.trim()
    if (!looksLikeEmail(candidate)) {
      setEmailError('Enter a full email address like contractor@example.com.')
      return
    }
    if (emails.some((m) => m.toLowerCase() === candidate.toLowerCase())) {
      setEmailError('That email is already in the list.')
      return
    }
    setEmailError(null)
    addEmail.mutate(candidate, { onSuccess: () => setNewEmail('') })
  }

  return (
    <div className="stack">
      <h1 style={{ marginBottom: 0 }}>Settings</h1>
      <ErrorBanner error={settingsQ.error || update.error} />

      {settingsQ.isLoading ? (
        <Spinner />
      ) : (
        <>
          <section className="panel stack" aria-label="Company">
            <div>
              <strong>Company</strong>
              <div className="muted" style={{ fontSize: 13 }}>
                The instance-wide company name, shown in the app header. Capo is
                single-tenant, so this is the one name for the whole deployment.
                Changes take effect immediately (no restart).
              </div>
            </div>
            <form
              className="row"
              style={{ gap: 8, alignItems: 'center' }}
              onSubmit={submitCompany}
            >
              <label htmlFor="company-name" style={{ display: 'none' }}>
                Company name
              </label>
              <input
                id="company-name"
                aria-label="Company name"
                value={companyValue}
                maxLength={255}
                onChange={(e) => {
                  setCompanyDraft(e.target.value)
                  setCompanyError(null)
                }}
                placeholder="Acme Inc"
                style={{ width: 'auto', minWidth: 240 }}
              />
              <button
                className="primary"
                type="submit"
                disabled={
                  updateCompany.isPending ||
                  !companyValue.trim() ||
                  companyValue.trim() === (data?.company ?? '')
                }
              >
                {updateCompany.isPending ? 'Saving…' : 'Save'}
              </button>
            </form>
            {(companyError || updateCompany.error) && (
              <span className="error" style={{ fontSize: 13 }} role="alert">
                {companyError ??
                  (updateCompany.error instanceof Error
                    ? updateCompany.error.message
                    : 'Something went wrong')}
              </span>
            )}
          </section>

          <section className="panel stack" aria-label="Notes policy">
            <div className="spread">
              <div>
                <strong>Notes policy</strong>
                <div className="muted" style={{ fontSize: 13 }}>
                  {enabled
                    ? 'Enforced. Testers are reminded that notes must never contain sensitive data, and must acknowledge the policy before writing notes.'
                    : 'Disabled. Notes are freely writable with no sensitive-data reminder and no acknowledgment.'}
                </div>
                <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
                  Toggling never deletes acknowledgment records. They persist as a
                  forensic trail. Re-enabling re-applies the gate against the current
                  policy version.
                </div>
              </div>
              <label
                className="toggle"
                style={{ margin: 0, display: 'inline-flex', alignItems: 'center', gap: 8 }}
              >
                <input
                  type="checkbox"
                  role="switch"
                  checked={enabled}
                  disabled={update.isPending}
                  onChange={(e) =>
                    data &&
                    update.mutate({
                      notes_policy_enabled: e.target.checked,
                      allowed_registration_domains: data.allowed_registration_domains,
                      allowed_registration_emails: data.allowed_registration_emails,
                    })
                  }
                  style={{ width: 'auto' }}
                />
                <span>{enabled ? 'Enabled' : 'Disabled'}</span>
              </label>
            </div>
          </section>

          <section className="panel stack" aria-label="Registration allowlist">
            <div>
              <strong>Registration allowlist</strong>
              <div className="muted" style={{ fontSize: 13 }}>
                An email may register if its <strong>domain</strong> is on the domain
                list <strong>or</strong> its exact <strong>address</strong> is on the
                email list. Matching is case-insensitive, and a domain does not
                include its subdomains. With both lists empty, registration is closed.
              </div>
            </div>

            <div>
              <div className="muted" style={{ fontSize: 13, marginBottom: 6 }}>
                Allowed email domains. Anyone with an email on one of these can
                register. May be empty.
              </div>
              <ul className="chip-list" aria-label="Allowed domains">
                {domains.map((d) => (
                  <li key={d} className="chip">
                    <span className="code">{d}</span>
                    <button
                      type="button"
                      className="chip-remove"
                      aria-label={`Remove ${d}`}
                      disabled={removeDomain.isPending}
                      title={`Remove ${d}`}
                      onClick={() => removeDomain.mutate(d)}
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>

              <form
                className="row"
                style={{ gap: 8, alignItems: 'center', marginTop: 8 }}
                onSubmit={submitDomain}
              >
                <label htmlFor="new-domain" style={{ display: 'none' }}>
                  Add a registration domain
                </label>
                <input
                  id="new-domain"
                  aria-label="Add a registration domain"
                  value={newDomain}
                  onChange={(e) => {
                    setNewDomain(e.target.value)
                    setDomainError(null)
                  }}
                  placeholder="example.com"
                  style={{ width: 'auto' }}
                />
                <button
                  className="primary"
                  type="submit"
                  disabled={addDomain.isPending || !newDomain.trim()}
                >
                  {addDomain.isPending ? 'Adding…' : 'Add domain'}
                </button>
              </form>
              {(domainError || addDomain.error || removeDomain.error) && (
                <span className="error" style={{ fontSize: 13 }} role="alert">
                  {domainError ??
                    (addDomain.error instanceof Error
                      ? addDomain.error.message
                      : removeDomain.error instanceof Error
                        ? removeDomain.error.message
                        : 'Something went wrong')}
                </span>
              )}
            </div>

            <div>
              <div className="muted" style={{ fontSize: 13, marginBottom: 6 }}>
                Allowed individual addresses. These permit a specific person (e.g. a
                contractor) without allowing their whole domain. May be empty.
              </div>
              <ul className="chip-list" aria-label="Allowed emails">
                {emails.map((m) => (
                  <li key={m} className="chip">
                    <span className="code">{m}</span>
                    <button
                      type="button"
                      className="chip-remove"
                      aria-label={`Remove ${m}`}
                      disabled={removeEmail.isPending}
                      title={`Remove ${m}`}
                      onClick={() => removeEmail.mutate(m)}
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>

              <form
                className="row"
                style={{ gap: 8, alignItems: 'center', marginTop: 8 }}
                onSubmit={submitEmail}
              >
                <label htmlFor="new-email" style={{ display: 'none' }}>
                  Add a registration email
                </label>
                <input
                  id="new-email"
                  aria-label="Add a registration email"
                  value={newEmail}
                  onChange={(e) => {
                    setNewEmail(e.target.value)
                    setEmailError(null)
                  }}
                  placeholder="contractor@example.com"
                  style={{ width: 'auto' }}
                />
                <button
                  className="primary"
                  type="submit"
                  disabled={addEmail.isPending || !newEmail.trim()}
                >
                  {addEmail.isPending ? 'Adding…' : 'Add email'}
                </button>
              </form>
              {(emailError || addEmail.error || removeEmail.error) && (
                <span className="error" style={{ fontSize: 13 }} role="alert">
                  {emailError ??
                    (addEmail.error instanceof Error
                      ? addEmail.error.message
                      : removeEmail.error instanceof Error
                        ? removeEmail.error.message
                        : 'Something went wrong')}
                </span>
              )}
            </div>
          </section>

          <section className="panel stack" aria-label="Import methodology">
            <div>
              <strong>Import methodology</strong>
              <div className="muted" style={{ fontSize: 13 }}>
                Upload a methodology definition (<span className="code">.json</span>).
                It is validated and loaded exactly like the built-in OWASP WSTG seed.
                Re-importing the same name + version <strong>updates</strong> it and
                existing coverage is retained. A new version is added alongside.
                See <span className="code">docs/methodology-format.md</span> for the
                file format.
              </div>
            </div>

            <div className="row" style={{ gap: 8, alignItems: 'center' }}>
              <input
                ref={fileInputRef}
                type="file"
                accept=".json,application/json"
                aria-label="Methodology JSON file"
                onChange={(e) => {
                  setImportFile(e.target.files?.[0] ?? null)
                  resetImportFeedback()
                }}
              />
              <button
                className="primary"
                type="button"
                disabled={!importFile || importMethodology.isPending}
                onClick={() => runImport(false)}
              >
                {importMethodology.isPending ? 'Importing…' : 'Import'}
              </button>
            </div>

            {importConflict && (
              <div
                className="panel stack"
                role="alert"
                style={{ borderColor: 'var(--tone-amber-bd)', gap: 8 }}
              >
                <div style={{ fontSize: 13 }}>{importConflict.message}</div>
                <div className="row" style={{ gap: 8 }}>
                  <button
                    className="primary"
                    type="button"
                    disabled={importMethodology.isPending}
                    onClick={() => runImport(true)}
                  >
                    {importMethodology.isPending ? 'Importing…' : 'Confirm import'}
                  </button>
                  <button type="button" onClick={() => setImportConflict(null)}>
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {importResult && (
              <span role="status" style={{ fontSize: 13 }}>
                ✓ {importResult.status === 'created' ? 'Created' : 'Updated'}{' '}
                <strong>
                  {importResult.name} v{importResult.version}
                </strong>{' '}
                with {importResult.cases} test case(s) and {importResult.chains} chain
                edge(s)
                {importResult.in_use_engagements > 0
                  ? ` (used by ${importResult.in_use_engagements} engagement(s), existing coverage retained)`
                  : ''}
                .
              </span>
            )}

            {importError && (
              <span className="error" style={{ fontSize: 13 }} role="alert">
                {importError}
              </span>
            )}
          </section>

          <section className="panel stack" aria-label="Manage methodologies">
            <div>
              <strong>Manage methodologies</strong>
              <div className="muted" style={{ fontSize: 13 }}>
                Every methodology in the catalogue. A methodology that engagements
                have bootstrapped from cannot be deleted, because their coverage
                depends on it. Transfer or remove those engagements first.
              </div>
            </div>

            {methodologiesQ.isLoading ? (
              <Spinner />
            ) : (methodologiesQ.data?.length ?? 0) === 0 ? (
              <div className="muted" style={{ fontSize: 13 }}>
                No methodologies in the catalogue.
              </div>
            ) : (
              <ul className="stack" aria-label="Methodologies" style={{ listStyle: 'none', padding: 0 }}>
                {methodologiesQ.data?.map((m) => {
                  const inUse = m.engagements_using > 0
                  return (
                    <li key={m.id} className="spread" style={{ alignItems: 'center' }}>
                      <div>
                        <strong>{m.name}</strong>{' '}
                        <span className="badge">v{m.version}</span>{' '}
                        <span className="muted" style={{ fontSize: 13 }}>
                          {m.test_case_count} test case(s)
                          {inUse ? ` · in use by ${m.engagements_using} engagement(s)` : ''}
                        </span>
                      </div>
                      {inUse ? (
                        <button
                          type="button"
                          disabled
                          title={`In use by ${m.engagements_using} engagement(s), cannot be deleted`}
                        >
                          Delete
                        </button>
                      ) : confirmDeleteId === m.id ? (
                        <span className="row" style={{ gap: 8, alignItems: 'center' }}>
                          <span className="muted" style={{ fontSize: 13 }}>
                            Delete {m.name} v{m.version}?
                          </span>
                          <button
                            type="button"
                            className="danger"
                            disabled={deleteMethodology.isPending}
                            onClick={() => runDelete(m.id)}
                            aria-label={`Confirm delete ${m.name} v${m.version}`}
                          >
                            {deleteMethodology.isPending ? 'Deleting…' : 'Confirm delete'}
                          </button>
                          <button type="button" onClick={() => setConfirmDeleteId(null)}>
                            Cancel
                          </button>
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            setDeleteError(null)
                            setConfirmDeleteId(m.id)
                          }}
                          aria-label={`Delete ${m.name} v${m.version}`}
                        >
                          Delete
                        </button>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}

            {deleteError && (
              <span className="error" style={{ fontSize: 13 }} role="alert">
                {deleteError}
              </span>
            )}
            {methodologiesQ.error && !deleteError && (
              <span className="error muted" style={{ fontSize: 13 }}>
                Couldn't load methodologies.
              </span>
            )}
          </section>
        </>
      )}
    </div>
  )
}
