import { sqliteTable, text, real, index } from "drizzle-orm/sqlite-core";
import { SyncTable } from "../../constants";

export const model = sqliteTable(
  SyncTable.MODEL,
  {
    id: text("id").primaryKey(),
    name: text("name").notNull().unique(),
    label: text("label").notNull(),
    role: text("role").notNull(),
    updated_at: real("updated_at").notNull(),
    rev: text("rev"),
  },
  (t) => [index("idx_model_rev").on(t.rev)],
);

export type ModelRow = typeof model.$inferSelect;
