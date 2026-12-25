export const MAX_BATCH = 1000;
export const MAX_PUSH_ROWS = 250;
export const MAX_REQUEST_ROWS = 1000;

export const STREAM_TABLES = {
  LINE: "line",
  BEST: "best",
  MODEL: "model",
  TR: "tr",
} as const;

export type StreamTable = (typeof STREAM_TABLES)[keyof typeof STREAM_TABLES];

export const SyncTable = {
  LINE: STREAM_TABLES.LINE,
  BEST: STREAM_TABLES.BEST,
  MODEL: STREAM_TABLES.MODEL,
} as const;

export type SyncTable = (typeof SyncTable)[keyof typeof SyncTable];

export const PushStatus = {
  WRITTEN: "written",
  UNCHANGED: "unchanged",
  CONFLICT: "conflict",
  REJECTED: "rejected",
} as const;

export type PushStatus = (typeof PushStatus)[keyof typeof PushStatus];

export function isStreamTable(value: unknown): value is StreamTable {
  return typeof value === "string" && Object.values(STREAM_TABLES).some((table) => table === value);
}

/** `source` is the stream name stored on both sides of the sync. */
export function streamName(table: typeof STREAM_TABLES.TR, modelId: string): string;
export function streamName(table: Exclude<StreamTable, typeof STREAM_TABLES.TR>): string;
export function streamName(table: StreamTable, modelId?: string): string {
  if (table === STREAM_TABLES.TR) {
    if (modelId === undefined || modelId.length === 0) {
      throw new TypeError("modelId is required for tr");
    }
    return `${table}:${modelId}`;
  }
  if (modelId !== undefined) throw new TypeError("modelId is only valid for tr");
  return table;
}
