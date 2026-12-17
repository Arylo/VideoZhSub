import { index, integer, sqliteTable, text } from "drizzle-orm/sqlite-core";

export const rev = sqliteTable(
  "rev",
  {
    id: integer("id").primaryKey({ autoIncrement: true }),
    rev: text("rev").notNull().unique(),
    source: text("source").notNull(),
    created_at: integer("created_at").notNull(),
  },
  (t) => [index("idx_rev_source_id").on(t.source, t.id)],
);

export type RevRow = typeof rev.$inferSelect;
