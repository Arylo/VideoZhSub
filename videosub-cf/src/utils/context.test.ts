import { env } from "cloudflare:test";
import { Hono } from "hono";
import { contextStorage } from "hono/context-storage";
import { describe, expect, it } from "vitest";
import type { Env } from "../index";
import { getContext, getDB, getEnv, getKV, tryGetContext } from "./context";

type ProbeEnv = {
  Bindings: Env;
  Variables: { label: string };
};

function probeApp() {
  const app = new Hono<ProbeEnv>();
  app.use(contextStorage());
  app.use(async (c, next) => {
    c.set("label", c.req.query("label") ?? "");
    await next();
  });
  app.get("/probe", async (c) => {
    await new Promise((resolve) => setTimeout(resolve, Number(c.req.query("delay") ?? 0)));
    const current = getContext<ProbeEnv>();
    return c.json({
      label: current.get("label"),
      sameContext: current === c,
      sameEnv: current.env === c.env,
      db: current.env.DB === env.DB,
      dbViaGetDB: getDB() === c.env.DB,
      kvViaGetKV: getKV() === c.env.KV,
      afterAwait: getContext<ProbeEnv>().var.label,
    });
  });
  return app;
}

describe("context-storage", () => {
  it("getContext 跨越 await 仍是同一个请求的上下文，并发请求互不串", async () => {
    const app = probeApp();
    const [slow, fast] = await Promise.all([
      app.request("/probe?label=slow&delay=30", undefined, env),
      app.request("/probe?label=fast", undefined, env),
    ]);
    expect(await slow.json()).toEqual({
      label: "slow",
      sameContext: true,
      sameEnv: true,
      db: true,
      dbViaGetDB: true,
      kvViaGetKV: true,
      afterAwait: "slow",
    });
    expect(await fast.json()).toEqual({
      label: "fast",
      sameContext: true,
      sameEnv: true,
      db: true,
      dbViaGetDB: true,
      kvViaGetKV: true,
      afterAwait: "fast",
    });
  });

  it("请求外没有上下文：tryGetContext 返回 undefined，getContext/getEnv/getDB/getKV 抛错", () => {
    expect(tryGetContext()).toBeUndefined();
    expect(() => getContext()).toThrow("Context is not available");
    expect(() => getEnv()).toThrow("Context is not available");
    expect(() => getDB()).toThrow("Context is not available");
    expect(() => getKV()).toThrow("Context is not available");
  });
});
