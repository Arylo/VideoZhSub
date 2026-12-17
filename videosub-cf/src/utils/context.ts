import type { Context, Env as HonoEnv } from "hono";
import { getContext as getHonoContext, tryGetContext as tryGetHonoContext } from "hono/context-storage";
import type { Env } from "../index";

type AppEnv = { Bindings: Env };

/** Request-scoped Hono context; requires the global `contextStorage()` middleware. */
export function getContext<E extends HonoEnv = AppEnv>(): Context<E> {
  return getHonoContext<E>();
}

/** Like `getContext()`, but returns `undefined` outside a request instead of throwing. */
export function tryGetContext<E extends HonoEnv = AppEnv>(): Context<E> | undefined {
  return tryGetHonoContext<E>();
}

/** Request-scoped Worker bindings (DB, KV, ...). */
export function getEnv(): Env {
  return getContext().env;
}

/** Request-scoped D1 binding. */
export function getDB(): D1Database {
  return getEnv().DB;
}

/** Request-scoped KV binding. */
export function getKV(): KVNamespace {
  return getEnv().KV;
}
