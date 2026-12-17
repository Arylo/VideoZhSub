import type { Env as WorkerEnv } from "../src/index";

// cloudflare:test 的 env 类型是 Cloudflare.Env；TEST_MIGRATIONS 由 vitest.config.ts 注入。
declare global {
  namespace Cloudflare {
    interface Env extends WorkerEnv {
      TEST_MIGRATIONS: { name: string; queries: string[] }[];
    }
  }
}
