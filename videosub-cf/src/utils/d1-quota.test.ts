import { describe, expect, it } from "vitest";
import { classifyD1Quota, quotaPayload, type D1Quota } from "./d1-quota";

const OFFICIAL_WRITE =
  "D1_ERROR: Your account has exceeded D1's free tier daily row write limit. Upgrade to a paid plan or wait until tomorrow (midnight UTC) to continue. See https://developers.cloudflare.com/d1/platform/limits/ for more details.";
const OFFICIAL_READ =
  "D1_ERROR: Your account has exceeded D1's free tier daily row read limit. Upgrade to a paid plan or wait until tomorrow (midnight UTC) to continue. See https://developers.cloudflare.com/d1/platform/limits/ for more details.";
const WRITE_SENTENCE = "Your account has exceeded D1's free tier daily row write limit.";
const READ_SENTENCE = "Your account has exceeded D1's free tier daily row read limit.";

describe("classifyD1Quota", () => {
  it("识别官方写/读原文：顶层 D1_ERROR、带 cause、末端 cause 与不带前缀的末端节点", () => {
    const cases: { name: string; error: unknown; expected: D1Quota }[] = [
      { name: "顶层写配额（无 cause）", error: new Error(OFFICIAL_WRITE), expected: "write" },
      { name: "顶层读配额（无 cause）", error: new Error(OFFICIAL_READ), expected: "read" },
      {
        name: "顶层写配额带无关 cause",
        error: new Error(OFFICIAL_WRITE, { cause: new Error("socket closed") }),
        expected: "write",
      },
      {
        name: "顶层读配额带无关 cause",
        error: new Error(OFFICIAL_READ, { cause: new Error("socket closed") }),
        expected: "read",
      },
      {
        name: "仅 cause 带 D1_ERROR 写原文",
        error: new Error("wrapper", { cause: new Error(OFFICIAL_WRITE) }),
        expected: "write",
      },
      {
        name: "仅 cause 带 D1_ERROR 读原文",
        error: new Error("wrapper", { cause: new Error(OFFICIAL_READ) }),
        expected: "read",
      },
      { name: "末端不带 D1_ERROR 前缀的写句", error: new Error(WRITE_SENTENCE), expected: "write" },
      { name: "末端不带 D1_ERROR 前缀的读句", error: new Error(READ_SENTENCE), expected: "read" },
      {
        name: "末端 cause 不带前缀的写句",
        error: new Error("wrapper", { cause: new Error(WRITE_SENTENCE) }),
        expected: "write",
      },
      {
        name: "末端 cause 不带前缀的读句",
        error: new Error("wrapper", { cause: new Error(READ_SENTENCE) }),
        expected: "read",
      },
      {
        name: "workerd 双层包装（D1_ERROR 节点带 cause）",
        error: new Error(OFFICIAL_WRITE, { cause: new Error("original") }),
        expected: "write",
      },
    ];
    for (const { name, error, expected } of cases) {
      expect(classifyD1Quota(error), name).toBe(expected);
    }
  });

  it("大小写不同的官方句仍识别", () => {
    expect(classifyD1Quota(new Error(OFFICIAL_WRITE.toLowerCase()))).toBe("write");
    expect(classifyD1Quota(new Error(OFFICIAL_READ.toUpperCase()))).toBe("read");
    expect(
      classifyD1Quota(new Error("d1_error: YOUR ACCOUNT HAS EXCEEDED D1'S FREE TIER DAILY ROW READ LIMIT. Upgrade.")),
    ).toBe("read");
    expect(
      classifyD1Quota(
        new Error("outer", {
          cause: new Error("  d1_error:   your account has exceeded d1's free tier daily row write limit. upgrade."),
        }),
      ),
    ).toBe("write");
  });

  it("忽略 name 与 code：官方句带 7500 / D1_ERROR 名称仍按句识别", () => {
    const write = new Error(OFFICIAL_WRITE);
    Object.assign(write, { name: "D1_ERROR", code: "7500" });
    expect(classifyD1Quota(write)).toBe("write");
    const read = new Error(OFFICIAL_READ);
    Object.assign(read, { name: "SomeOtherName", code: 7500 });
    expect(classifyD1Quota(read)).toBe("read");
  });

  it("只读取对象类型、cause 引用与字符串 message，不触碰 name/code/stack/其它属性", () => {
    const allowed = new Set(["message", "cause"]);
    const proxy = new Proxy(
      { message: OFFICIAL_WRITE },
      {
        get(target, prop) {
          if (!allowed.has(String(prop))) throw new Error(`unexpected property read: ${String(prop)}`);
          return Reflect.get(target, prop);
        },
      },
    );
    expect(classifyD1Quota(proxy)).toBe("write");

    const wrapperProxy = new Proxy(
      { message: "outer", cause: { message: OFFICIAL_READ } },
      {
        get(target, prop) {
          if (!allowed.has(String(prop))) throw new Error(`unexpected property read: ${String(prop)}`);
          return Reflect.get(target, prop);
        },
      },
    );
    expect(classifyD1Quota(wrapperProxy)).toBe("read");

    const trapped = new Error("outer", { cause: { message: OFFICIAL_WRITE } });
    for (const property of ["name", "code", "stack", "sql", "params", "request", "cause2"]) {
      Object.defineProperty(trapped, property, {
        get() {
          throw new Error(`unexpected property read: ${property}`);
        },
      });
    }
    expect(classifyD1Quota(trapped)).toBe("write");
  });

  it("message 为非字符串或节点非对象时安全跳过，缺失 message 仍沿 cause 查找", () => {
    const nonStrings = [undefined, null, 42, { text: OFFICIAL_WRITE }, ["x"], true];
    for (const message of nonStrings) {
      expect(classifyD1Quota({ message }), String(message)).toBeNull();
      expect(classifyD1Quota({ message, cause: new Error(OFFICIAL_WRITE) }), `${String(message)} + cause`).toBe(
        "write",
      );
    }
    expect(classifyD1Quota({ cause: new Error(OFFICIAL_READ) })).toBe("read");
    expect(classifyD1Quota(null)).toBeNull();
    expect(classifyD1Quota(undefined)).toBeNull();
    expect(classifyD1Quota(OFFICIAL_WRITE)).toBeNull();
    expect(classifyD1Quota("D1_ERROR: " + WRITE_SENTENCE)).toBeNull();
    expect(classifyD1Quota(7500)).toBeNull();
  });

  it("表驱动负例全部返回 null，不把非配额错误误判为每日配额", () => {
    const negatives: { name: string; error: unknown }[] = [
      { name: "overloaded 1", error: new Error("D1_ERROR: D1 is overloaded.") },
      { name: "overloaded 2", error: new Error("D1_ERROR: D1 DB is overloaded. Requests queued for too long.") },
      { name: "overloaded 3", error: new Error("D1_ERROR: overloaded") },
      { name: "overloaded with cause", error: new Error("D1_ERROR: overloaded", { cause: new Error("overloaded") }) },
      {
        name: "存储操作超时",
        error: new Error("D1_ERROR: D1 DB storage operation exceeded timeout which caused object to be reset."),
      },
      { name: "断网", error: new Error("Network connection lost.") },
      { name: "SQLITE_BUSY", error: new Error("D1_ERROR: SQLITE_BUSY: database is locked") },
      { name: "database is locked", error: new Error("database is locked") },
      { name: "UNIQUE", error: new Error("D1_ERROR: UNIQUE constraint failed: tr.line_id, tr.model_id") },
      { name: "FOREIGN KEY", error: new Error("D1_ERROR: FOREIGN KEY constraint failed") },
      { name: "账户存储上限", error: new Error("D1_ERROR: Your account has exceeded its storage limit.") },
      { name: "Exceeded maximum DB size.", error: new Error("D1_ERROR: Exceeded maximum DB size.") },
      { name: "通用 D1_ERROR", error: new Error("D1_ERROR: Something went wrong") },
      { name: "通用 7500", error: new Error("D1_ERROR: 7500") },
      { name: "SQLITE_AUTH", error: new Error("D1_ERROR: SQLITE_AUTH: not authorized") },
      { name: "非官方：仅 daily row write limit 子串", error: new Error("daily row write limit") },
      { name: "非官方：子串带前缀", error: new Error("D1_ERROR: daily row write limit reached") },
      { name: "非官方：句子被改写", error: new Error("Your account hit the daily row write limit.") },
      { name: "非官方：缺少句号", error: new Error("Your account has exceeded D1's free tier daily row write limit") },
      {
        name: "非官方：复数 limits",
        error: new Error("Your account has exceeded D1's free tier daily row write limits."),
      },
      {
        name: "非官方：外层含短语且 cause 为 overloaded",
        error: new Error("query failed: " + WRITE_SENTENCE, { cause: new Error("overloaded") }),
      },
    ];
    for (const { name, error } of negatives) {
      expect(classifyD1Quota(error), name).toBeNull();
    }
  });

  it("DrizzleQueryError：外层 Failed query/params 含配额短语不命中，cause 决定结果", () => {
    const drizzleMessage =
      "Failed query: insert into tr (line_id, text) values (?, ?) returning *\nparams: L1, Your account has exceeded D1's free tier daily row write limit.";
    expect(
      classifyD1Quota(new Error(drizzleMessage, { cause: new Error("D1_ERROR: overloaded") })),
      "外层含短语 + cause overloaded",
    ).toBeNull();
    expect(
      classifyD1Quota(new Error(drizzleMessage, { cause: new Error("D1_ERROR: SQLITE_BUSY") })),
      "外层含短语 + cause SQLITE_BUSY",
    ).toBeNull();
    expect(classifyD1Quota(new Error(drizzleMessage)), "外层含短语且为末端").toBeNull();
    expect(
      classifyD1Quota(new Error(drizzleMessage, { cause: new Error(OFFICIAL_WRITE) })),
      "外层含短语 + cause 官方写配额",
    ).toBe("write");
    expect(
      classifyD1Quota(new Error(drizzleMessage, { cause: new Error(OFFICIAL_READ) })),
      "外层含短语 + cause 官方读配额",
    ).toBe("read");
    expect(
      classifyD1Quota(
        new Error(drizzleMessage, { cause: new Error("D1 is overloaded", { cause: new Error(OFFICIAL_READ) }) }),
      ),
      "Drizzle → overloaded → 官方读配额",
    ).toBe("read");
  });

  it("cause 链成环不挂死且返回 null", () => {
    const self: Record<string, unknown> = { message: "loop" };
    self.cause = self;
    expect(classifyD1Quota(self)).toBeNull();

    const a: Record<string, unknown> = { message: "a" };
    const b: Record<string, unknown> = { message: "b", cause: a };
    a.cause = b;
    expect(classifyD1Quota(a)).toBeNull();

    const c: Record<string, unknown> = { message: "c", cause: { message: "x" } };
    c.cause = c;
    expect(classifyD1Quota(c)).toBeNull();
  });

  it("沿 cause 链最多查 4 个节点，超过 4 层不越界命中", () => {
    function chain(length: number, leaf: unknown): Record<string, unknown> {
      let current: unknown = leaf;
      for (let i = length - 1; i >= 0; i -= 1) {
        current = { message: `wrapper ${i}`, cause: current };
      }
      return current as Record<string, unknown>;
    }
    // 4 个节点：root(0) → 1 → 2 → 3（第 4 个节点命中）
    expect(classifyD1Quota(chain(3, new Error(OFFICIAL_WRITE)))).toBe("write");
    // 第 5 个节点才出现配额，不越界命中
    expect(classifyD1Quota(chain(4, new Error(OFFICIAL_WRITE)))).toBeNull();
    expect(classifyD1Quota(chain(4, new Error(OFFICIAL_READ)))).toBeNull();
    expect(classifyD1Quota(chain(10, new Error(OFFICIAL_WRITE)))).toBeNull();
    // 较短的包装链仍命中
    expect(classifyD1Quota(chain(1, new Error(OFFICIAL_READ)))).toBe("read");
  });
});

describe("quotaPayload", () => {
  it("固定键顺序、message 与字节数符合契约", () => {
    const write = quotaPayload("write");
    const read = quotaPayload("read");
    expect(Object.keys(write)).toEqual(["status", "message", "code", "data"]);
    expect(Object.keys(read)).toEqual(["status", "message", "code", "data"]);
    expect(write).toEqual({
      status: 429,
      message: "D1 free tier daily row write limit reached; resets at 00:00 UTC (08:00 Beijing time)",
      code: "d1_daily_quota_exceeded",
      data: null,
    });
    expect(read).toEqual({
      status: 429,
      message: "D1 free tier daily row read limit reached; resets at 00:00 UTC (08:00 Beijing time)",
      code: "d1_daily_quota_exceeded",
      data: null,
    });
    expect(write.message).toHaveLength(84);
    expect(read.message).toHaveLength(83);
    expect(JSON.stringify(write)).toBe(
      '{"status":429,"message":"D1 free tier daily row write limit reached; resets at 00:00 UTC (08:00 Beijing time)","code":"d1_daily_quota_exceeded","data":null}',
    );
    expect(JSON.stringify(read)).toBe(
      '{"status":429,"message":"D1 free tier daily row read limit reached; resets at 00:00 UTC (08:00 Beijing time)","code":"d1_daily_quota_exceeded","data":null}',
    );
    expect(new TextEncoder().encode(JSON.stringify(write))).toHaveLength(156);
    expect(new TextEncoder().encode(JSON.stringify(read))).toHaveLength(155);
  });
});
