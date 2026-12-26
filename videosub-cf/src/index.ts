import { Hono } from "hono";
import { contextStorage } from "hono/context-storage";
import { health } from "./controllers/health";
import { pullController, pushController, statController } from "./controllers/sync";
import { auth } from "./middlewares/auth";
import { etag } from "./middlewares/etag";
import { jsonBody } from "./middlewares/json-body";
import { logger } from "./middlewares/logger";
import { requestId } from "./middlewares/request-id";
import { handleError } from "./utils/error-handler";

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

app.onError(handleError);

export default app;
