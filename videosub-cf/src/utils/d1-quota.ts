export type D1Quota = "read" | "write";

export type QuotaPayload = {
  status: 429;
  message: string;
  code: "d1_daily_quota_exceeded";
  data: null;
};

const MAX_CAUSE_DEPTH = 4;

/** Official sentence only; anchors at the start and stops at the sentence end. */
const QUOTA_MESSAGE = /^(?:D1_ERROR:\s*)?Your account has exceeded D1's free tier daily row (read|write) limit\./i;

function isObject(value: unknown): value is object {
  return typeof value === "object" && value !== null;
}

/**
 * Walk up to four nodes of the error's cause chain.
 * Only the object type, each node's own `cause` reference and a string `message` are read.
 * Binding errors carry `D1_ERROR:` on the top node; wrapper errors are skipped unless terminal.
 */
export function classifyD1Quota(error: unknown): D1Quota | null {
  const seen = new Set<object>();
  let node: unknown = error;
  for (let depth = 0; depth < MAX_CAUSE_DEPTH; depth += 1) {
    if (!isObject(node) || seen.has(node)) return null;
    seen.add(node);
    const cause = (node as { cause?: unknown }).cause;
    const hasCause = isObject(cause);
    const message = (node as { message?: unknown }).message;
    if (typeof message === "string") {
      const trimmed = message.trim();
      const candidate = /^D1_ERROR:/i.test(trimmed) || !hasCause;
      if (candidate) {
        const match = QUOTA_MESSAGE.exec(trimmed);
        if (match) return match[1]?.toLowerCase() === "read" ? "read" : "write";
      }
    }
    if (!hasCause) return null;
    node = cause;
  }
  return null;
}

/** Fixed-key-order error envelope body for a D1 daily quota failure. */
export function quotaPayload(kind: D1Quota): QuotaPayload {
  return {
    status: 429,
    message: `D1 free tier daily row ${kind} limit reached; resets at 00:00 UTC (08:00 Beijing time)`,
    code: "d1_daily_quota_exceeded",
    data: null,
  };
}
