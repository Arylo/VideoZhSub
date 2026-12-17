import { logger as honoLogger } from "hono/logger";
import type { MiddlewareHandler } from "hono";

/** Hono's logger prints method, path, status and duration; never headers or bodies. */
export const logger: MiddlewareHandler = honoLogger();
