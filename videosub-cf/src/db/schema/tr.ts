import { primaryKey, real, sqliteTable, text, index } from "drizzle-orm/sqlite-core";
import { STREAM_TABLES } from "../../constants";

export const tr = sqliteTable(
  STREAM_TABLES.TR,
  {
    line_id: text("line_id").notNull(),
    model_id: text("model_id").notNull(),
    engine: text("engine").notNull(),
    text: text("text").notNull(),
    score: real("score"),
    created_at: real("created_at").notNull(),
    updated_at: real("updated_at").notNull(),
    rev: text("rev"),
  },
  (t) => [
    primaryKey({ columns: [t.line_id, t.model_id] }),
    index("idx_tr_rev").on(t.rev),
    index("idx_tr_model_updated_at").on(t.model_id, t.updated_at),
  ],
);

export type TrRow = typeof tr.$inferSelect;
