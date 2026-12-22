export class ApiError extends Error {
  public status: number;
  public details?: unknown;

  constructor(status: number, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.details = details;
  }
}

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  (process.env.NODE_ENV === "production" ? "" : "http://127.0.0.1:8000");

interface RequestOptions extends RequestInit {
  params?: Record<string, string | number | boolean | undefined | null>;
}

export async function apiClient<T>(
  endpoint: string,
  options: RequestOptions = {}
): Promise<T> {
  const { params, headers, signal, ...customConfig } = options;
  if (!API_BASE && !endpoint.startsWith("http")) {
    throw new ApiError(503, "The backend API address is not configured.");
  }

  let urlString = endpoint.startsWith("http")
    ? endpoint
    : `${API_BASE.replace(/\/$/, "")}/${endpoint.replace(/^\//, "")}`;

  if (params) {
    const url = new URL(urlString);
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") {
        url.searchParams.set(key, String(value));
      }
    });
    urlString = url.toString();
  }

  const config: RequestInit = {
    method: options.method || "GET",
    headers: {
      ...(typeof options.body === "string" ? { "Content-Type": "application/json" } : {}),
      ...headers,
    },
    ...customConfig,
    signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(25_000)]) : AbortSignal.timeout(25_000),
  };

  let response: Response;
  try {
    response = await fetch(urlString, config);
  } catch (error) {
    if (config.signal?.aborted && !signal?.aborted) {
      throw new ApiError(504, "The backend is taking longer to respond. Try again shortly.");
    }
    throw error;
  }

  if (!response.ok) {
    let errorMessage = `HTTP error ${response.status}: ${response.statusText}`;
    let errorDetails: unknown = null;
    try {
      errorDetails = await response.json();
      if (errorDetails && typeof errorDetails === "object" && "detail" in errorDetails) {
        errorMessage = String((errorDetails as { detail: unknown }).detail);
      }
    } catch {
      // Body is not JSON
    }
    throw new ApiError(response.status, errorMessage, errorDetails);
  }

  return response.json() as Promise<T>;
}
