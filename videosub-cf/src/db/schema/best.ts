import { real, sqliteTable, text, index } from "drizzle-orm/sqlite-core";
import { SyncTable } from "../../constants";

export const best = sqliteTable(
  SyncTable.BEST,
  {
    line_id: text("line_id").primaryKey(),
    engine: text("engine").notNull(),
    model_id: text("model_id").notNull(),
    text: text("text").notNull(),
    score: real("score"),
    created_at: real("created_at").notNull(),
    updated_at: real("updated_at").notNull(),
    rev: text("rev"),
  },
  (t) => [index("idx_best_rev").on(t.rev)],
);

export type BestRow = typeof best.$inferSelect;
