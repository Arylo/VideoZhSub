import { MAX_REQUEST_ROWS } from "../constants";
import { BadRequest } from "../utils/errors";

export type LineInput = {
  id: string;
  src_text: string;
  src_lang: string;
  tgt_lang: string;
  created_at: number;
};

export type TrInput = {
  line_id: string;
  engine: string;
  text: string;
  /** Kept raw so malformed scores can be rejected per row instead of failing the batch. */
  score: unknown;
  created_at: number;
  updated_at: number;
};

function object(value: unknown, where: string): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new BadRequest(`${where}: expected object`);
  }
  return value as Record<string, unknown>;
}

function text(row: Record<string, unknown>, key: string, where: string): string {
  const value = row[key];
  if (typeof value !== "string") throw new BadRequest(`${where}.${key}: expected string`);
  return value;
}

function id(row: Record<string, unknown>, key: string, where: string): string {
  const value = text(row, key, where);
  if (value.length === 0) throw new BadRequest(`${where}.${key}: expected non-empty string`);
  return value;
}

function number(row: Record<string, unknown>, key: string, where: string): number {
  const value = row[key];
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new BadRequest(`${where}.${key}: expected finite number`);
  }
  return value;
}

function array(value: unknown): unknown[] {
  if (!Array.isArray(value)) throw new BadRequest("rows: expected array");
  if (value.length > MAX_REQUEST_ROWS) {
    throw new BadRequest(`rows: at most ${MAX_REQUEST_ROWS} rows per request`);
  }
  return value;
}

export function parseLineRows(raw: unknown): LineInput[] {
  const seen = new Set<string>();
  return array(raw).map((value, i) => {
    const where = `rows[${i}]`;
    const row = object(value, where);
    const item: LineInput = {
      id: id(row, "id", where),
      src_text: text(row, "src_text", where),
      src_lang: text(row, "src_lang", where),
      tgt_lang: text(row, "tgt_lang", where),
      created_at: number(row, "created_at", where),
    };
    if (seen.has(item.id)) throw new BadRequest(`${where}.id: duplicate in batch`);
    seen.add(item.id);
    return item;
  });
}

export function parseTrRows(raw: unknown, modelId: string): TrInput[] {
  const seen = new Set<string>();
  return array(raw).map((value, i) => {
    const where = `rows[${i}]`;
    const row = object(value, where);
    if (row.model_id !== undefined && row.model_id !== modelId) {
      throw new BadRequest(`${where}.model_id: does not match modelId`);
    }
    const item: TrInput = {
      line_id: id(row, "line_id", where),
      engine: id(row, "engine", where),
      text: text(row, "text", where),
      score: row.score,
      created_at: number(row, "created_at", where),
      updated_at: number(row, "updated_at", where),
    };
    if (seen.has(item.line_id)) {
      throw new BadRequest(`${where}.line_id: duplicate in batch`);
    }
    seen.add(item.line_id);
    return item;
  });
}

export function sameLine(a: LineInput, b: LineInput): boolean {
  return a.id === b.id && a.src_text === b.src_text && a.src_lang === b.src_lang && a.tgt_lang === b.tgt_lang;
}

export function sameTr(a: TrInput, b: TrInput): boolean {
  return (
    a.line_id === b.line_id &&
    a.engine === b.engine &&
    a.text === b.text &&
    a.score === b.score &&
    a.created_at === b.created_at &&
    a.updated_at === b.updated_at
  );
}
