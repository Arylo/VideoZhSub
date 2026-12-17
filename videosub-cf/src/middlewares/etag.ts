import { etag as honoEtag } from "hono/etag";
import type { MiddlewareHandler } from "hono";

/** Built-in conditional GET support (health today; Hono only etags GET/HEAD). */
export const etag: MiddlewareHandler = honoEtag();
