/** Same-origin JSON transport. Generated functions own paths, params and bodies. */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

let onUnauthorized: (() => void) | undefined;
export function setUnauthorizedHandler(handler: () => void) {
  onUnauthorized = handler;
}

export async function apiFetch<T>(
  url: string,
  options?: RequestInit,
): Promise<T> {
  const response = await fetch(url, { ...options, credentials: "same-origin" });
  if (response.status === 401 && !url.startsWith("/api/v1/auth/"))
    onUnauthorized?.();
  const payload = await response.json().catch(() => null);
  if (
    !response.ok ||
    !payload ||
    typeof payload !== "object" ||
    payload.code !== "OK" ||
    !("data" in payload)
  ) {
    throw new ApiError(
      response.status,
      typeof payload?.message === "string"
        ? payload.message
        : "接口暂时无法访问，请重试。",
      typeof payload?.code === "string" ? payload.code : undefined,
    );
  }
  return payload as T;
}

export async function unwrap<T>(result: Promise<{ data: T }>): Promise<T> {
  return (await result).data;
}

/** File bodies do not use the JSON envelope. Native PDF/XHR paths remain native. */
export async function binaryFetch<T>(
  url: string,
  options?: RequestInit,
): Promise<T> {
  const response = await fetch(url, { ...options, credentials: "same-origin" });
  if (!response.ok) {
    if (response.status === 401) onUnauthorized?.();
    const error = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      error?.message ?? "文件暂时无法访问",
      error?.code,
    );
  }
  return (await response.blob()) as T;
}
