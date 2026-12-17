import { validator } from "hono/validator";
import { BadRequest } from "../utils/errors";

/** Parse JSON with Hono's validator and require the top-level value to be an object. */
export const jsonBody = validator("json", (value): Record<string, unknown> => {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new BadRequest("expected json object");
  }
  return value as Record<string, unknown>;
});
