import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../api/client'
import { auth } from '../api/endpoints'
import { queryKeys } from '../lib/queryClient'

/** Current principal. A 401 means "not logged in" — surfaced as `data === null`. */
export function useMe() {
  return useQuery({
    queryKey: queryKeys.me,
    queryFn: async () => {
      try {
        return await auth.me()
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return null
        throw err
      }
    },
    retry: false,
    staleTime: 30_000,
  })
}

export function useLogin() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (input: { email: string; password: string }) =>
      auth.login(input.email, input.password),
    // Start from an empty cache: whatever an earlier user of this tab left behind
    // (engagements, notes, member emails) must not show for the next one.
    onSuccess: (user) => {
      qc.clear()
      qc.setQueryData(queryKeys.me, user)
    },
  })
}

export function useRegister() {
  return useMutation({
    mutationFn: auth.register,
  })
}

export function useResendVerification() {
  return useMutation({
    mutationFn: (email: string) => auth.resendVerification(email),
  })
}

export function useRequestPasswordReset() {
  return useMutation({
    mutationFn: (email: string) => auth.requestPasswordReset(email),
  })
}

export function useConfirmPasswordReset() {
  return useMutation({
    mutationFn: auth.confirmPasswordReset,
  })
}

export function useChangePassword() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: auth.changePassword,
    // The server bumps token_version and re-issues this session's cookie, so the
    // principal is unchanged but every OTHER session is gone. Refetch rather than
    // assume: if anything about the session did change, the UI should learn it
    // from the server.
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.me }),
  })
}

export function useLogout() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: auth.logout,
    // Settled, not success: a session already ended elsewhere must still leave
    // this tab signed out with nothing cached.
    onSettled: () => {
      qc.clear()
      qc.setQueryData(queryKeys.me, null)
    },
  })
}
