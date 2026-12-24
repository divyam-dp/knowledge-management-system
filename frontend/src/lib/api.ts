
const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  "http://localhost:8001/api/v1";

interface ApiRequestOptions {
  method?: string;
  token?: string | null;
  body?: BodyInit | null;
  headers?: HeadersInit;
  signal?: AbortSignal;
}

export class ApiError extends Error {
  status: number;
  data: unknown;

  constructor(message: string, status: number, data?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.data = data;
  }
}

function buildHeaders(options: ApiRequestOptions): Headers {
  const headers = new Headers(options.headers);

  if (options.token) {
    headers.set("Authorization", `Bearer ${options.token}`);
  }

  if (
    options.body != null &&
    !(options.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }

  return headers;
}

async function parseError(response: Response): Promise<ApiError> {
  let data: unknown;

  try {
    data = await response.json();
  } catch {
    data = await response.text().catch(() => "");
  }

  let message = `Request failed with status ${response.status}.`;

  if (data && typeof data === "object") {
    const detail = (data as { detail?: unknown }).detail;

    if (typeof detail === "string") {
      message = detail;
    } else if (Array.isArray(detail)) {
      message = detail
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String(item.msg)
            : String(item)
        )
        .join(", ");
    }
  }

  return new ApiError(message, response.status, data);
}

export async function apiRequest<T>(
  endpoint: string,
  options: ApiRequestOptions = {}
): Promise<T> {
  const response = await fetch(
    `${API_BASE_URL}${endpoint.startsWith("/") ? endpoint : `/${endpoint}`}`,
    {
      method: options.method ?? "GET",
      headers: buildHeaders(options),
      body: options.body,
      signal: options.signal,
      cache: "no-store",
    }
  );

  if (!response.ok) {
    throw await parseError(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") ?? "";

  if (!contentType.includes("application/json")) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export async function apiRequestBlob(
  endpoint: string,
  options: ApiRequestOptions = {}
): Promise<Blob> {
  const response = await fetch(
    `${API_BASE_URL}${endpoint.startsWith("/") ? endpoint : `/${endpoint}`}`,
    {
      method: options.method ?? "GET",
      headers: buildHeaders(options),
      body: options.body,
      signal: options.signal,
      cache: "no-store",
    }
  );

  if (!response.ok) {
    throw await parseError(response);
  }

  return response.blob();
}
