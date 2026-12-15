import createClient from "openapi-fetch";

import type { paths } from "./schema";

/** Typed client for the FastAPI backend; paths, parameters and bodies are checked against openapi.json. */
export const client = createClient<paths>();

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** The response body (TASK-117: a refused edit lists its problems there). */
    readonly body: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function detail(error: unknown): string {
  if (error && typeof error === "object" && "detail" in error) {
    const d = error.detail;
    return typeof d === "string" ? d : JSON.stringify(d);
  }
  return typeof error === "string" ? error : JSON.stringify(error);
}

/** The response body of a successful call; an ApiError ("404 unknown game") otherwise. */
export async function call<T>(
  request: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await request;
  if (!response.ok || data === undefined) {
    throw new ApiError(response.status, `${String(response.status)} ${detail(error)}`, error);
  }
  return data;
}

export const errorMessage = (e: unknown): string => (e instanceof Error ? e.message : String(e));

/** PUT a file as the raw request body (an image upload); an ApiError as `call` throws when it is refused. */
export async function putFile(url: string, file: Blob): Promise<void> {
  const response = await fetch(url, {
    method: "PUT",
    body: file,
    headers: { "Content-Type": file.type || "application/octet-stream" },
  });
  if (!response.ok) {
    const error: unknown = await response.json().catch(() => response.statusText);
    throw new ApiError(response.status, `${String(response.status)} ${detail(error)}`);
  }
}

/** Send a file as the raw request body and read the JSON answer (an import, a card's image). */
export async function sendFile<T>(url: string, file: Blob, method: "PUT" | "POST" = "PUT"): Promise<T> {
  const response = await fetch(url, {
    method,
    body: file,
    headers: { "Content-Type": file.type || "application/octet-stream" },
  });
  const body: unknown = await response.json().catch(() => response.statusText);
  if (!response.ok) throw new ApiError(response.status, `${String(response.status)} ${detail(body)}`);
  return body as T;
}
