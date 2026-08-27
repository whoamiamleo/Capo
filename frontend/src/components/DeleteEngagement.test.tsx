import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { DeleteEngagement } from './DeleteEngagement'
import { installFetchMock } from '../test/mockFetch'
import { renderWithProviders } from '../test/utils'

const EID = 'eng-del-1'

function renderUnderRouter() {
  return renderWithProviders(
    <Routes>
      <Route path="/board" element={<DeleteEngagement engagementId={EID} name="AcmeCorp" />} />
      <Route path="/engagements" element={<div>ENGAGEMENT LIST</div>} />
    </Routes>,
    { route: '/board' },
  )
}

describe('DeleteEngagement (type-to-confirm)', () => {
  it('enables delete only on an exact name match, then deletes and navigates away', async () => {
    const fetchMock = installFetchMock([
      { method: 'DELETE', url: `/api/v1/engagements/${EID}`, status: 204 },
    ])
    const user = userEvent.setup()
    renderUnderRouter()

    await user.click(screen.getByRole('button', { name: 'Delete engagement' }))
    const confirmBtn = screen.getByRole('button', { name: 'Delete this engagement' })

    // Disabled with empty / mismatched text.
    expect(confirmBtn).toBeDisabled()
    await user.type(screen.getByLabelText(/Type/), 'Acme')
    expect(confirmBtn).toBeDisabled()
    await user.type(screen.getByLabelText(/Type/), 'Corp') // now "AcmeCorp"
    expect(confirmBtn).toBeEnabled()

    await user.click(confirmBtn)
    await waitFor(() => {
      const del = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'DELETE' && String(url).endsWith(`/engagements/${EID}`),
      )
      expect(del).toBeTruthy()
    })
    // Navigated to the engagement list on success.
    expect(await screen.findByText('ENGAGEMENT LIST')).toBeInTheDocument()
  })

  it('does not delete when the typed name is wrong', async () => {
    const fetchMock = installFetchMock([
      { method: 'DELETE', url: `/api/v1/engagements/${EID}`, status: 204 },
    ])
    const user = userEvent.setup()
    renderUnderRouter()

    await user.click(screen.getByRole('button', { name: 'Delete engagement' }))
    await user.type(screen.getByLabelText(/Type/), 'wrong-name')
    expect(screen.getByRole('button', { name: 'Delete this engagement' })).toBeDisabled()
    // No DELETE was issued.
    expect(
      fetchMock.mock.calls.some(([, init]) => init?.method === 'DELETE'),
    ).toBe(false)
  })
})
