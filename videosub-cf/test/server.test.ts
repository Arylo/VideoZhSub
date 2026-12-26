import { env, SELF } from "cloudflare:test";
import { Hono } from "hono";
import { contextStorage } from "hono/context-storage";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Env } from "../src/index";
import { jsonBody } from "../src/middlewares/json-body";
import { auth } from "../src/middlewares/auth";
import { pullController, pushController, statController } from "../src/controllers/sync";
import { push, type PushResult } from "../src/services/push";
import { handleError } from "../src/utils/error-handler";
import { BadRequest } from "../src/utils/errors";

const TOKEN = "test-token";
const AUTH = {
  Authorization: `Bearer ${TOKEN}`,
  "Content-Type": "application/json",
};

type PullResult = {
  rows: Record<string, unknown>[];
  cursor: string | null;
  nextRev: string | null;
};

type StatResult = { nextRev: string | null };

type Envelope<T> = { status: number; message: string; data: T };

function lineRow(id: string, createdAt = 1) {
  return { id, src_text: `source ${id}`, src_lang: "en", tgt_lang: "zh", created_at: createdAt };
}

function trRow(lineId: string, overrides: Record<string, unknown> = {}) {
  return {
    line_id: lineId,
    engine: "engine-a",
    text: "translation",
    score: 0.5,
    created_at: 10,
    updated_at: 10,
    ...overrides,
  };
}

async function post(path: string, body: unknown, headers: Record<string, string> = AUTH) {
  return SELF.fetch(`https://videosub.test${path}`, {
    method: "POST",
    headers,
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

async function postJson<T>(path: string, body: unknown, headers: Record<string, string> = AUTH) {
  const response = await post(path, body, headers);
  const text = await response.text();
  expect(response.status, text).toBe(200);
  const envelope = JSON.parse(text) as Envelope<T>;
  expect(Object.keys(envelope).sort()).toEqual(["data", "message", "status"]);
  expect(envelope.status).toBe(200);
  expect(envelope.message).toBe("ok");
  return envelope.data;
}

async function pushRows(table: "line" | "tr", rows: unknown[], modelId?: string): Promise<PushResult> {
  const body: Record<string, unknown> = { table, rows };
  if (table === "tr") body.modelId = modelId ?? "m1";
  return postJson<PushResult>("/sync/push", body);
}

async function statFor(
  table: "line" | "tr" | "best" | "model",
  localRev?: string,
  modelId?: string,
): Promise<StatResult> {
  const body: Record<string, unknown> = { table };
  if (localRev !== undefined) body.localRev = localRev;
  if (modelId !== undefined) body.modelId = modelId;
  return postJson<StatResult>("/sync/stat", body);
}

async function pullFor(
  table: "line" | "tr" | "best" | "model",
  rev: string,
  cursor?: string,
  modelId?: string,
): Promise<PullResult> {
  const body: Record<string, unknown> = { table, rev };
  if (cursor !== undefined) body.cursor = cursor;
  if (modelId !== undefined) body.modelId = modelId;
  return postJson<PullResult>("/sync/pull", body);
}

async function all<T>(statement: string, ...values: unknown[]): Promise<T[]> {
  const result = await env.DB.prepare(statement)
    .bind(...values)
    .all<T>();
  return result.results;
}

async function count(table: string, where = "1=1", value = ""): Promise<number> {
  const statement = env.DB.prepare(`SELECT COUNT(*) AS n FROM ${table} WHERE ${where}`);
  const row = await (where.includes("?") ? statement.bind(value) : statement).first<{
    n: number;
  }>();
  return row?.n ?? 0;
}

beforeEach(async () => {
  await env.KV.put("token", TOKEN);
  await env.DB.prepare("DROP TRIGGER IF EXISTS injected_failure").run();
  for (const table of ["best", "tr", "line", "model", "rev"]) {
    await env.DB.prepare(`DELETE FROM ${table}`).run();
  }
});

describe("编号创建时间", () => {
  it("初始 model 编号用毫秒，模型业务时间仍用秒", async () => {
    const seed = env.TEST_MIGRATIONS.find((migration) => migration.name === "0001_seed_models.sql");
    expect(seed).toBeDefined();
    await env.DB.batch(seed!.queries.map((query) => env.DB.prepare(query)));
    expect(await all("SELECT source, created_at FROM rev")).toEqual([{ source: "model", created_at: 1797364725000 }]);
    expect(await count("model")).toBe(23);
    expect(await all("SELECT DISTINCT updated_at FROM model")).toEqual([{ updated_at: 1797364725 }]);
  });

  it("line、tr 与 best 的新编号用服务端整数毫秒，不改变业务行的秒时间", async () => {
    const before = Date.now();
    await pushRows("line", [lineRow("L1", 123.25)]);
    await pushRows("tr", [trRow("L1", { created_at: 124.5, updated_at: 125.75 })]);
    const after = Date.now();
    const revisions = await all<{ source: string; created_at: number }>(
      "SELECT source, created_at FROM rev ORDER BY id",
    );
    expect(revisions.map((row) => row.source)).toEqual(["line", "tr:m1", "best"]);
    for (const row of revisions) {
      expect(Number.isInteger(row.created_at)).toBe(true);
      expect(row.created_at).toBeGreaterThanOrEqual(before);
      expect(row.created_at).toBeLessThanOrEqual(after);
    }
    expect(await all("SELECT created_at FROM line")).toEqual([{ created_at: 123.25 }]);
    for (const table of ["tr", "best"]) {
      expect(await all(`SELECT created_at, updated_at FROM ${table}`)).toEqual([
        { created_at: 124.5, updated_at: 125.75 },
      ]);
    }
  });
});

describe("HTTP 外壳", () => {
  it("health 不需要 token，有 request-id 和 ETag，可按 ETag 返回 304", async () => {
    const response = await SELF.fetch("https://videosub.test/health");
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ status: 200, message: "ok", data: null });
    expect(response.headers.get("x-request-id")).toBeTruthy();
    const etag = response.headers.get("etag");
    expect(etag).toBeTruthy();

    const cached = await SELF.fetch("https://videosub.test/health", {
      headers: { "If-None-Match": etag ?? "" },
    });
    expect(cached.status).toBe(304);
  });

  it("业务接口需要 KV 里的 bearer token，支持逗号分隔的轮换 token", async () => {
    const missing = await post("/sync/stat", { table: "line" }, {});
    expect(missing.status).toBe(401);
    expect(await missing.json()).toEqual({ status: 401, message: "unauthorized", data: null });
    const wrong = await post("/sync/stat", { table: "line" }, { Authorization: "Bearer wrong" });
    expect(wrong.status).toBe(401);
    expect(await wrong.json()).toEqual({ status: 401, message: "unauthorized", data: null });
    const notFound = await post("/check", {});
    expect(notFound.status).toBe(404);
    expect(await notFound.json()).toEqual({ status: 404, message: "not_found", data: null });

    await env.KV.put("token", "old-token, new-token");
    const ok = await post(
      "/sync/stat",
      { table: "line" },
      { Authorization: "Bearer new-token", "Content-Type": "application/json" },
    );
    expect(ok.status).toBe(200);
  });

  it("畸形鉴权头的 HTTP 与正文均为 400，缺凭据或错误 token 仍为 401", async () => {
    for (const header of ["Basic example", "Bearer", "Bearer abc!"]) {
      const response = await post("/sync/stat", { table: "line" }, { Authorization: header });
      expect(response.status).toBe(400);
      expect(await response.json()).toEqual({ status: 400, message: "unauthorized", data: null });
      expect(response.headers.get("WWW-Authenticate")).toContain('error="invalid_request"');
    }
    for (const header of ["", "Bearer wrong"]) {
      const response = await post("/sync/stat", { table: "line" }, { Authorization: header });
      expect(response.status).toBe(401);
      expect(await response.json()).toEqual({ status: 401, message: "unauthorized", data: null });
    }
  });

  it("拒绝坏 JSON、未知表、缺 modelId、非法行和超过 1000 行的请求", async () => {
    const badJson = await post("/sync/stat", "{");
    expect(badJson.status).toBe(400);
    expect(await badJson.json()).toEqual({
      status: 400,
      message: expect.any(String),
      data: null,
    });
    expect((await post("/sync/stat", [])).status).toBe(400);
    expect((await post("/sync/stat", { table: "nope" })).status).toBe(400);
    expect((await post("/sync/stat", { table: "line", modelId: "x" })).status).toBe(400);
    expect((await post("/sync/stat", { table: "tr" })).status).toBe(400);
    expect((await post("/sync/pull", { table: "line" })).status).toBe(400);
    expect((await post("/sync/pull", { table: "line", rev: "unknown" })).status).toBe(400);
    expect((await post("/sync/push", { table: "best", rows: [] })).status).toBe(400);
    expect((await post("/sync/push", { table: "tr", rows: [] })).status).toBe(400);
    expect(
      (
        await post("/sync/push", {
          table: "line",
          rows: Array.from({ length: 1001 }, (_, i) => lineRow(`L${i}`)),
        })
      ).status,
    ).toBe(400);
    expect(
      (
        await post("/sync/push", {
          table: "tr",
          modelId: "m1",
          rows: Array.from({ length: 1001 }, (_, i) => trRow(`L${i}`)),
        })
      ).status,
    ).toBe(400);
    expect((await post("/sync/push", { table: "line", rows: [lineRow("L1"), lineRow("L1")] })).status).toBe(400);
    expect(
      (
        await post("/sync/push", {
          table: "tr",
          modelId: "m1",
          rows: [trRow("L1"), trRow("L1")],
        })
      ).status,
    ).toBe(400);
    expect(
      (
        await post("/sync/push", {
          table: "tr",
          modelId: "m1",
          rows: [{ ...trRow("L1"), model_id: "m2" }],
        })
      ).status,
    ).toBe(400);
    expect(
      (
        await post("/sync/push", {
          table: "line",
          rows: [{ ...lineRow("L1"), src_text: 3 }],
        })
      ).status,
    ).toBe(400);
  });
});

describe("stat 与 pull 的游标", () => {
  it("stat 返回 localRev 之后的第一条 rev；pull 整条后给出下一条 rev", async () => {
    expect((await statFor("line")).nextRev).toBeNull();

    const first = await pushRows("line", [lineRow("L1")]);
    expect(first.rev).toBeTruthy();
    const rev1 = first.rev as string;
    expect((await statFor("line")).nextRev).toBe(rev1);
    expect((await statFor("line", rev1)).nextRev).toBeNull();

    const second = await pushRows("line", [lineRow("L2")]);
    const rev2 = second.rev as string;
    expect(rev2).not.toBe(rev1);
    // 不带 localRev 时仍从最早待拉的那条开始，而不是直接返回最新。
    expect((await statFor("line")).nextRev).toBe(rev1);
    expect((await statFor("line", rev1)).nextRev).toBe(rev2);
    expect((await statFor("line", rev2)).nextRev).toBeNull();

    const firstPull = await pullFor("line", rev1);
    expect(firstPull.rows.map((row) => row.id)).toEqual(["L1"]);
    expect(firstPull.cursor).toBeNull();
    expect(firstPull.nextRev).toBe(rev2);
    expect(firstPull.rows[0]).not.toHaveProperty("rev");
  });

  it("不能拿别的流的 rev 当作 localRev 或拉取凭据", async () => {
    const linePush = await pushRows("line", [lineRow("L1")]);
    const rev = linePush.rev as string;
    expect((await post("/sync/stat", { table: "tr", modelId: "m1", localRev: rev })).status).toBe(400);
    expect((await post("/sync/pull", { table: "tr", modelId: "m1", rev })).status).toBe(400);
    expect((await post("/sync/pull", { table: "line", rev })).status).toBe(200);
  });

  it("一个 rev 超过 1000 行时逐页拉完才给出 nextRev", async () => {
    const rev1 = "REV-BIG-1";
    const rev2 = "REV-LATER-2";
    await env.DB.prepare(
      `WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i < 1000)
       INSERT INTO line (id, src_text, src_lang, tgt_lang, created_at, rev)
       SELECT printf('L%05d', i), 's', 'en', 'zh', i, ?1 FROM n`,
    )
      .bind(rev1)
      .run();
    await env.DB.prepare("INSERT INTO rev (rev, source, created_at) VALUES (?1, 'line', 1)").bind(rev1).run();
    await env.DB.prepare(
      "INSERT INTO line (id, src_text, src_lang, tgt_lang, created_at, rev) VALUES ('L99999', 's', 'en', 'zh', 1, ?1)",
    )
      .bind(rev2)
      .run();
    await env.DB.prepare("INSERT INTO rev (rev, source, created_at) VALUES (?1, 'line', 2)").bind(rev2).run();

    const page1 = await pullFor("line", rev1);
    expect(page1.rows).toHaveLength(1000);
    expect(page1.cursor).toBe("L00999");
    expect(page1.nextRev).toBeNull();

    const page2 = await pullFor("line", rev1, page1.cursor ?? "");
    expect(page2.rows).toHaveLength(1);
    expect(page2.rows[0]?.id).toBe("L01000");
    expect(page2.cursor).toBeNull();
    expect(page2.nextRev).toBe(rev2);
  });
});

describe("push line", () => {
  it("同批新行共用一个 rev；重复推送不产生新 rev，不改行", async () => {
    const l1 = lineRow("L1");
    const l2 = lineRow("L2");
    const first = await pushRows("line", [l1, l2]);
    expect(first.rev).toBeTruthy();
    expect(first.results.map((result) => result.status)).toEqual(["written", "written"]);
    expect(new Set(first.results.map((result) => result.rev))).toEqual(new Set([first.rev]));
    expect(await count("rev", "source = ?", "line")).toBe(1);

    const replay = await pushRows("line", [l1, l2]);
    expect(replay.rev).toBeNull();
    expect(replay.results.map((result) => result.status)).toEqual(["unchanged", "unchanged"]);
    expect(replay.results.map((result) => result.rev)).toEqual([first.rev, first.rev]);
    expect(await count("rev", "source = ?", "line")).toBe(1);

    const l3 = lineRow("L3");
    const mixed = await pushRows("line", [l1, l3]);
    expect(mixed.rev).toBeTruthy();
    expect(mixed.rev).not.toBe(first.rev);
    expect(mixed.results.map((result) => result.status)).toEqual(["unchanged", "written"]);
    expect(mixed.results[0]?.rev).toBe(first.rev);
    expect(mixed.results[1]?.rev).toBe(mixed.rev);
    expect(await count("rev", "source = ?", "line")).toBe(2);
  });

  it("同 id 的 line 内容不可变；一个坏行使整批不落库、不发 rev", async () => {
    const original = lineRow("L1");
    const first = await pushRows("line", [original]);
    const changed = { ...original, src_text: "different" };
    const rejected = await post("/sync/push", {
      table: "line",
      rows: [lineRow("L2"), changed],
    });
    expect(rejected.status).toBe(400);
    expect((await statFor("line")).nextRev).toBe(first.rev);
    expect(await count("line")).toBe(1);
    expect(await count("rev", "source = ?", "line")).toBe(1);
  });

  it("无效原文逐行拒绝 invalid_source，全拒时不写 line 或 rev", async () => {
    const texts = ["", " \t\n\u00a0\u3000", "，。！？…", "😀👩‍💻", "\u0301\u200d"];
    const rows = texts.map((src_text, i) => ({ ...lineRow(`BAD-SRC-${i}`), src_text }));
    const result = await pushRows("line", rows);
    expect(result).toEqual({
      rev: null,
      results: rows.map((row) => ({
        id: row.id,
        status: "rejected",
        reason: "invalid_source",
        rev: null,
      })),
    });
    expect(await count("line")).toBe(0);
    expect(await count("rev")).toBe(0);
  });

  it("语言须为短语种码或 FLORES 码，无效时逐行拒绝 invalid_language", async () => {
    const bad = ["", "EN", "en\n", "english", "zh-CN", "eng_Latin", "eng_latn", "eng_LATN"];
    const rows = bad.map((code, i) => ({
      ...lineRow(`BAD-LANG-${i}`),
      ...(i % 2 ? { tgt_lang: code } : { src_lang: code }),
    }));
    const result = await pushRows("line", rows);
    expect(result).toEqual({
      rev: null,
      results: rows.map((row) => ({
        id: row.id,
        status: "rejected",
        reason: "invalid_language",
        rev: null,
      })),
    });
    expect(await count("line")).toBe(0);
    expect(await count("rev")).toBe(0);
  });

  it("原文与语言混批只拒绝坏行，原文原因优先，有效行照常写入", async () => {
    const rows = [
      { ...lineRow("BAD-BOTH"), src_text: "！？", src_lang: "EN" },
      lineRow("OK-EN"),
      { ...lineRow("BAD-LANG"), tgt_lang: "" },
      { ...lineRow("OK-FLORES"), src_lang: "jpn_Jpan", tgt_lang: "zho_Hans" },
      { ...lineRow("OK-NUM"), src_text: "123" },
    ];
    const result = await pushRows("line", rows);
    expect(result.rev).toBeTruthy();
    expect(result.results).toEqual([
      { id: "BAD-BOTH", status: "rejected", reason: "invalid_source", rev: null },
      { id: "OK-EN", status: "written", rev: result.rev },
      { id: "BAD-LANG", status: "rejected", reason: "invalid_language", rev: null },
      { id: "OK-FLORES", status: "written", rev: result.rev },
      { id: "OK-NUM", status: "written", rev: result.rev },
    ]);
    expect(await all("SELECT id FROM line ORDER BY id")).toEqual([
      { id: "OK-EN" },
      { id: "OK-FLORES" },
      { id: "OK-NUM" },
    ]);
    expect(await count("rev", "source = ?", "line")).toBe(1);
  });

  it("无效请求行先逐行拒绝，不进入既有内容冲突检查", async () => {
    const original = lineRow("L1");
    const first = await pushRows("line", [original]);
    const result = await pushRows("line", [{ ...original, src_text: "   " }]);
    expect(result).toEqual({
      rev: null,
      results: [{ id: "L1", status: "rejected", reason: "invalid_source", rev: null }],
    });
    expect(await all("SELECT id, src_text, rev FROM line")).toEqual([
      { id: "L1", src_text: "source L1", rev: first.rev },
    ]);
    expect(await count("rev", "source = ?", "line")).toBe(1);
  });

  it("同 id 的 line 只有内容不可变，created_at 不改写已有行", async () => {
    const original = lineRow("L1", 1);
    const first = await pushRows("line", [original]);
    const replay = await pushRows("line", [lineRow("L1", 2)]);
    expect(replay.rev).toBeNull();
    expect(replay.results).toEqual([{ id: "L1", status: "unchanged", rev: first.rev }]);
    expect(await all("SELECT created_at, src_text FROM line WHERE id = 'L1'")).toEqual([
      { created_at: 1, src_text: "source L1" },
    ]);
    expect(await count("rev", "source = ?", "line")).toBe(1);
  });

  it("并发写入冲突时整批不落库并返回 400", async () => {
    const originalBatch = env.DB.batch.bind(env.DB);
    let competitorWritten = false;
    const racing = new Proxy(env.DB, {
      get(target, prop) {
        if (prop === "batch") {
          return async (statements: Parameters<D1Database["batch"]>[0]) => {
            if (!competitorWritten) {
              competitorWritten = true;
              await env.DB.prepare("INSERT INTO rev (rev, source, created_at) VALUES ('COMPETITOR', 'line', 1)").run();
              const competitor = lineRow("L2");
              await env.DB.prepare(
                "INSERT INTO line (id, src_text, src_lang, tgt_lang, created_at, rev) VALUES (?1, ?2, ?3, ?4, ?5, 'COMPETITOR')",
              )
                .bind(
                  competitor.id,
                  competitor.src_text,
                  competitor.src_lang,
                  competitor.tgt_lang,
                  competitor.created_at,
                )
                .run();
            }
            return originalBatch(statements);
          };
        }
        const value = Reflect.get(target, prop, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    }) as D1Database;

    let caught: unknown;
    const racingApp = new Hono<{ Bindings: Env }>();
    racingApp.use(contextStorage());
    racingApp.post("/push", async () => {
      try {
        await push({ table: "line", source: "line" }, [
          lineRow("L3"),
          { ...lineRow("L2"), src_text: "competitor text" },
        ]);
      } catch (error) {
        caught = error;
      }
      return new Response(null, { status: 204 });
    });
    const response = await racingApp.request("/push", { method: "POST" }, { DB: racing, KV: env.KV });
    expect(response.status).toBe(204);
    expect(caught).toBeInstanceOf(BadRequest);
    expect((caught as Error).message).toContain("line id conflict");
    expect(competitorWritten).toBe(true);
    expect(await count("line")).toBe(1);
    expect(await count("line", "id = ?", "L3")).toBe(0);
    expect(await all("SELECT id, src_text FROM line")).toEqual([{ id: "L2", src_text: "source L2" }]);
    expect(await count("rev", "source = ?", "line")).toBe(1);
  });
});

describe("push tr 的冲突裁决", () => {
  it("高分胜；分数相同时新 updated_at 胜；同分同时间服务端当前行胜", async () => {
    const first = await pushRows("tr", [trRow("L1", { score: 0.8, updated_at: 10, text: "A" })]);
    const rev1 = first.rev as string;
    expect(rev1).toBeTruthy();

    const lower = await pushRows("tr", [trRow("L1", { score: 0.7, updated_at: 99, text: "B" })]);
    expect(lower.rev).toBeNull();
    expect(lower.results[0]).toEqual({ id: "L1", status: "conflict", rev: rev1 });

    const older = await pushRows("tr", [trRow("L1", { score: 0.8, updated_at: 9, text: "B" })]);
    expect(older.rev).toBeNull();
    expect(older.results[0]?.status).toBe("conflict");

    const newer = await pushRows("tr", [trRow("L1", { score: 0.8, updated_at: 11, text: "B" })]);
    const rev2 = newer.rev as string;
    expect(rev2).not.toBe(rev1);
    expect(newer.results[0]?.status).toBe("written");

    const nullScore = await pushRows("tr", [trRow("L1", { score: null, updated_at: 100, text: "C" })]);
    expect(nullScore.rev).toBeNull();
    expect(nullScore.results).toEqual([{ id: "L1", status: "rejected", reason: "invalid_score", rev: null }]);
    expect(await all("SELECT text, score, rev FROM tr WHERE line_id = 'L1'")).toEqual([
      { text: "B", score: 0.8, rev: rev2 },
    ]);

    const higher = await pushRows("tr", [trRow("L1", { score: 0.9, updated_at: 1, text: "C" })]);
    const rev3 = higher.rev as string;
    expect(higher.results[0]?.status).toBe("written");

    const same = await pushRows("tr", [trRow("L1", { score: 0.9, updated_at: 1, text: "C" })]);
    expect(same.rev).toBeNull();
    expect(same.results[0]).toEqual({ id: "L1", status: "unchanged", rev: rev3 });

    const ambiguous = await pushRows("tr", [trRow("L1", { score: 0.9, updated_at: 1, text: "D" })]);
    expect(ambiguous.rev).toBeNull();
    expect(ambiguous.results[0]).toEqual({ id: "L1", status: "conflict", rev: rev3 });
    expect(await count("tr", "model_id = ?", "m1")).toBe(1);
    const stored = await all<{ text: string; rev: string }>(
      "SELECT text, rev FROM tr WHERE line_id = 'L1' AND model_id = 'm1'",
    );
    expect(stored[0]).toEqual({ text: "C", rev: rev3 });
  });

  it("无效译文全拒绝且优先于 invalid_score，不写 tr、best 或 rev", async () => {
    const texts = ["", " \t\n\u00a0\u3000", "，。！？…", "！＠＃＄％", "+−×÷=", "😀👩‍💻🏳️‍🌈", "\u0301\u200d\ufe0f"];
    const rows = texts.map((text, i) => trRow(`BAD-${i}`, { text, score: i % 2 ? null : 100 }));
    const result = await pushRows("tr", rows);
    expect(result).toEqual({
      rev: null,
      results: rows.map((row) => ({
        id: row.line_id,
        status: "rejected",
        reason: "invalid_translation",
        rev: null,
      })),
    });
    expect(await count("tr")).toBe(0);
    expect(await count("best")).toBe(0);
    expect(await count("rev")).toBe(0);
  });

  it("译文与分数混批同序处理，无效译文不覆盖 tr 或派生 best", async () => {
    const first = await pushRows("tr", [trRow("OLD"), trRow("SAME"), trRow("CONFLICT")]);
    const oldBest = await all("SELECT * FROM best WHERE line_id = 'OLD'");
    const result = await pushRows("tr", [
      trRow("EMPTY", { text: "", score: null }),
      trRow("OLD", { text: "😀！？", score: 100, updated_at: 99 }),
      trRow("ZERO", { text: "0", score: 0 }),
      trRow("SCORE", { text: "有效", score: null }),
      trRow("SAME"),
      trRow("CONFLICT", { text: "different", score: 0 }),
      trRow("UNICODE", { text: "　译文！😀", score: 100 }),
    ]);
    expect(result.rev).toBeTruthy();
    expect(result.results).toEqual([
      { id: "EMPTY", status: "rejected", reason: "invalid_translation", rev: null },
      { id: "OLD", status: "rejected", reason: "invalid_translation", rev: null },
      { id: "ZERO", status: "written", rev: result.rev },
      { id: "SCORE", status: "rejected", reason: "invalid_score", rev: null },
      { id: "SAME", status: "unchanged", rev: first.rev },
      { id: "CONFLICT", status: "conflict", rev: first.rev },
      { id: "UNICODE", status: "written", rev: result.rev },
    ]);
    expect(await all("SELECT text, rev FROM tr WHERE line_id = 'OLD'")).toEqual([
      { text: "translation", rev: first.rev },
    ]);
    expect(await all("SELECT * FROM best WHERE line_id = 'OLD'")).toEqual(oldBest);
    expect(await all("SELECT line_id, text FROM best WHERE line_id IN ('ZERO', 'UNICODE') ORDER BY line_id")).toEqual([
      { line_id: "UNICODE", text: "　译文！😀" },
      { line_id: "ZERO", text: "0" },
    ]);
    expect(await count("tr")).toBe(5);
    expect(await count("best")).toBe(5);
    expect(await count("rev", "source = ?", "tr:m1")).toBe(2);
    expect(await count("rev", "source = ?", "best")).toBe(2);
  });

  it("Unicode Letter 和 Number 均有效，保留原文且可成为 best", async () => {
    const texts = [
      "a",
      "é",
      "e\u0301",
      "中文",
      "かな",
      "한",
      "𠀀",
      "𐐀",
      "0",
      "１２３",
      "١",
      "Ⅷ",
      "½",
      "𝟘",
      "😀a！",
      "\0a",
    ];
    const rows = texts.map((text, i) => trRow(`VALID-${i}`, { text }));
    const result = await pushRows("tr", rows);
    expect(result.rev).toBeTruthy();
    expect(result.results).toEqual(rows.map((row) => ({ id: row.line_id, status: "written", rev: result.rev })));
    for (const table of ["tr", "best"]) {
      expect(await all(`SELECT line_id, text FROM ${table} ORDER BY line_id`)).toEqual(
        rows.map(({ line_id, text }) => ({ line_id, text })).sort((a, b) => a.line_id.localeCompare(b.line_id)),
      );
    }
  });

  it("拒收高分无效译文不会让另一模型的 best 被替换", async () => {
    await pushRows("tr", [trRow("L1", { text: "有效译文", score: 0 })]);
    const before = await all("SELECT * FROM best");
    const result = await pushRows("tr", [trRow("L1", { text: "……😀", score: 100 })], "m2");
    expect(result).toEqual({
      rev: null,
      results: [{ id: "L1", status: "rejected", reason: "invalid_translation", rev: null }],
    });
    expect(await all("SELECT * FROM best")).toEqual(before);
    expect(await count("tr")).toBe(1);
    expect(await count("rev")).toBe(2);
  });

  it("缺失或 null 分数逐行拒绝，全拒绝不写 tr、best 或 rev", async () => {
    const result = await pushRows("tr", [trRow("missing", { score: undefined }), trRow("null", { score: null })]);
    expect(result).toEqual({
      rev: null,
      results: [
        { id: "missing", status: "rejected", reason: "invalid_score", rev: null },
        { id: "null", status: "rejected", reason: "invalid_score", rev: null },
      ],
    });
    expect(await count("tr")).toBe(0);
    expect(await count("best")).toBe(0);
    expect(await count("rev")).toBe(0);
    expect(await pushRows("tr", [])).toEqual({ rev: null, results: [] });
  });

  it("缺分与有效行混批保持回执顺序，0 分有效，冲突和未变仍返回旧 rev", async () => {
    const first = await pushRows("tr", [trRow("L1", { score: 0.9 }), trRow("L5", { score: 0.6 })]);
    const batch = await pushRows("tr", [
      trRow("L2", { score: undefined }),
      trRow("L1", { score: 0.1, updated_at: 99 }),
      trRow("L3", { score: 0 }),
      trRow("L4", { score: null }),
      trRow("L5", { score: 0.6 }),
      trRow("L6"),
    ]);
    expect(batch.rev).toBeTruthy();
    expect(batch.results).toEqual([
      { id: "L2", status: "rejected", reason: "invalid_score", rev: null },
      { id: "L1", status: "conflict", rev: first.rev },
      { id: "L3", status: "written", rev: batch.rev },
      { id: "L4", status: "rejected", reason: "invalid_score", rev: null },
      { id: "L5", status: "unchanged", rev: first.rev },
      { id: "L6", status: "written", rev: batch.rev },
    ]);
    expect(await all("SELECT line_id, score FROM tr ORDER BY line_id")).toEqual([
      { line_id: "L1", score: 0.9 },
      { line_id: "L3", score: 0 },
      { line_id: "L5", score: 0.6 },
      { line_id: "L6", score: 0.5 },
    ]);
    expect(await count("best")).toBe(4);
    expect(await count("rev", "source = ?", "tr:m1")).toBe(2);
    expect(await count("rev", "source = ?", "best")).toBe(2);
    const noWrite = await pushRows("tr", [trRow("L3", { score: 0 }), trRow("L4", { score: null })]);
    expect(noWrite).toEqual({
      rev: null,
      results: [
        { id: "L3", status: "unchanged", rev: batch.rev },
        { id: "L4", status: "rejected", reason: "invalid_score", rev: null },
      ],
    });
    expect(await count("rev")).toBe(4);
  });

  it("越界分数逐条 invalid_score，全拒绝不写 tr、best 或 rev", async () => {
    for (const score of [-0.01, 101, 100.0001]) {
      const result = await pushRows("tr", [trRow("L1", { score, updated_at: 50 })]);
      expect(result).toEqual({
        rev: null,
        results: [{ id: "L1", status: "rejected", reason: "invalid_score", rev: null }],
      });
      expect(await count("tr")).toBe(0);
      expect(await count("best")).toBe(0);
      expect(await count("rev")).toBe(0);
    }
    const mixed = await pushRows("tr", [
      trRow("LOW", { score: -0.01 }),
      trRow("MISSING", { score: undefined }),
      trRow("HIGH", { score: 101 }),
      trRow("NULL", { score: null }),
      trRow("OVER", { score: 100.0001 }),
    ]);
    expect(mixed).toEqual({
      rev: null,
      results: [
        { id: "LOW", status: "rejected", reason: "invalid_score", rev: null },
        { id: "MISSING", status: "rejected", reason: "invalid_score", rev: null },
        { id: "HIGH", status: "rejected", reason: "invalid_score", rev: null },
        { id: "NULL", status: "rejected", reason: "invalid_score", rev: null },
        { id: "OVER", status: "rejected", reason: "invalid_score", rev: null },
      ],
    });
    expect(await count("tr")).toBe(0);
    expect(await count("best")).toBe(0);
    expect(await count("rev")).toBe(0);
  });

  it("越界、缺分与有效行混批：有效行照写，回执同序，越界不覆盖已有行", async () => {
    const first = await pushRows("tr", [trRow("OLD", { score: 0.9, updated_at: 10 })]);
    const batch = await pushRows("tr", [
      trRow("LOW", { score: -0.01, updated_at: 99 }),
      trRow("OLD", { score: 101, updated_at: 100 }),
      trRow("MISSING", { score: undefined }),
      trRow("ZERO", { score: 0 }),
      trRow("HUNDRED", { score: 100 }),
      trRow("OVER", { score: 100.0001, updated_at: 99 }),
      trRow("NULL", { score: null }),
    ]);
    expect(batch.rev).toBeTruthy();
    expect(batch.rev).not.toBe(first.rev);
    expect(batch.results).toEqual([
      { id: "LOW", status: "rejected", reason: "invalid_score", rev: null },
      { id: "OLD", status: "rejected", reason: "invalid_score", rev: null },
      { id: "MISSING", status: "rejected", reason: "invalid_score", rev: null },
      { id: "ZERO", status: "written", rev: batch.rev },
      { id: "HUNDRED", status: "written", rev: batch.rev },
      { id: "OVER", status: "rejected", reason: "invalid_score", rev: null },
      { id: "NULL", status: "rejected", reason: "invalid_score", rev: null },
    ]);
    expect(await all("SELECT line_id, score FROM tr ORDER BY line_id")).toEqual([
      { line_id: "HUNDRED", score: 100 },
      { line_id: "OLD", score: 0.9 },
      { line_id: "ZERO", score: 0 },
    ]);
    expect(await all("SELECT line_id, score FROM best ORDER BY line_id")).toEqual([
      { line_id: "HUNDRED", score: 100 },
      { line_id: "OLD", score: 0.9 },
      { line_id: "ZERO", score: 0 },
    ]);
    expect(await all("SELECT rev, text FROM tr WHERE line_id = 'OLD'")).toEqual([
      { rev: first.rev, text: "translation" },
    ]);
    expect(await count("rev", "source = ?", "tr:m1")).toBe(2);
    expect(await count("rev", "source = ?", "best")).toBe(2);
  });

  it("边界分数 0 与 100 有效", async () => {
    const zero = await pushRows("tr", [trRow("ZERO", { score: 0 })]);
    const hundred = await pushRows("tr", [trRow("HUNDRED", { score: 100 })]);
    expect(zero.results).toEqual([{ id: "ZERO", status: "written", rev: zero.rev }]);
    expect(hundred.results).toEqual([{ id: "HUNDRED", status: "written", rev: hundred.rev }]);
    expect(await all("SELECT line_id, score FROM tr ORDER BY line_id")).toEqual([
      { line_id: "HUNDRED", score: 100 },
      { line_id: "ZERO", score: 0 },
    ]);
    expect(await all("SELECT line_id, score FROM best ORDER BY line_id")).toEqual([
      { line_id: "HUNDRED", score: 100 },
      { line_id: "ZERO", score: 0 },
    ]);
    const replay = await pushRows("tr", [trRow("ZERO", { score: 0 }), trRow("HUNDRED", { score: 100 })]);
    expect(replay.rev).toBeNull();
    expect(replay.results).toEqual([
      { id: "ZERO", status: "unchanged", rev: zero.rev },
      { id: "HUNDRED", status: "unchanged", rev: hundred.rev },
    ]);
  });

  it("缺失、null、非数值与原始非有限 JSON score 都逐行 invalid_score", async () => {
    const badScores: unknown[] = ["100", true, false, [], {}];
    for (const score of badScores) {
      const result = await pushRows("tr", [trRow("BAD", { score })]);
      expect(result).toEqual({
        rev: null,
        results: [{ id: "BAD", status: "rejected", reason: "invalid_score", rev: null }],
      });
    }
    const rawInfinity = (score: string) =>
      `{"table":"tr","modelId":"m1","rows":[${JSON.stringify(trRow("VALID"))},{"line_id":"BAD","engine":"engine-a","text":"translation","score":${score},"created_at":10,"updated_at":10}]}`;
    for (const score of ["1e999", "-1e999"]) {
      const response = await post("/sync/push", rawInfinity(score));
      expect(response.status).toBe(200);
      const envelope = JSON.parse(await response.text()) as Envelope<PushResult>;
      expect(envelope.data.results[0]).toMatchObject({
        id: "VALID",
        status: score === "1e999" ? "written" : "unchanged",
      });
      expect(envelope.data.results[0]?.rev).toEqual(expect.any(String));
      expect(envelope.data.results[1]).toEqual({
        id: "BAD",
        status: "rejected",
        reason: "invalid_score",
        rev: null,
      });
    }
    expect(await all("SELECT line_id, score FROM tr ORDER BY line_id")).toEqual([{ line_id: "VALID", score: 0.5 }]);
    expect(await count("best")).toBe(1);
    expect(await count("rev")).toBe(2);
  });

  it("直接调用 push 收到 NaN、正负 Infinity 也只拒绝对应行", async () => {
    let pushed: PushResult | undefined;
    const app = new Hono<{ Bindings: Env }>();
    app.use(contextStorage());
    app.post("/push", async () => {
      pushed = await push({ table: "tr", source: "tr:m1", modelId: "m1" }, [
        trRow("NAN", { score: Number.NaN }),
        trRow("INF", { score: Number.POSITIVE_INFINITY }),
        trRow("-INF", { score: Number.NEGATIVE_INFINITY }),
        trRow("OK", { score: 0 }),
      ]);
      return new Response(null, { status: 204 });
    });
    const response = await app.request("/push", { method: "POST" }, { DB: env.DB, KV: env.KV });
    expect(response.status).toBe(204);
    const rev = pushed?.rev;
    expect(rev).toBeTruthy();
    expect(pushed?.results).toEqual([
      { id: "NAN", status: "rejected", reason: "invalid_score", rev: null },
      { id: "INF", status: "rejected", reason: "invalid_score", rev: null },
      { id: "-INF", status: "rejected", reason: "invalid_score", rev: null },
      { id: "OK", status: "written", rev },
    ]);
    expect(await all("SELECT line_id, score FROM tr")).toEqual([{ line_id: "OK", score: 0 }]);
    expect(await all("SELECT line_id, score FROM best")).toEqual([{ line_id: "OK", score: 0 }]);
    expect(await count("rev")).toBe(2);
  });

  it("云端重算 best 只从有限且 0 到 100 的 tr 候选中选", async () => {
    await env.DB.prepare(
      "INSERT INTO tr (line_id, model_id, engine, text, score, created_at, updated_at, rev) VALUES ('L1', 'm2', 'bad', '越界旧分', 200, 10, 20, 'BAD')",
    ).run();
    await env.DB.prepare(
      "INSERT INTO best (line_id, model_id, engine, text, score, created_at, updated_at, rev) SELECT line_id, model_id, engine, text, score, created_at, updated_at, 'BAD-BEST' FROM tr",
    ).run();
    const result = await pushRows("tr", [trRow("L1", { score: 0.5, text: "有效候选", updated_at: 30 })]);
    expect(result.results).toEqual([{ id: "L1", status: "written", rev: result.rev }]);
    expect(await all("SELECT model_id, text, score, rev FROM best")).toEqual([
      { model_id: "m1", text: "有效候选", score: 0.5, rev: expect.any(String) },
    ]);
    expect(await all("SELECT model_id, score FROM tr ORDER BY model_id")).toEqual([
      { model_id: "m1", score: 0.5 },
      { model_id: "m2", score: 200 },
    ]);
  });

  it("其它畸形字段仍返回 400 且整批无写入", async () => {
    const invalidRows = [
      trRow("bad", { score: undefined, engine: "" }),
      trRow("bad", { score: null, text: 3 }),
      trRow("bad", { score: null, line_id: "" }),
      trRow("bad", { score: undefined, created_at: "yesterday" }),
      trRow("bad", { score: null, updated_at: null }),
      trRow("bad", { score: null, model_id: "other" }),
      trRow("bad", { score: undefined, engine: "" }),
      trRow("bad", { score: undefined, text: 3 }),
      null,
    ];
    for (const invalid of invalidRows) {
      const response = await post("/sync/push", {
        table: "tr",
        modelId: "m1",
        rows: [trRow("valid"), invalid],
      });
      expect(response.status).toBe(400);
    }
    const duplicate = await post("/sync/push", {
      table: "tr",
      modelId: "m1",
      rows: [trRow("L1", { score: undefined }), trRow("L1")],
    });
    expect(duplicate.status).toBe(400);
    expect(await count("tr")).toBe(0);
    expect(await count("best")).toBe(0);
    expect(await count("rev")).toBe(0);
  });

  it("历史 NULL 分数的 tr 与 best 仍可拉取，有效 0 分可覆盖", async () => {
    await env.DB.prepare(
      "INSERT INTO rev (rev, source, created_at) VALUES ('OLD-TR', 'tr:m1', 1), ('OLD-BEST', 'best', 1)",
    ).run();
    await env.DB.prepare(
      "INSERT INTO tr (line_id, model_id, engine, text, score, created_at, updated_at, rev) VALUES ('L1', 'm1', 'engine-a', 'legacy', NULL, 10, 100, 'OLD-TR')",
    ).run();
    await env.DB.prepare(
      "INSERT INTO best (line_id, model_id, engine, text, score, created_at, updated_at, rev) SELECT line_id, model_id, engine, text, score, created_at, updated_at, 'OLD-BEST' FROM tr",
    ).run();
    expect((await pullFor("tr", "OLD-TR", undefined, "m1")).rows[0]).toMatchObject({ text: "legacy", score: null });
    expect((await pullFor("best", "OLD-BEST")).rows[0]).toMatchObject({ text: "legacy", score: null });
    const rejected = await pushRows("tr", [trRow("L1", { score: null, updated_at: 200 })]);
    expect(rejected).toEqual({
      rev: null,
      results: [{ id: "L1", status: "rejected", reason: "invalid_score", rev: null }],
    });
    expect(await count("rev")).toBe(2);
    expect(await all("SELECT text, score, rev FROM best")).toEqual([{ text: "legacy", score: null, rev: "OLD-BEST" }]);
    const written = await pushRows("tr", [trRow("L1", { score: 0, updated_at: 1 })]);
    expect(written.results).toEqual([{ id: "L1", status: "written", rev: written.rev }]);
    expect((await pullFor("tr", written.rev as string, undefined, "m1")).rows[0]?.score).toBe(0);
    expect(await all("SELECT score FROM best")).toEqual([{ score: 0 }]);
  });

  it("同一批里写的行共用一个新 rev，冲突/未变的行返回原来的 rev", async () => {
    const first = await pushRows("tr", [trRow("L1", { score: 0.9, updated_at: 10 })]);
    const oldRev = first.rev as string;
    const batch = await pushRows("tr", [
      trRow("L1", { score: 0.1, updated_at: 99 }),
      trRow("L2", { score: 0.5, updated_at: 10 }),
      trRow("L3", { score: 0.6, updated_at: 10 }),
    ]);
    expect(batch.rev).toBeTruthy();
    expect(batch.results.map((result) => result.status)).toEqual(["conflict", "written", "written"]);
    expect(batch.results[0]?.rev).toBe(oldRev);
    expect(batch.results[1]?.rev).toBe(batch.rev);
    expect(batch.results[2]?.rev).toBe(batch.rev);
    expect(await count("rev", "source = ?", "tr:m1")).toBe(2);
  });

  it("batch 提交后、回读前被并发覆盖，本请求仍返回 written 与自己的 rev", async () => {
    const originalBatch = env.DB.batch.bind(env.DB);
    let raced = false;
    const racing = new Proxy(env.DB, {
      get(target, prop) {
        if (prop === "batch") {
          return async (statements: Parameters<D1Database["batch"]>[0]) => {
            const result = await originalBatch(statements);
            if (!raced) {
              raced = true;
              await env.DB.prepare(
                "INSERT INTO rev (rev, source, created_at) VALUES ('COMPETITOR-TR', 'tr:m1', 2)",
              ).run();
              await env.DB.prepare(
                "UPDATE tr SET text = 'competitor', score = 0.9, updated_at = 20, rev = 'COMPETITOR-TR' WHERE line_id = 'L1' AND model_id = 'm1'",
              ).run();
            }
            return result;
          };
        }
        const value = Reflect.get(target, prop, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    }) as D1Database;

    let pushed: PushResult | undefined;
    const racingApp = new Hono<{ Bindings: Env }>();
    racingApp.use(contextStorage());
    racingApp.post("/push", async () => {
      pushed = await push({ table: "tr", source: "tr:m1", modelId: "m1" }, [
        trRow("missing", { score: undefined }),
        trRow("L1", { text: "victim", score: 0.5, updated_at: 10 }),
      ]);
      return new Response(null, { status: 204 });
    });
    const response = await racingApp.request("/push", { method: "POST" }, { DB: racing, KV: env.KV });
    expect(response.status).toBe(204);
    expect(raced).toBe(true);
    const rev = pushed?.rev;
    expect(rev).toBeTruthy();
    expect(pushed?.results).toEqual([
      { id: "missing", status: "rejected", reason: "invalid_score", rev: null },
      { id: "L1", status: "written", rev },
    ]);
    expect(await all("SELECT text, rev FROM tr WHERE line_id = 'L1' AND model_id = 'm1'")).toEqual([
      { text: "competitor", rev: "COMPETITOR-TR" },
    ]);
    expect(await count("rev", "rev = ?", rev ?? "")).toBe(1);
  });

  it("多行多 line 批量 tr 与 best 重算：并列保当前 best，混合回执同序", async () => {
    const m1Base = await pushRows("tr", [
      trRow("L1", { score: 0.8, updated_at: 10, text: "base" }),
      trRow("L2", { score: 0.6, updated_at: 10, text: "m1-l2" }),
    ]);
    const m1Rev = m1Base.rev as string;
    const bestRev1 = (await statFor("best")).nextRev as string;
    const m2L1 = await pushRows("tr", [trRow("L1", { score: 0.8, updated_at: 10, text: "m2-tie" })], "m2");
    expect(m2L1.results[0]?.status).toBe("written");
    expect((await statFor("best", bestRev1)).nextRev).toBeNull();
    const m2L2 = await pushRows("tr", [trRow("L2", { score: 0.9, updated_at: 10, text: "m2-high" })], "m2");
    expect(m2L2.results[0]?.status).toBe("written");
    const bestRev2 = (await statFor("best", bestRev1)).nextRev as string;

    const batch = await pushRows("tr", [
      trRow("L1", { score: 0.8, updated_at: 10, text: "base" }),
      trRow("L2", { score: 0.1, updated_at: 99, text: "lower" }),
      trRow("L3", { score: 0.95, updated_at: 5, text: "new-l3" }),
      trRow("L4", { score: 0.5, updated_at: 10, text: "new-l4" }),
      trRow("BAD_SCORE", { score: null }),
      trRow("BAD_TEXT", { text: "……😀" }),
    ]);
    expect(batch.rev).toBeTruthy();
    expect(batch.rev).not.toBe(m1Rev);
    expect(batch.results).toEqual([
      { id: "L1", status: "unchanged", rev: m1Rev },
      { id: "L2", status: "conflict", rev: m1Rev },
      { id: "L3", status: "written", rev: batch.rev },
      { id: "L4", status: "written", rev: batch.rev },
      { id: "BAD_SCORE", status: "rejected", reason: "invalid_score", rev: null },
      { id: "BAD_TEXT", status: "rejected", reason: "invalid_translation", rev: null },
    ]);
    const bestRev3 = (await statFor("best", bestRev2)).nextRev as string;
    expect(bestRev3).toBeTruthy();
    expect(await all("SELECT line_id, model_id, text, score, rev FROM best ORDER BY line_id")).toEqual([
      { line_id: "L1", model_id: "m1", text: "base", score: 0.8, rev: bestRev1 },
      { line_id: "L2", model_id: "m2", text: "m2-high", score: 0.9, rev: bestRev2 },
      { line_id: "L3", model_id: "m1", text: "new-l3", score: 0.95, rev: bestRev3 },
      { line_id: "L4", model_id: "m1", text: "new-l4", score: 0.5, rev: bestRev3 },
    ]);
    expect(await all("SELECT line_id, model_id, score FROM tr ORDER BY line_id, model_id")).toEqual([
      { line_id: "L1", model_id: "m1", score: 0.8 },
      { line_id: "L1", model_id: "m2", score: 0.8 },
      { line_id: "L2", model_id: "m1", score: 0.6 },
      { line_id: "L2", model_id: "m2", score: 0.9 },
      { line_id: "L3", model_id: "m1", score: 0.95 },
      { line_id: "L4", model_id: "m1", score: 0.5 },
    ]);
    expect(await count("rev", "source = ?", "tr:m1")).toBe(2);
    expect(await count("rev", "source = ?", "tr:m2")).toBe(2);
    expect(await count("rev", "source = ?", "best")).toBe(3);
  });
});

describe("派生 best 与非 tr 流", () => {
  it("tr 写入后重算 best；best 有自己的 rev，tie 保当前最佳", async () => {
    const first = await pushRows("tr", [
      trRow("L1", { score: 0.8, updated_at: 10, text: "a" }),
      trRow("L2", { score: 0.5, updated_at: 10, text: "b" }),
    ]);
    expect(first.rev).toBeTruthy();
    const bestRev1 = (await statFor("best")).nextRev;
    expect(bestRev1).toBeTruthy();
    const best1 = await pullFor("best", bestRev1 as string);
    expect(best1.rows).toHaveLength(2);
    expect(best1.rows.find((row) => row.line_id === "L1")?.model_id).toBe("m1");
    expect(best1.rows[0]).not.toHaveProperty("rev");

    const second = await pushRows("tr", [trRow("L1", { score: 0.9, updated_at: 20, text: "c" })], "m2");
    expect(second.results[0]?.status).toBe("written");
    const bestRev2 = (await statFor("best", bestRev1 as string)).nextRev;
    expect(bestRev2).toBeTruthy();
    const best2 = await pullFor("best", bestRev2 as string);
    expect(best2.rows).toHaveLength(1);
    expect(best2.rows[0]).toMatchObject({
      line_id: "L1",
      model_id: "m2",
      text: "c",
      score: 0.9,
    });

    // 同分同 updated_at：当前最佳 m2 保持不变，因此不产生新的 best rev。
    const tie = await pushRows(
      "tr",
      [trRow("L1", { score: 0.9, updated_at: 20, text: "tie", engine: "engine-b" })],
      "m3",
    );
    expect(tie.results[0]?.status).toBe("written");
    expect((await statFor("best", bestRev2 as string)).nextRev).toBeNull();
    const bestRows = await all<{ model_id: string; text: string; rev: string }>(
      "SELECT model_id, text, rev FROM best WHERE line_id = 'L1'",
    );
    expect(bestRows[0]).toEqual({ model_id: "m2", text: "c", rev: bestRev2 });

    const newer = await pushRows(
      "tr",
      [trRow("L1", { score: 0.9, updated_at: 25, text: "newer", engine: "engine-b" })],
      "m3",
    );
    expect(newer.results[0]?.status).toBe("written");
    const bestRev3 = (await statFor("best", bestRev2 as string)).nextRev;
    expect(bestRev3).toBeTruthy();
    expect((await pullFor("best", bestRev3 as string)).rows[0]).toMatchObject({
      model_id: "m3",
      text: "newer",
    });
  });

  it("tr 按 modelId 分独立流，pull 行内携带 model_id 但不携带 rev", async () => {
    const first = await pushRows("tr", [trRow("L1", { text: "m1" }), trRow("L2", { text: "m1" })], "m1");
    const second = await pushRows("tr", [trRow("L1", { text: "m2" })], "m2");
    expect(first.results.map((result) => result.status)).toEqual(["written", "written"]);
    expect(first.results[0]?.rev).toBe(first.rev);
    expect(second.rev).not.toBe(first.rev);
    expect((await statFor("tr", undefined, "m1")).nextRev).toBe(first.rev);
    expect((await statFor("tr", first.rev ?? "", "m1")).nextRev).toBeNull();
    expect((await statFor("tr", undefined, "m2")).nextRev).toBe(second.rev);

    const pulled = await pullFor("tr", first.rev as string, undefined, "m1");
    expect(pulled.rows).toHaveLength(2);
    expect(pulled.rows[0]).toMatchObject({ line_id: "L1", model_id: "m1", text: "m1" });
    expect(pulled.rows[0]).not.toHaveProperty("rev");
    expect(pulled.nextRev).toBeNull();
    expect(await count("rev", "source = ?", "tr:m1")).toBe(1);
    expect(await count("rev", "source = ?", "tr:m2")).toBe(1);
  });

  it("model 只下行：seed 的 model 可以 stat/pull；best 与 model 都不能 push", async () => {
    const modelRev = "REV-MODEL-1";
    await env.DB.prepare("INSERT INTO rev (rev, source, created_at) VALUES (?1, 'model', 1)").bind(modelRev).run();
    await env.DB.prepare(
      "INSERT INTO model (name, id, label, role, updated_at, rev) VALUES ('default', 'nllb', 'NLLB', 'translate', 123, ?1)",
    )
      .bind(modelRev)
      .run();
    expect((await statFor("model")).nextRev).toBe(modelRev);
    const pulled = await pullFor("model", modelRev);
    expect(pulled.rows).toEqual([{ name: "default", id: "nllb", label: "NLLB", role: "translate", updated_at: 123 }]);
    expect((await post("/sync/push", { table: "model", rows: [] })).status).toBe(400);
    expect((await post("/sync/push", { table: "best", rows: [] })).status).toBe(400);
  });

  it("model 以 id 为主键和分页键，name 保持唯一", async () => {
    const columns = await all<{ name: string; notnull: number; pk: number }>("PRAGMA table_info(model)");
    expect(columns.find((column) => column.name === "id")).toMatchObject({ pk: 1, notnull: 1 });
    expect(columns.find((column) => column.name === "name")).toMatchObject({ notnull: 1 });
    const modelRev = "REV-MODEL-ID-ORDER";
    await env.DB.prepare("INSERT INTO rev (rev, source, created_at) VALUES (?1, 'model', 2)").bind(modelRev).run();
    for (const [id, name] of [
      ["id-c", "name-a"],
      ["id-a", "name-c"],
      ["id-b", "name-b"],
    ]) {
      await env.DB.prepare(
        "INSERT INTO model (id, name, label, role, updated_at, rev) VALUES (?1, ?2, ?2, 'translate', 1, ?3)",
      )
        .bind(id, name, modelRev)
        .run();
    }
    const pulled = await pullFor("model", modelRev);
    expect(pulled.rows.map((row) => row.id)).toEqual(["id-a", "id-b", "id-c"]);
    expect(pulled.rows[0]).not.toHaveProperty("rev");
    await expect(
      env.DB.prepare(
        "INSERT INTO model (id, name, label, role, updated_at) VALUES ('id-x', 'name-a', 'x', 'translate', 1)",
      ).run(),
    ).rejects.toThrow();
  });
});

describe("原子性与最大批次", () => {
  it("batch 中途失败会连 tr、best、rev 一起回滚", async () => {
    await env.DB.prepare(
      "CREATE TRIGGER injected_failure BEFORE INSERT ON rev WHEN NEW.source LIKE 'tr:%' BEGIN SELECT RAISE(ABORT, 'injected'); END",
    ).run();
    const response = await post("/sync/push", {
      table: "tr",
      modelId: "m1",
      rows: [trRow("missing", { score: null }), trRow("L1")],
    });
    expect(response.status).toBe(500);
    expect(await response.json()).toEqual({
      status: 500,
      message: "internal_error",
      data: null,
    });
    expect(await count("tr")).toBe(0);
    expect(await count("best")).toBe(0);
    expect(await count("rev")).toBe(0);
  });

  it("tr push 的 D1 batch 语句数按批固定，不随行数线性增长", async () => {
    const originalBatch = env.DB.batch.bind(env.DB);
    const statementCounts: number[] = [];
    const counting = new Proxy(env.DB, {
      get(target, prop) {
        if (prop === "batch") {
          return async (statements: Parameters<D1Database["batch"]>[0]) => {
            statementCounts.push(statements.length);
            return originalBatch(statements);
          };
        }
        const value = Reflect.get(target, prop, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    }) as D1Database;

    let rows: ReturnType<typeof trRow>[] = [];
    const countingApp = new Hono<{ Bindings: Env }>();
    countingApp.use(contextStorage());
    countingApp.post("/push", async () => {
      await push({ table: "tr", source: "tr:count-model", modelId: "count-model" }, rows);
      return new Response(null, { status: 204 });
    });
    rows = Array.from({ length: 5 }, (_, i) => trRow(`C${i}`));
    expect((await countingApp.request("/push", { method: "POST" }, { DB: counting, KV: env.KV })).status).toBe(204);
    rows = Array.from({ length: 250 }, (_, i) => trRow(`D${i}`));
    expect((await countingApp.request("/push", { method: "POST" }, { DB: counting, KV: env.KV })).status).toBe(204);
    // 每条语句按批固定：1 条 tr 批量 upsert + 1 条 best 批量重算 + 2 条 rev insert，加上按 90 行分块的 readback。
    expect(statementCounts).toEqual([5, 7]);
  }, 30_000);

  it("一次 250 条 tr 与随之更新的 best 在同一批次成功", async () => {
    const rows = Array.from({ length: 250 }, (_, i) =>
      trRow(`BULK-${String(i).padStart(4, "0")}`, { score: 0.5 + (i % 5) / 10 }),
    );
    const pushed = await pushRows("tr", rows, "bulk-model");
    expect(pushed.rev).toBeTruthy();
    expect(pushed.results).toHaveLength(250);
    expect(pushed.results.every((result) => result.status === "written")).toBe(true);
    expect(pushed.results.every((result) => result.rev === pushed.rev)).toBe(true);
    expect(await count("tr", "model_id = ?", "bulk-model")).toBe(250);
    expect(await count("best")).toBe(250);
    expect(await count("rev", "source = ?", "tr:bulk-model")).toBe(1);
    expect(await count("rev", "source = ?", "best")).toBe(1);
  }, 30_000);

  it("一次 250 条 line 推送成功并逐条返回 written", async () => {
    const rows = Array.from({ length: 250 }, (_, i) => lineRow(`BULK-LINE-${String(i).padStart(4, "0")}`));
    const pushed = await pushRows("line", rows);
    expect(pushed.rev).toBeTruthy();
    expect(pushed.results).toHaveLength(250);
    expect(pushed.results.every((result) => result.status === "written")).toBe(true);
    expect(pushed.results.every((result) => result.rev === pushed.rev)).toBe(true);
    expect(await count("line")).toBe(250);
    expect(await count("rev", "source = ?", "line")).toBe(1);
  }, 30_000);

  it.each([300, 600])(
    "%i 条 tr 请求按 250 行分批写入并合并回执",
    async (total) => {
      const modelId = `bulk-batch-${total}`;
      const rows = Array.from({ length: total }, (_, i) =>
        trRow(`TR-${String(i).padStart(4, "0")}`, { score: 0.5 + (i % 5) / 10, updated_at: 10 + i }),
      );
      const pushed = await pushRows("tr", rows, modelId);
      expect(pushed.rev).toBeTruthy();
      expect(pushed.results).toHaveLength(total);
      expect(pushed.results.map((result) => result.id)).toEqual(rows.map((row) => row.line_id));
      expect(pushed.results.every((result) => result.status === "written")).toBe(true);

      const batchCount = Math.ceil(total / 250);
      const batchRevs: string[] = [];
      for (let start = 0; start < total; start += 250) {
        const end = Math.min(start + 250, total);
        const batchRev = pushed.results[start]?.rev;
        expect(batchRev).toEqual(expect.any(String));
        expect(pushed.results.slice(start, end).every((result) => result.rev === batchRev)).toBe(true);
        if (!batchRevs.includes(batchRev as string)) batchRevs.push(batchRev as string);
      }
      expect(batchRevs).toHaveLength(batchCount);
      expect(new Set(pushed.results.map((result) => result.rev))).toEqual(new Set(batchRevs));
      expect(pushed.rev).toBe(pushed.results[total - 1]?.rev);
      expect(pushed.rev).toBe(batchRevs[batchCount - 1]);

      expect(await count("tr", "model_id = ?", modelId)).toBe(total);
      expect(await count("best")).toBe(total);
      expect(await count("rev", "source = ?", `tr:${modelId}`)).toBe(batchCount);
      expect(await count("rev", "source = ?", "best")).toBe(batchCount);
      expect(
        await all<{ matched: number }>(
          `SELECT COUNT(*) AS matched
         FROM tr JOIN best ON tr.line_id = best.line_id
         WHERE tr.model_id = ? AND best.model_id = tr.model_id
           AND best.text = tr.text AND best.score = tr.score`,
          modelId,
        ),
      ).toEqual([{ matched: total }]);
    },
    60_000,
  );

  it("300 条 line 请求按 250 行分批写入，顶层 rev 取最后写入批", async () => {
    const rows = Array.from({ length: 300 }, (_, i) => lineRow(`LINE-${String(i).padStart(4, "0")}`));
    const pushed = await pushRows("line", rows);
    expect(pushed.rev).toBeTruthy();
    expect(pushed.results).toHaveLength(300);
    expect(pushed.results.map((result) => result.id)).toEqual(rows.map((row) => row.id));
    expect(pushed.results.every((result) => result.status === "written")).toBe(true);

    const firstBatchRev = pushed.results[0]?.rev as string;
    const secondBatchRev = pushed.results[250]?.rev as string;
    expect(firstBatchRev).toBeTruthy();
    expect(secondBatchRev).toBeTruthy();
    expect(secondBatchRev).not.toBe(firstBatchRev);
    expect(pushed.results.slice(0, 250).every((result) => result.rev === firstBatchRev)).toBe(true);
    expect(pushed.results.slice(250).every((result) => result.rev === secondBatchRev)).toBe(true);
    expect(pushed.rev).toBe(secondBatchRev);

    expect(await count("line")).toBe(300);
    expect(await count("rev", "source = ?", "line")).toBe(2);
    const stored = await all<{ rev: string; n: number }>("SELECT rev, COUNT(*) AS n FROM line GROUP BY rev");
    expect(new Map(stored.map((row) => [row.rev, row.n]))).toEqual(
      new Map([
        [firstBatchRev, 250],
        [secondBatchRev, 50],
      ]),
    );
  }, 30_000);

  it("最后一批无写入时顶层 rev 保留前一个写入批，全部无写入时为 null", async () => {
    const rows = Array.from({ length: 300 }, (_, i) =>
      trRow(`TAIL-${String(i).padStart(4, "0")}`, i < 250 ? {} : { score: null }),
    );
    const pushed = await pushRows("tr", rows, "tail-model");
    expect(pushed.results).toHaveLength(300);
    expect(pushed.results.slice(0, 250).map((result) => result.status)).toEqual(Array(250).fill("written"));
    expect(pushed.results.slice(0, 250).every((result) => result.rev === pushed.rev)).toBe(true);
    expect(pushed.results.slice(250)).toEqual(
      rows.slice(250).map((row) => ({ id: row.line_id, status: "rejected", reason: "invalid_score", rev: null })),
    );
    expect(await count("rev", "source = ?", "tr:tail-model")).toBe(1);
    expect(await count("rev", "source = ?", "best")).toBe(1);

    const rejectedRows = Array.from({ length: 300 }, (_, i) => ({
      ...lineRow(`NO-WRITE-${String(i).padStart(4, "0")}`),
      src_text: "！？",
    }));
    const none = await pushRows("line", rejectedRows);
    expect(none.rev).toBeNull();
    expect(none.results).toEqual(
      rejectedRows.map((row) => ({ id: row.id, status: "rejected", reason: "invalid_source", rev: null })),
    );
    expect(await count("line")).toBe(0);
    expect(await count("rev", "source = ?", "line")).toBe(0);
  }, 30_000);
});

const RAW_WRITE_FAILURE =
  "Your account has exceeded D1's free tier daily row write limit. Upgrade to a paid plan or wait until tomorrow (midnight UTC) to continue. See https://developers.cloudflare.com/d1/platform/limits/ for more details.";
const RAW_READ_FAILURE =
  "Your account has exceeded D1's free tier daily row read limit. Upgrade to a paid plan or wait until tomorrow (midnight UTC) to continue. See https://developers.cloudflare.com/d1/platform/limits/ for more details.";
const QUOTA_WRITE_BODY =
  '{"status":429,"message":"D1 free tier daily row write limit reached; resets at 00:00 UTC (08:00 Beijing time)","code":"d1_daily_quota_exceeded","data":null}';
const QUOTA_READ_BODY =
  '{"status":429,"message":"D1 free tier daily row read limit reached; resets at 00:00 UTC (08:00 Beijing time)","code":"d1_daily_quota_exceeded","data":null}';

/** D1 daily quota as workerd wraps it: top-level D1_ERROR message plus the raw cause. */
function quotaError(kind: "read" | "write"): Error {
  const raw = kind === "read" ? RAW_READ_FAILURE : RAW_WRITE_FAILURE;
  return new Error(`D1_ERROR: ${raw}`, { cause: new Error(raw) });
}

/** Local Worker app with the real auth/body middleware, sync controllers and global error handler. */
function localApp(db: D1Database) {
  const app = new Hono<{ Bindings: Env }>();
  app.use("*", contextStorage());
  app.use("/sync/*", auth);
  app.post("/sync/stat", jsonBody, statController);
  app.post("/sync/pull", jsonBody, pullController);
  app.post("/sync/push", jsonBody, pushController);
  app.onError(handleError);
  return {
    fetch: (path: string, body: unknown) =>
      app.request(path, { method: "POST", headers: AUTH, body: JSON.stringify(body) }, { DB: db, KV: env.KV }),
  };
}

/** Proxy a D1 binding so the selected methods throw `error` instead of reaching D1. */
function failingDb(failOn: "prepare" | "batch", error: Error): D1Database {
  return new Proxy(env.DB, {
    get(target, prop) {
      if (prop === failOn) {
        return () => {
          throw error;
        };
      }
      const value = Reflect.get(target, prop, target);
      return typeof value === "function" ? value.bind(target) : value;
    },
  }) as D1Database;
}

describe("D1 每日配额错误契约", () => {
  it.each([
    { kind: "write" as const, expectedBody: QUOTA_WRITE_BODY, expectedBytes: 156 },
    { kind: "read" as const, expectedBody: QUOTA_READ_BODY, expectedBytes: 155 },
  ])(
    "/sync/push、/sync/stat、/sync/pull 遇到 $kind 配额均经 onError 返回精确 429 body",
    async ({ kind, expectedBody, expectedBytes }) => {
      const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
      const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
      try {
        const cases: { path: string; body: unknown; failOn: "prepare" | "batch" }[] = [
          { path: "/sync/push", body: { table: "tr", modelId: "m1", rows: [trRow("Q1")] }, failOn: "batch" },
          { path: "/sync/stat", body: { table: "line" }, failOn: "prepare" },
          { path: "/sync/pull", body: { table: "line", rev: "missing-rev" }, failOn: "prepare" },
        ];
        for (const { path, body, failOn } of cases) {
          warn.mockClear();
          const response = await localApp(failingDb(failOn, quotaError(kind))).fetch(path, body);
          const text = await response.text();
          expect(response.status, path).toBe(429);
          expect(text, path).toBe(expectedBody);
          expect(new TextEncoder().encode(text).length, path).toBe(expectedBytes);
          expect(text, path).not.toContain("Upgrade to a paid plan");
          expect(text, path).not.toContain("results");
          expect(Object.keys(JSON.parse(text) as Record<string, unknown>)).toEqual([
            "status",
            "message",
            "code",
            "data",
          ]);
          expect(JSON.parse(text)).toEqual({
            status: 429,
            message: `D1 free tier daily row ${kind} limit reached; resets at 00:00 UTC (08:00 Beijing time)`,
            code: "d1_daily_quota_exceeded",
            data: null,
          });
          expect(response.headers.get("retry-after")).toBeNull();
          expect([...response.headers.keys()]).toEqual(["content-type"]);
          // 日志只含 kind、method、path，不回显 D1 原文或请求参数。
          expect(warn, path).toHaveBeenCalledTimes(1);
          expect(warn, path).toHaveBeenCalledWith("d1 daily quota exceeded", kind, "POST", path);
          expect(JSON.stringify(warn.mock.calls)).not.toContain("daily row write limit reached");
          expect(errorSpy, path).not.toHaveBeenCalled();
        }
      } finally {
        warn.mockRestore();
        errorSpy.mockRestore();
      }
    },
  );

  it("非配额错误仍返回 500 internal_error，不套用配额信封", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      for (const [index, message] of [
        "D1_ERROR: D1 is overloaded.",
        "D1_ERROR: SQLITE_BUSY: database is locked",
        "D1_ERROR: 7500",
        "D1_ERROR: Exceeded maximum DB size.",
      ].entries()) {
        const response = await localApp(failingDb(index % 2 === 0 ? "batch" : "prepare", new Error(message))).fetch(
          "/sync/push",
          { table: "tr", modelId: "m1", rows: [trRow("N1")] },
        );
        expect(response.status, message).toBe(500);
        expect(await response.text(), message).toBe('{"status":500,"message":"internal_error","data":null}');
      }
      expect(warn).not.toHaveBeenCalled();
      expect(errorSpy).toHaveBeenCalled();
    } finally {
      warn.mockRestore();
      errorSpy.mockRestore();
    }
  });

  it("Worker 级多批部分成功：首批 250 条 tr/best/rev 已提交，尾批 50 条撞写配额返回 429 且无 results", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const originalBatch = env.DB.batch.bind(env.DB);
    let batchCalls = 0;
    const partial = new Proxy(env.DB, {
      get(target, prop) {
        if (prop === "batch") {
          return async (statements: Parameters<D1Database["batch"]>[0]) => {
            batchCalls += 1;
            if (batchCalls === 2) throw quotaError("write");
            return originalBatch(statements);
          };
        }
        const value = Reflect.get(target, prop, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    }) as D1Database;
    try {
      const modelId = "quota-partial-model";
      const rows = Array.from({ length: 300 }, (_, i) =>
        trRow(`QP-${String(i).padStart(4, "0")}`, { score: 0.5 + (i % 5) / 10, updated_at: 10 + i }),
      );
      const response = await localApp(partial).fetch("/sync/push", { table: "tr", modelId, rows });
      const text = await response.text();
      expect(batchCalls).toBe(2);
      expect(response.status).toBe(429);
      expect(text).toBe(QUOTA_WRITE_BODY);
      expect(new TextEncoder().encode(text).length).toBe(156);
      expect(text).not.toContain("results");
      expect(text).not.toContain("Upgrade to a paid plan");
      expect(response.headers.get("retry-after")).toBeNull();
      expect(warn).toHaveBeenCalledWith("d1 daily quota exceeded", "write", "POST", "/sync/push");
      expect(errorSpy).not.toHaveBeenCalled();

      // 首批 250 条真实提交：tr、派生 best 与各自的 rev。
      expect(await count("tr", "model_id = ?", modelId)).toBe(250);
      expect(await count("best")).toBe(250);
      expect(await count("rev", "source = ?", `tr:${modelId}`)).toBe(1);
      expect(await count("rev", "source = ?", "best")).toBe(1);
      expect(await count("rev")).toBe(2);
      const firstBatchIds = rows.slice(0, 250).map((row) => row.line_id);
      const tailIds = rows.slice(250).map((row) => row.line_id);
      expect(
        await all<{ line_id: string }>("SELECT line_id FROM tr WHERE model_id = ? ORDER BY line_id", modelId).then(
          (found) => found.map((row) => row.line_id),
        ),
      ).toEqual([...firstBatchIds].sort());
      const savedRev = await all<{ rev: string }>("SELECT DISTINCT rev FROM tr WHERE model_id = ?", modelId);
      expect(savedRev).toHaveLength(1);
      expect(savedRev[0]?.rev).toBeTruthy();
      expect(await all("SELECT line_id FROM tr WHERE line_id IN (?, ?)", tailIds[0], tailIds[49])).toEqual([]);
      expect(await all("SELECT line_id FROM best WHERE line_id IN (?, ?)", tailIds[0], tailIds[49])).toEqual([]);
      expect(await count("best", "line_id IN (SELECT value FROM json_each(?))", JSON.stringify(tailIds))).toBe(0);
    } finally {
      warn.mockRestore();
      errorSpy.mockRestore();
    }
  }, 30_000);
});
