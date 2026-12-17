import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const replacements = [
  ["REPLACE_WITH_D1_DATABASE_ID", "D1_DATABASE_ID"],
  ["REPLACE_WITH_KV_NAMESPACE_ID", "KV_NAMESPACE_ID"],
];

export function renderWrangler(template, env) {
  let output = template;
  for (const [placeholder, name] of replacements) {
    const value = env[name]?.trim();
    if (!value) throw new Error(`缺少环境变量 ${name}`);
    if (!/^[A-Za-z0-9_-]+$/.test(value)) throw new Error(`环境变量 ${name} 格式不正确`);
    if (!template.includes(placeholder)) throw new Error(`wrangler.toml 缺少占位符 ${placeholder}`);
    output = output.replaceAll(placeholder, value);
  }
  return output;
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const script = fileURLToPath(import.meta.url);
  const root = resolve(dirname(script), "..");
  const template = readFileSync(join(root, "videosub-cf/wrangler.toml"), "utf8");
  const output = join(root, "videosub-cf/wrangler.deploy.toml");
  writeFileSync(output, renderWrangler(template, process.env));
  console.log(`已生成 ${relative(root, output)}`);
}
