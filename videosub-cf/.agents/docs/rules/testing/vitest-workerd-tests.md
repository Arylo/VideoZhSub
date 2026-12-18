# 测试是 Vitest + workerd

**测试是 Vitest + workerd**：`npm test`；测试文件一律用 `.test.ts` 后缀。跨文件或走 Worker HTTP 壳的集成测试写 `test/*.test.ts`，用 `SELF.fetch` + `env.DB` 核对。**只测单个源文件的单元测试放在该源文件隔壁，命名 `<同名>.test.ts`**（如 `src/utils/context.test.ts`），不放进 `test/`。
