import type { Context } from "hono";
import { HTTPException } from "hono/http-exception";
import type { Env } from "../index";
import { classifyD1Quota, quotaPayload } from "./d1-quota";
import { BadRequest, NotFound } from "./errors";

/** Worker-wide `onError` handler: quota failures become a fixed 429, everything else keeps its response. */
export function handleError(error: Error, c: Context<{ Bindings: Env }>): Response | Promise<Response> {
  if (error instanceof HTTPException) {
    // bearer-auth builds its own JSON 401 response; keep it as-is.
    if (error.res) return error.res;
    return c.json({ status: error.status, message: error.message, data: null }, error.status);
  }
  if (error instanceof BadRequest) {
    return c.json({ status: 400, message: error.message, data: null }, 400);
  }
  if (error instanceof NotFound) {
    return c.json({ status: 404, message: error.message, data: null }, 404);
  }
  const kind = classifyD1Quota(error);
  if (kind) {
    console.warn("d1 daily quota exceeded", kind, c.req.method, c.req.path);
    return c.json(quotaPayload(kind), 429);
  }
  console.error("unhandled request error", error.name, error.message);
  return c.json({ status: 500, message: "internal_error", data: null }, 500);
}
