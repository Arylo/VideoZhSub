import type { Context } from "hono";
import type { Env } from "../index";
import { pull } from "../services/pull";
import { push } from "../services/push";
import { stat } from "../services/revs";
import { parseStream } from "../services/streams";

type SyncContext = Context<{ Bindings: Env }, string, { out: { json: Record<string, unknown> } }>;

/** POST /sync/stat — ask whether this stream has a rev after localRev. */
export async function statController(c: SyncContext) {
  const body = c.req.valid("json");
  const stream = parseStream(body);
  return c.json({
    status: 200,
    message: "ok",
    data: await stat(stream, body.localRev),
  });
}

/** POST /sync/pull — read one whole rev, at most 1000 rows per page. */
export async function pullController(c: SyncContext) {
  const body = c.req.valid("json");
  const stream = parseStream(body);
  return c.json({
    status: 200,
    message: "ok",
    data: await pull(stream, body.rev, body.cursor),
  });
}

/** POST /sync/push — one stream, one transactional batch, per-row outcome. */
export async function pushController(c: SyncContext) {
  const body = c.req.valid("json");
  const stream = parseStream(body);
  return c.json({ status: 200, message: "ok", data: await push(stream, body.rows) });
}
