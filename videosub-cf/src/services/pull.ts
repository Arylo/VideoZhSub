import { and, asc, eq, gt } from "drizzle-orm";
import { MAX_BATCH, STREAM_TABLES } from "../constants";
import { getDatabase } from "../db/index";
import { best, line, model, tr } from "../db/schema/index";
import { nextRevFor, requiredRev } from "./revs";
import type { Stream } from "./streams";
import { optionalString } from "./streams";

export type SyncRow = Record<string, string | number | null>;

export type PullResult = {
  rows: SyncRow[];
  /** Next-page key; null means this is the final page of the requested rev. */
  cursor: string | null;
  /** Only populated once the final page has been returned. */
  nextRev: string | null;
};

function noRev<T extends { rev: string | null }>(row: T): Omit<T, "rev"> {
  const { rev: _rev, ...rest } = row;
  return rest;
}

export async function pull(stream: Stream, revValue: unknown, rawCursor: unknown): Promise<PullResult> {
  const cursor = optionalString(rawCursor, "cursor");
  const db = getDatabase();
  const revRow = await requiredRev(stream, revValue);
  const after = cursor ?? "";
  let rows: SyncRow[];
  let more: boolean;
  let lastKey: string | undefined;

  if (stream.table === STREAM_TABLES.LINE) {
    const found = await db
      .select()
      .from(line)
      .where(and(eq(line.rev, revRow.rev), gt(line.id, after)))
      .orderBy(asc(line.id))
      .limit(MAX_BATCH + 1);
    more = found.length > MAX_BATCH;
    const page = found.slice(0, MAX_BATCH);
    lastKey = page.at(-1)?.id;
    rows = page.map(noRev);
  } else if (stream.table === STREAM_TABLES.BEST) {
    const found = await db
      .select()
      .from(best)
      .where(and(eq(best.rev, revRow.rev), gt(best.line_id, after)))
      .orderBy(asc(best.line_id))
      .limit(MAX_BATCH + 1);
    more = found.length > MAX_BATCH;
    const page = found.slice(0, MAX_BATCH);
    lastKey = page.at(-1)?.line_id;
    rows = page.map(noRev);
  } else if (stream.table === STREAM_TABLES.MODEL) {
    const found = await db
      .select()
      .from(model)
      .where(and(eq(model.rev, revRow.rev), gt(model.id, after)))
      .orderBy(asc(model.id))
      .limit(MAX_BATCH + 1);
    more = found.length > MAX_BATCH;
    const page = found.slice(0, MAX_BATCH);
    lastKey = page.at(-1)?.id;
    rows = page.map(noRev);
  } else {
    if (stream.table !== STREAM_TABLES.TR) throw new Error("unhandled stream table");
    const modelId = stream.modelId;
    const found = await db
      .select()
      .from(tr)
      .where(and(eq(tr.model_id, modelId), eq(tr.rev, revRow.rev), gt(tr.line_id, after)))
      .orderBy(asc(tr.line_id))
      .limit(MAX_BATCH + 1);
    more = found.length > MAX_BATCH;
    const page = found.slice(0, MAX_BATCH);
    lastKey = page.at(-1)?.line_id;
    rows = page.map(noRev);
  }

  return {
    rows,
    cursor: more ? (lastKey ?? null) : null,
    nextRev: more ? null : await nextRevFor(stream, revRow.id),
  };
}
