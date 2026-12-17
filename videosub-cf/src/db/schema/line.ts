import { sqliteTable, text, real, index } from "drizzle-orm/sqlite-core";
import { SyncTable } from "../../constants";

export const line = sqliteTable(
  SyncTable.LINE,
  {
    id: text("id").primaryKey(),
    src_text: text("src_text").notNull(),
    src_lang: text("src_lang").notNull(),
    tgt_lang: text("tgt_lang").notNull(),
    created_at: real("created_at").notNull(),
    rev: text("rev"),
  },
  (t) => [index("idx_line_rev").on(t.rev)],
);

export type LineRow = typeof line.$inferSelect;
