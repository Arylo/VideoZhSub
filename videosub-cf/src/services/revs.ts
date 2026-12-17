import { and, asc, eq, gt } from "drizzle-orm";
import { rev } from "../db/schema/index";
import { getDatabase } from "../db/index";
import type { Stream } from "./streams";
import { BadRequest } from "../utils/errors";

export async function currentRev(source: string, value: string): Promise<{ id: number; rev: string } | undefined> {
  const rows = await getDatabase()
    .select({ id: rev.id, rev: rev.rev })
    .from(rev)
    .where(and(eq(rev.source, source), eq(rev.rev, value)))
    .limit(1);
  return rows[0];
}

export async function requiredRev(stream: Stream, value: unknown) {
  if (typeof value !== "string" || value.length === 0) {
    throw new BadRequest("rev: expected non-empty string");
  }
  const row = await currentRev(stream.source, value);
  if (!row) throw new BadRequest("unknown rev");
  return row;
}

async function nextRevAfter(stream: Stream, afterId: number | undefined) {
  const where =
    afterId === undefined ? eq(rev.source, stream.source) : and(eq(rev.source, stream.source), gt(rev.id, afterId));
  const rows = await getDatabase().select({ rev: rev.rev }).from(rev).where(where).orderBy(asc(rev.id)).limit(1);
  return rows[0]?.rev ?? null;
}

/** First rev in this stream strictly after the caller's pull watermark. */
export async function stat(stream: Stream, localRev: unknown) {
  let afterId: number | undefined;
  if (localRev !== undefined && localRev !== null) {
    afterId = (await requiredRev(stream, localRev)).id;
  }
  return { nextRev: await nextRevAfter(stream, afterId) };
}

export async function nextRevFor(stream: Stream, afterId: number) {
  return nextRevAfter(stream, afterId);
}
