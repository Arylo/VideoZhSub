import { and, eq, inArray, isNull, ne, or, sql } from "drizzle-orm";
import type { BatchItem } from "drizzle-orm/batch";
import type { LineRow, TrRow } from "../db/schema/index";
import { best, line, rev, tr } from "../db/schema/index";
import { getDatabase } from "../db/index";
import { MAX_PUSH_ROWS, MAX_REQUEST_ROWS, PushStatus, STREAM_TABLES } from "../constants";
import { BadRequest } from "../utils/errors";
import { ulid } from "ulid";
import { parseLineRows, parseTrRows, sameLine, sameTr, type LineInput, type TrInput } from "./push.validators";
import type { Stream } from "./streams";

export type PushResult = {
  rev: string | null;
  results: (
    | { id: string; status: Exclude<PushStatus, typeof PushStatus.REJECTED>; rev: string }
    | {
        id: string;
        status: typeof PushStatus.REJECTED;
        reason: "invalid_translation" | "invalid_score" | "invalid_source" | "invalid_language";
        rev: null;
      }
  )[];
};

type RejectedResult = Extract<PushResult["results"][number], { status: typeof PushStatus.REJECTED }>;

/** Only an actual, finite JSON/JS number in [0, 100] is a usable score. */
function acceptedScore(score: unknown): score is number {
  return typeof score === "number" && Number.isFinite(score) && score >= 0 && score <= 100;
}

/** Unusable translations take precedence over scores; other fields remain strict batch input. */
function rejectionOf(row: TrInput): RejectedResult | null {
  if (!/[\p{L}\p{N}]/u.test(row.text)) {
    return { id: row.line_id, status: PushStatus.REJECTED, reason: "invalid_translation", rev: null };
  }
  if (!acceptedScore(row.score)) {
    return { id: row.line_id, status: PushStatus.REJECTED, reason: "invalid_score", rev: null };
  }
  return null;
}

/** 短语种码或 FLORES 码；整串匹配，不接受首尾空白或换行。 */
function validLanguage(value: unknown): value is string {
  return typeof value === "string" && /^(?:[a-z]{2,3}|[a-z]{3}_[A-Z][a-z]{3})(?![\s\S])/.test(value);
}

/** 原文或语言无效时只拒绝该行；原文原因优先于语言原因。 */
function lineRejectionOf(row: LineInput): RejectedResult | null {
  if (!/[\p{L}\p{N}]/u.test(row.src_text)) {
    return { id: row.id, status: PushStatus.REJECTED, reason: "invalid_source", rev: null };
  }
  if (!validLanguage(row.src_lang) || !validLanguage(row.tgt_lang)) {
    return { id: row.id, status: PushStatus.REJECTED, reason: "invalid_language", rev: null };
  }
  return null;
}

/** D1 caps bound parameters per statement, so read-back ids are queried in chunks. */
const READ_CHUNK = 90;

/** Reference the incoming row of an upsert without repeating its column name. */
function excluded(column: { name: string }) {
  return sql`excluded.${sql.identifier(column.name)}`;
}

function lineFrom(row: LineRow): LineInput {
  return {
    id: row.id,
    src_text: row.src_text,
    src_lang: row.src_lang,
    tgt_lang: row.tgt_lang,
    created_at: row.created_at,
  };
}

function trFrom(row: TrRow): TrInput & { model_id: string } {
  return {
    line_id: row.line_id,
    model_id: row.model_id,
    engine: row.engine,
    text: row.text,
    score: row.score,
    created_at: row.created_at,
    updated_at: row.updated_at,
  };
}

/** `line` rows are immutable outside rev; a rev may make a row's current copy disappear. */
async function pushLine(requested: LineInput[]): Promise<PushResult> {
  if (requested.length === 0) return { rev: null, results: [] };
  const rejected = requested.map(lineRejectionOf);
  // Rejected rows never reach line writes, conflict checks, or read-back.
  const rows = requested.filter((row, index): row is LineInput => rejected[index] === null);
  if (rows.length === 0) {
    return { rev: null, results: rejected.filter((row): row is RejectedResult => row !== null) };
  }
  const db = getDatabase();
  const candidate = ulid();
  const now = Date.now();
  const incoming = JSON.stringify(rows);
  // Validation and insert are the same statement, so a concurrent change
  // cannot slip between a precheck and the batch. A conflict anywhere in the
  // request suppresses every insert in this batch (which is one transaction).
  const writeLines = db.insert(line).select(sql`
        SELECT
            json_extract(requested.value, '$.id') AS id,
            json_extract(requested.value, '$.src_text') AS src_text,
            json_extract(requested.value, '$.src_lang') AS src_lang,
            json_extract(requested.value, '$.tgt_lang') AS tgt_lang,
            json_extract(requested.value, '$.created_at') AS created_at,
            ${candidate} AS rev
        FROM json_each(${incoming}) AS requested
        WHERE NOT EXISTS (
            SELECT 1 FROM line AS existing
            JOIN json_each(${incoming}) AS incoming
                ON existing.id = json_extract(incoming.value, '$.id')
            WHERE existing.src_text IS NOT json_extract(incoming.value, '$.src_text')
                OR existing.src_lang IS NOT json_extract(incoming.value, '$.src_lang')
                OR existing.tgt_lang IS NOT json_extract(incoming.value, '$.tgt_lang')
        )
        AND NOT EXISTS (
            SELECT 1 FROM line AS already
            WHERE already.id = json_extract(requested.value, '$.id')
        )
    `);
  const revWrite = db.insert(rev).select(
    db
      .select({
        id: sql<number | null>`null`.as("id"),
        rev: sql<string>`${candidate}`.as("rev"),
        source: sql<string>`${STREAM_TABLES.LINE}`.as("source"),
        created_at: sql<number>`${now}`.as("created_at"),
      })
      .from(line)
      .where(eq(line.rev, candidate))
      .limit(1),
  );
  // The rev exists only when a row was actually inserted; replay stays no-op.
  // The read-back joins the same D1 batch, so classification sees the commit
  // snapshot rather than a later concurrent write.
  const readbacks: BatchItem<"sqlite">[] = [];
  for (let start = 0; start < rows.length; start += READ_CHUNK) {
    const ids = rows.slice(start, start + READ_CHUNK).map((row) => row.id);
    readbacks.push(db.select().from(line).where(inArray(line.id, ids)));
  }
  const batchResults = await db.batch([writeLines, revWrite, ...readbacks] as [
    BatchItem<"sqlite">,
    ...BatchItem<"sqlite">[],
  ]);
  const finalRows = (batchResults.slice(2) as LineRow[][]).flat();
  const finalById = new Map(finalRows.map((row) => [row.id, row]));
  // Check conflicts over the whole request before mapping results. When a
  // concurrent conflict suppressed the batch, other request ids are absent
  // too; report the conflict (400), not a misleading missing-row 500.
  for (const row of rows) {
    const current = finalById.get(row.id);
    if (current && !sameLine(row, lineFrom(current))) {
      throw new BadRequest(`line id conflict: immutable id ${row.id} has different content`);
    }
  }
  const results = requested.map((row, index): PushResult["results"][number] => {
    const rejection = rejected[index];
    if (rejection) return rejection;
    const current = finalById.get(row.id);
    if (!current) throw new Error(`line ${row.id} missing after batch`);
    if (current.rev === candidate) {
      return { id: row.id, status: PushStatus.WRITTEN, rev: candidate };
    }
    if (current.rev && sameLine(row, lineFrom(current))) {
      return { id: row.id, status: PushStatus.UNCHANGED, rev: current.rev };
    }
    throw new Error(`line ${row.id} changed concurrently`);
  });
  const wrote = results.some((result) => result.status === PushStatus.WRITTEN);
  return { rev: wrote ? candidate : null, results };
}

function trUpsert(rows: (TrInput & { score: number })[], modelId: string, rev: string) {
  const db = getDatabase();
  const incoming = JSON.stringify(
    rows.map((row) => ({
      line_id: row.line_id,
      engine: row.engine,
      text: row.text,
      score: row.score,
      created_at: row.created_at,
      updated_at: row.updated_at,
    })),
  );
  return db
    .insert(tr)
    .select(
      sql`
        SELECT
            json_extract(requested.value, '$.line_id') AS line_id,
            ${modelId} AS model_id,
            json_extract(requested.value, '$.engine') AS engine,
            json_extract(requested.value, '$.text') AS text,
            json_extract(requested.value, '$.score') AS score,
            json_extract(requested.value, '$.created_at') AS created_at,
            json_extract(requested.value, '$.updated_at') AS updated_at,
            ${rev} AS rev
        FROM json_each(${incoming}) AS requested
        WHERE true
    `,
    )
    .onConflictDoUpdate({
      target: [tr.line_id, tr.model_id],
      set: {
        engine: excluded(tr.engine),
        text: excluded(tr.text),
        score: excluded(tr.score),
        created_at: excluded(tr.created_at),
        updated_at: excluded(tr.updated_at),
        rev: excluded(tr.rev),
      },
      setWhere: or(
        isNull(tr.score),
        sql`${tr.score} < ${excluded(tr.score)}`,
        and(sql`${tr.score} = ${excluded(tr.score)}`, sql`${tr.updated_at} < ${excluded(tr.updated_at)}`),
      ),
    });
}

function bestUpsert(lineIds: string[], bestRev: string) {
  const db = getDatabase();
  const requested = JSON.stringify(lineIds);
  return db
    .insert(best)
    .select(
      sql`
        SELECT
            ranked.line_id,
            ranked.engine,
            ranked.model_id,
            ranked.text,
            ranked.score,
            ranked.created_at,
            ranked.updated_at,
            ${bestRev} AS rev
        FROM (
            SELECT
                tr.line_id,
                tr.engine,
                tr.model_id,
                tr.text,
                tr.score,
                tr.created_at,
                tr.updated_at,
                row_number() OVER (
                    PARTITION BY tr.line_id
                    ORDER BY
                        tr.score DESC,
                        tr.updated_at DESC,
                        (tr.model_id = best.model_id) DESC,
                        tr.model_id ASC
                ) AS position
            FROM tr
            LEFT JOIN best ON best.line_id = tr.line_id
            WHERE tr.line_id IN (SELECT value FROM json_each(${requested}))
                AND typeof(tr.score) IN ('integer', 'real')
                AND tr.score >= 0
                AND tr.score <= 100
        ) AS ranked
        WHERE ranked.position = 1
    `,
    )
    .onConflictDoUpdate({
      target: best.line_id,
      set: {
        engine: excluded(best.engine),
        model_id: excluded(best.model_id),
        text: excluded(best.text),
        score: excluded(best.score),
        created_at: excluded(best.created_at),
        updated_at: excluded(best.updated_at),
        rev: excluded(best.rev),
      },
      setWhere: or(
        ne(best.engine, excluded(best.engine)),
        ne(best.model_id, excluded(best.model_id)),
        ne(best.text, excluded(best.text)),
        // score is nullable: IS NOT is SQLite's null-safe inequality.
        sql`${best.score} IS NOT ${excluded(best.score)}`,
        ne(best.created_at, excluded(best.created_at)),
        ne(best.updated_at, excluded(best.updated_at)),
      ),
    });
}

async function pushTr(
  stream: Extract<Stream, { table: typeof STREAM_TABLES.TR }>,
  requested: TrInput[],
): Promise<PushResult> {
  const rejected = requested.map(rejectionOf);
  // Rejected rows never reach the writes, best recalculation, or read-back.
  const rows = requested.filter((row, index): row is TrInput & { score: number } => rejected[index] === null);
  if (rows.length === 0) {
    return { rev: null, results: rejected.filter((row): row is RejectedResult => row !== null) };
  }
  const db = getDatabase();
  const modelId = stream.modelId;
  const candidate = ulid();
  const bestCandidate = ulid();
  const now = Date.now();
  const lineIds = [...new Set(rows.map((row) => row.line_id))];
  const writes: BatchItem<"sqlite">[] = [trUpsert(rows, modelId, candidate), bestUpsert(lineIds, bestCandidate)];
  writes.push(
    db.insert(rev).select(
      db
        .select({
          id: sql<number | null>`null`.as("id"),
          rev: sql<string>`${candidate}`.as("rev"),
          source: sql<string>`${stream.source}`.as("source"),
          created_at: sql<number>`${now}`.as("created_at"),
        })
        .from(tr)
        .where(eq(tr.rev, candidate))
        .limit(1),
    ),
    db.insert(rev).select(
      db
        .select({
          id: sql<number | null>`null`.as("id"),
          rev: sql<string>`${bestCandidate}`.as("rev"),
          source: sql<string>`${STREAM_TABLES.BEST}`.as("source"),
          created_at: sql<number>`${now}`.as("created_at"),
        })
        .from(best)
        .where(eq(best.rev, bestCandidate))
        .limit(1),
    ),
  );
  // One D1 batch is one transaction: accepted tr rows, derived best rows, rev
  // rows and the read-back all see the same commit snapshot.
  const readbacks: BatchItem<"sqlite">[] = [];
  for (let start = 0; start < rows.length; start += READ_CHUNK) {
    const lineIds = rows.slice(start, start + READ_CHUNK).map((row) => row.line_id);
    readbacks.push(
      db
        .select()
        .from(tr)
        .where(and(eq(tr.model_id, modelId), inArray(tr.line_id, lineIds))),
    );
  }
  const batchResults = await db.batch([...writes, ...readbacks] as [BatchItem<"sqlite">, ...BatchItem<"sqlite">[]]);
  const finalRows = (batchResults.slice(writes.length) as TrRow[][]).flat();
  const finalByKey = new Map(finalRows.map((row) => [row.line_id, row]));
  const results = requested.map((row, index): PushResult["results"][number] => {
    const rejection = rejected[index];
    if (rejection) return rejection;
    const current = finalByKey.get(row.line_id);
    if (!current) throw new Error(`tr ${modelId}/${row.line_id} missing after batch`);
    if (current.rev === candidate) {
      return { id: row.line_id, status: PushStatus.WRITTEN, rev: candidate };
    }
    if (current.rev && sameTr(row, trFrom(current))) {
      return { id: row.line_id, status: PushStatus.UNCHANGED, rev: current.rev };
    }
    if (!current.rev) throw new Error(`tr ${modelId}/${row.line_id} has no rev after push`);
    return { id: row.line_id, status: PushStatus.CONFLICT, rev: current.rev };
  });
  const wrote = results.some((result) => result.status === PushStatus.WRITTEN);
  return { rev: wrote ? candidate : null, results };
}

async function pushInBatches<T>(rows: T[], pushBatch: (batch: T[]) => Promise<PushResult>): Promise<PushResult> {
  const results: PushResult["results"] = [];
  let lastRev: string | null = null;
  for (let start = 0; start < rows.length; start += MAX_PUSH_ROWS) {
    const batch = await pushBatch(rows.slice(start, start + MAX_PUSH_ROWS));
    results.push(...batch.results);
    if (batch.rev !== null) lastRev = batch.rev;
  }
  return { rev: lastRev, results };
}

export async function push(stream: Stream, rawRows: unknown): Promise<PushResult> {
  if (!Array.isArray(rawRows)) throw new BadRequest("rows: expected array");
  if (rawRows.length > MAX_REQUEST_ROWS) {
    throw new BadRequest(`rows: at most ${MAX_REQUEST_ROWS} rows per request`);
  }
  if (stream.table === STREAM_TABLES.LINE) {
    const rows = parseLineRows(rawRows);
    if (rows.length === 0) return { rev: null, results: [] };
    return pushInBatches(rows, (batch) => pushLine(batch));
  }
  if (stream.table === STREAM_TABLES.TR) {
    const rows = parseTrRows(rawRows, stream.modelId);
    if (rows.length === 0) return { rev: null, results: [] };
    return pushInBatches(rows, (batch) => pushTr(stream, batch));
  }
  throw new BadRequest(`push is not supported for ${stream.table}`);
}
