// Thin fetch wrapper for the same-origin API.
//
// `credentials: 'include'` sends the httpOnly session cookie set by the backend
// on login. The JWT is never read or stored by JavaScript — there is nothing to
// keep in localStorage; the browser attaches the cookie automatically.

const BASE = '/api/v1'

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    // The parsed response body, so callers can read structured error detail
    // (e.g. the import in-use-conflict preview on a 409).
    public body?: unknown,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

function messageFromBody(status: number, body: unknown, fallback: string): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string') return detail
    // Structured detail (e.g. a conflict preview) may carry a human message.
    if (
      detail &&
      typeof detail === 'object' &&
      'message' in detail &&
      typeof (detail as { message: unknown }).message === 'string'
    ) {
      return (detail as { message: string }).message
    }
    if (Array.isArray(detail)) return 'Validation error'
  }
  return fallback || `Request failed (${status})`
}

async function handle<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T
  const text = await res.text()
  let parsed: unknown
  try {
    parsed = text ? JSON.parse(text) : undefined
  } catch {
    parsed = undefined
  }
  if (!res.ok) {
    throw new ApiError(res.status, messageFromBody(res.status, parsed, res.statusText), parsed)
  }
  return parsed as T
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = {
    method,
    credentials: 'include',
    headers: { Accept: 'application/json' },
  }
  if (body !== undefined) {
    init.headers = { ...init.headers, 'Content-Type': 'application/json' }
    init.body = JSON.stringify(body)
  }
  return handle<T>(await fetch(BASE + path, init))
}

async function upload<T>(path: string, form: FormData): Promise<T> {
  // No Content-Type header: the browser sets multipart/form-data with its boundary.
  return handle<T>(
    await fetch(BASE + path, {
      method: 'POST',
      credentials: 'include',
      headers: { Accept: 'application/json' },
      body: form,
    }),
  )
}

export const api = {
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body),
  put: <T>(path: string, body?: unknown) => request<T>('PUT', path, body),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body),
  del: <T>(path: string) => request<T>('DELETE', path),
  upload: <T>(path: string, form: FormData) => upload<T>(path, form),
}
