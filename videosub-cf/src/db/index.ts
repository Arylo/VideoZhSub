import { drizzle } from "drizzle-orm/d1";
import { getDB } from "../utils/context";
import * as schema from "./schema/index";

export function database(db: D1Database) {
  return drizzle(db, { schema });
}

export type Database = ReturnType<typeof database>;

/** Request-scoped Drizzle client backed by the context's D1 binding. */
export function getDatabase(): Database {
  return database(getDB());
}
