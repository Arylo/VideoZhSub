import { STREAM_TABLES, isStreamTable, streamName, type StreamTable } from "../constants";
import { BadRequest } from "../utils/errors";

export type Stream =
  | {
      table: typeof STREAM_TABLES.TR;
      modelId: string;
      source: string;
    }
  | {
      table: Exclude<StreamTable, typeof STREAM_TABLES.TR>;
      source: string;
    };

function nonEmptyString(value: unknown, where: string): string {
  if (typeof value !== "string" || value.length === 0) {
    throw new BadRequest(`${where}: expected non-empty string`);
  }
  return value;
}

/** One request belongs to exactly one stream. `tr` is split per model. */
export function parseStream(body: Record<string, unknown>): Stream {
  const table = body.table;
  if (!isStreamTable(table)) {
    throw new BadRequest("table: expected line, best, model or tr");
  }
  if (table === STREAM_TABLES.TR) {
    const modelId = nonEmptyString(body.modelId, "modelId");
    return { table, modelId, source: streamName(table, modelId) };
  }
  if (body.modelId !== undefined) {
    throw new BadRequest("modelId is only valid for tr");
  }
  return { table, source: streamName(table) };
}

export function optionalString(value: unknown, where: string): string | undefined {
  if (value === undefined || value === null) return undefined;
  return nonEmptyString(value, where);
}
