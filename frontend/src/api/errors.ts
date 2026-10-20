export type ApiErrorKind =
  | 'network' // fetch itself failed
  | 'unreachable' // dev proxy could not reach the backend (502/503/504)
  | 'not_found' // 404
  | 'validation' // 422, or input rejected before sending
  | 'client' // any other 4xx
  | 'server' // 5xx
  | 'backend' // HTTP 200 carrying {error}
  | 'schema' // response does not match the expected shape

export class ApiError extends Error {
  readonly kind: ApiErrorKind
  readonly status?: number

  constructor(kind: ApiErrorKind, message: string, status?: number) {
    super(message)
    this.name = 'ApiError'
    this.kind = kind
    this.status = status
  }
}

export const isApiError = (e: unknown): e is ApiError => e instanceof ApiError

/** Best human-readable message for anything thrown by the API layer. */
export const errorMessage = (e: unknown): string =>
  e instanceof Error ? e.message : 'Something went wrong'
