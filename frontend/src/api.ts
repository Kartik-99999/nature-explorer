import type {
  ConfigResponse,
  GeometryResolutionResult,
  SearchRequestPayload,
  SearchResponse,
} from './types';

export interface ApiErrorDetails {
  detail?: string;
  offline_index_available?: boolean;
  within_offline_coverage?: boolean;
  coverage_status?: string | null;
  fallback_reason?: string | null;
  hybrid_routing?: boolean;
}

export class ApiRequestError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details?: ApiErrorDetails;

  constructor(
    message: string,
    code = 'API_ERROR',
    status = 500,
    details?: ApiErrorDetails,
  ) {
    super(message);
    this.name = 'ApiRequestError';
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

async function parseJsonOrThrow<T>(response: Response): Promise<T> {
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw new ApiRequestError(
      `Server returned unexpected status ${response.status}`,
      'INVALID_RESPONSE',
      response.status,
    );
  }

  if (!response.ok) {
    const errObj = (
      data as { error?: { code?: string; message?: string; details?: ApiErrorDetails } }
    )?.error;
    throw new ApiRequestError(
      errObj?.message ?? `Request failed with status ${response.status}`,
      errObj?.code ?? 'REQUEST_FAILED',
      response.status,
      errObj?.details,
    );
  }

  return data as T;
}

export async function fetchConfig(): Promise<ConfigResponse> {
  const res = await fetch('/api/config', {
    headers: { Accept: 'application/json' },
  });
  return parseJsonOrThrow<ConfigResponse>(res);
}

export async function runNatureSearch(
  payload: SearchRequestPayload,
): Promise<SearchResponse> {
  const res = await fetch('/api/search', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow<SearchResponse>(res);
}

export async function resolveUncertainGeometry(params: {
  osm_type: string;
  osm_id: number;
  query_lat: number;
  query_lon: number;
  radius_km: number;
  bounds?: [number, number, number, number];
}): Promise<GeometryResolutionResult> {
  const res = await fetch('/api/geometry/resolve', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(params),
  });
  return parseJsonOrThrow<GeometryResolutionResult>(res);
}
