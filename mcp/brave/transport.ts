import type { Tool } from "@modelcontextprotocol/server";

export function pickRequestTimeoutMs(args: any, tool: string, ApiError: ErrorType): number | undefined {
  const v = args?.requestTimeout;
  if (v === undefined) return undefined;
  if (typeof v !== "number" || !Number.isFinite(v) || v < 0.05 || v > 600) {
    throw new ApiError(
      `Tool ${tool}: 'requestTimeout' must be seconds between 0.05 and 600 (got ${v})`, "bad_request");
  }
  return Math.round(v * 1000);
}

const REQUEST_TIMEOUT_PROPERTY = {
  type: "number" as const,
  minimum: 0.05,
  maximum: 600,
  description:
    "Per-call HTTP timeout in seconds (default: the endpoint's own). A cancelled MCP request aborts the in-flight fetch.",
};

export function expose(tool: Tool): Tool {
  const schema = tool.inputSchema;
  if (!schema || schema.type !== "object") return tool;
  return {
    ...tool,
    inputSchema: {
      ...schema,
      type: "object",
      properties: { ...(schema.properties ?? {}), requestTimeout: REQUEST_TIMEOUT_PROPERTY },
    },
  };
}

// Mirrored into both standalone server packages. Callers handle provider error bodies.
type ErrorType = new (message: string, category: string, status?: number, retryAfterSeconds?: number) => Error;

export function usableKey(value?: string): string | undefined {
  const key = value?.trim();
  return key && !key.startsWith("$") && !/\s/.test(key) ? key : undefined;
}

function retryDelay(value: string | null): number | undefined {
  if (!value) return;
  if (/^\d+$/.test(value)) {
    const seconds = Number(value);
    return Number.isSafeInteger(seconds) ? seconds : undefined;
  }
  // Date.parse also accepts malformed delays such as "-1" as calendar dates.
  if (!/^[A-Za-z]{3,9},?\s/.test(value)) return;
  const timestamp = Date.parse(value);
  if (Number.isFinite(timestamp)) return Math.max(0, Math.ceil((timestamp - Date.now()) / 1000));
}

export async function readResponse(
  url: string, init: RequestInit, timeoutMs: number, cancelled: AbortSignal | undefined, ApiError: ErrorType,
) {
  const timer = AbortSignal.timeout(timeoutMs);
  const signal = cancelled ? AbortSignal.any([cancelled, timer]) : timer;
  let resp: Response;
  let text: string;
  try {
    signal.throwIfAborted();
    resp = await fetch(url, { ...init, signal, redirect: "error" });
    text = await resp.text();
  } catch (error) {
    if (cancelled?.aborted) throw new ApiError("Request cancelled.", "cancelled", 499);
    if (timer.aborted || (error instanceof Error && error.name === "TimeoutError")) {
      throw new ApiError("Request exceeded " + timeoutMs + " ms.", "timeout", 408);
    }
    // Transport errors can include the full URL or request headers.
    throw new ApiError("Could not read the API response.", "http");
  }

  if (resp.status === 429) {
    const seconds = retryDelay(resp.headers.get("retry-after"));
    const hint = seconds === undefined ? "Back off before retrying." : "Retry after " + seconds + " seconds.";
    throw new ApiError("Rate limit reached (429). " + hint, "rate_limit", 429, seconds);
  }
  let data;
  if (text) {
    try { data = JSON.parse(text); } catch { /* Classify non-JSON errors by status below. */ }
  }
  const search = new URL(url).pathname.endsWith("/search");
  if (resp.ok && (data === null || typeof data !== "object")) {
    if (!search && !text && (resp.status === 204 || init.method === "DELETE")) data = {};
    else throw new ApiError("Expected a JSON response from the API.", "http", resp.status);
  }
  if (resp.ok && search && Array.isArray(data)) {
    throw new ApiError("Expected a JSON object from the search API.", "http", resp.status);
  }
  return { resp, data, text };
}
