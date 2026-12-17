import type { Context } from "hono";
import type { Env } from "../index";

export function health(c: Context<{ Bindings: Env }>) {
  return c.json({ status: 200, message: "ok", data: null });
}
