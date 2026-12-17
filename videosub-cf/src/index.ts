import { Hono } from "hono";
import { contextStorage } from "hono/context-storage";
import { HTTPException } from "hono/http-exception";
import { health } from "./controllers/health";
import { pullController, pushController, statController } from "./controllers/sync";
import { auth } from "./middlewares/auth";
import { etag } from "./middlewares/etag";
import { jsonBody } from "./middlewares/json-body";
import { logger } from "./middlewares/logger";
import { requestId } from "./middlewares/request-id";
import { BadRequest, NotFound } from "./utils/errors";

export interface Env {
  DB: D1Database;
  KV: KVNamespace;
}

const app = new Hono<{ Bindings: Env }>();

// Must be first: everything below (auth included) may read the request context.
app.use("*", contextStorage());
app.use("*", requestId);
app.use("*", logger);
app.use("*", etag);

// The only unauthenticated endpoint is the health check.
app.get("/health", health);

app.use("/sync/*", auth);
app.post("/sync/stat", jsonBody, statController);
app.post("/sync/pull", jsonBody, pullController);
app.post("/sync/push", jsonBody, pushController);

app.notFound((c) => c.json({ status: 404, message: "not_found", data: null }, 404));

app.onError((error, c) => {
  if (error instanceof HTTPException) {
    // bearer-auth builds its own JSON 401 response; keep it as-is.
    if (error.res) return error.res;
    return c.json({ status: error.status, message: error.message, data: null }, error.status);
  }
  if (error instanceof BadRequest) {
    return c.json({ status: 400, message: error.message, data: null }, 400);
  }
  if (error instanceof NotFound) {
    return c.json({ status: 404, message: error.message, data: null }, 404);
  }
  console.error("unhandled request error", error.name, error.message);
  return c.json({ status: 500, message: "internal_error", data: null }, 500);
});

export default app;
