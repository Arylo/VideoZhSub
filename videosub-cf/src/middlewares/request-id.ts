import { requestId as honoRequestId } from "hono/request-id";
import type { MiddlewareHandler } from "hono";

/** Propagates a caller's X-Request-Id or creates one, and returns it on the response. */
export const requestId: MiddlewareHandler = honoRequestId();
