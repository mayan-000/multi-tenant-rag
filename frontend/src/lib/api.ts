import type {
  ChatRequest,
  DemoSwitchRequest,
  DemoTenantInfo,
  DocumentListResponse,
  DocumentResponse,
  HealthResponse,
  LoginRequest,
  MeResponse,
  RegisterRequest,
  StreamDoneEvent,
  StreamErrorEvent,
  StreamTokenEvent,
  StreamTraceEvent,
  TenantMetricsResponse,
  TokenResponse,
} from "./types";

const rawBaseUrl = import.meta.env.VITE_API_BASE_URL;
export const API_BASE_URL: string =
  typeof rawBaseUrl === "string" && rawBaseUrl.trim().length > 0
    ? rawBaseUrl.trim().replace(/\/+$/, "")
    : "http://localhost:8000";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

interface ValidationErrorItem {
  msg?: string;
  loc?: Array<string | number>;
}

interface ErrorPayload {
  detail?: string | ValidationErrorItem[];
  message?: string;
}

async function parseErrorDetail(response: Response): Promise<string> {
  const fallback = `Request failed (${response.status} ${response.statusText || "Error"})`;
  try {
    const contentType = response.headers.get("content-type") ?? "";
    if (!contentType.includes("application/json")) {
      const text = (await response.text()).trim();
      return text || fallback;
    }
    const body = (await response.json()) as ErrorPayload;
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      const messages = body.detail
        .map((item) => {
          const field = item.loc ? item.loc[item.loc.length - 1] : undefined;
          return field && item.msg ? `${String(field)}: ${item.msg}` : item.msg;
        })
        .filter((m): m is string => Boolean(m));
      if (messages.length > 0) {
        return messages.join("; ");
      }
    }
    if (typeof body.message === "string" && body.message.trim()) {
      return body.message;
    }
    return fallback;
  } catch {
    return fallback;
  }
}

export interface ApiFetchOptions extends Omit<RequestInit, "headers"> {
  token?: string | null;
  headers?: Record<string, string>;
}

export async function apiFetch<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<T> {
  const { token, headers = {}, body, ...rest } = options;
  const finalHeaders: Record<string, string> = { ...headers };

  if (token) {
    finalHeaders["Authorization"] = `Bearer ${token}`;
  }
  if (body && !(body instanceof FormData) && !finalHeaders["Content-Type"]) {
    finalHeaders["Content-Type"] = "application/json";
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...rest,
    headers: finalHeaders,
    body,
  });

  if (!response.ok) {
    const detail = await parseErrorDetail(response);
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export function checkHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/health", { method: "GET", signal });
}

export function login(req: LoginRequest): Promise<TokenResponse> {
  return apiFetch<TokenResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export function register(req: RegisterRequest): Promise<TokenResponse> {
  return apiFetch<TokenResponse>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export function fetchMe(token: string, signal?: AbortSignal): Promise<MeResponse> {
  return apiFetch<MeResponse>("/api/v1/auth/me", {
    method: "GET",
    token,
    signal,
  });
}

export function fetchDemoTenants(signal?: AbortSignal): Promise<DemoTenantInfo[]> {
  return apiFetch<DemoTenantInfo[]>("/api/v1/auth/demo-tenants", {
    method: "GET",
    signal,
  });
}

export function switchDemoTenant(req: DemoSwitchRequest): Promise<TokenResponse> {
  return apiFetch<TokenResponse>("/api/v1/auth/demo-switch", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export function listDocuments(
  token: string,
  signal?: AbortSignal,
): Promise<DocumentListResponse> {
  return apiFetch<DocumentListResponse>("/api/v1/documents", {
    method: "GET",
    token,
    signal,
  });
}

export interface UploadDocumentPayload {
  file: File;
  title?: string;
  acl_groups?: string[];
}

export function uploadDocument(
  token: string,
  payload: UploadDocumentPayload,
): Promise<DocumentResponse> {
  const formData = new FormData();
  formData.append("file", payload.file);
  if (payload.title && payload.title.trim()) {
    formData.append("title", payload.title.trim());
  }
  if (payload.acl_groups && payload.acl_groups.length > 0) {
    for (const group of payload.acl_groups) {
      formData.append("acl_groups", group);
    }
  }
  return apiFetch<DocumentResponse>("/api/v1/documents", {
    method: "POST",
    token,
    body: formData,
  });
}

export interface UpdateDocumentPayload {
  file: File;
  title?: string;
}

export function updateDocument(
  token: string,
  docId: string,
  payload: UpdateDocumentPayload,
): Promise<DocumentResponse> {
  const formData = new FormData();
  formData.append("file", payload.file);
  if (payload.title && payload.title.trim()) {
    formData.append("title", payload.title.trim());
  }
  return apiFetch<DocumentResponse>(`/api/v1/documents/${docId}`, {
    method: "PUT",
    token,
    body: formData,
  });
}

export function updateDocumentAcl(
  token: string,
  docId: string,
  aclGroups: string[],
): Promise<DocumentResponse> {
  return apiFetch<DocumentResponse>(`/api/v1/documents/${docId}/acl`, {
    method: "PATCH",
    token,
    body: JSON.stringify({ acl_groups: aclGroups }),
  });
}

export function deleteDocument(
  token: string,
  docId: string,
): Promise<DocumentResponse> {
  return apiFetch<DocumentResponse>(`/api/v1/documents/${docId}`, {
    method: "DELETE",
    token,
  });
}

export function fetchMetrics(
  token: string,
  signal?: AbortSignal,
): Promise<TenantMetricsResponse> {
  return apiFetch<TenantMetricsResponse>("/api/v1/analytics/metrics", {
    method: "GET",
    token,
    signal,
  });
}

export interface StreamChatHandlers {
  onTrace?: (event: StreamTraceEvent) => void;
  onToken?: (event: StreamTokenEvent) => void;
  onDone?: (event: StreamDoneEvent) => void;
  onError?: (event: StreamErrorEvent) => void;
}

function dispatchSseFrame(frame: string, handlers: StreamChatHandlers): void {
  const trimmed = frame.trim();
  if (!trimmed) {
    return;
  }

  let eventName = "message";
  const dataLines: string[] = [];

  for (const rawLine of trimmed.split("\n")) {
    if (rawLine.startsWith(":")) {
      continue;
    }
    if (rawLine.startsWith("event:")) {
      eventName = rawLine.slice(6).trim();
    } else if (rawLine.startsWith("data:")) {
      const value = rawLine.slice(5);
      dataLines.push(value.startsWith(" ") ? value.slice(1) : value);
    }
  }

  if (dataLines.length === 0) {
    return;
  }

  const rawData = dataLines.join("\n");
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawData);
  } catch {
    if (eventName === "error") {
      handlers.onError?.({ detail: rawData });
    }
    return;
  }

  switch (eventName) {
    case "trace":
      handlers.onTrace?.(parsed as StreamTraceEvent);
      break;
    case "token":
      handlers.onToken?.(parsed as StreamTokenEvent);
      break;
    case "done":
      handlers.onDone?.(parsed as StreamDoneEvent);
      break;
    case "error":
      handlers.onError?.(parsed as StreamErrorEvent);
      break;
    default:
      break;
  }
}

export async function streamChat(
  req: ChatRequest,
  token: string,
  handlers: StreamChatHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/retrieval/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(req),
    signal,
  });

  if (!response.ok) {
    const detail = await parseErrorDetail(response);
    throw new ApiError(response.status, detail);
  }

  if (!response.body) {
    throw new ApiError(500, "Streaming response body is unavailable");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }

      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      let boundaryIdx = buffer.indexOf("\n\n");
      while (boundaryIdx !== -1) {
        const frame = buffer.slice(0, boundaryIdx);
        buffer = buffer.slice(boundaryIdx + 2);
        dispatchSseFrame(frame, handlers);
        boundaryIdx = buffer.indexOf("\n\n");
      }
    }

    buffer += decoder.decode().replace(/\r\n/g, "\n");
    if (buffer.trim()) {
      dispatchSseFrame(buffer, handlers);
    }
  } finally {
    reader.releaseLock();
  }
}
