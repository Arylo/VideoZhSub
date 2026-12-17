import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { renderWrangler } from "./render-wrangler.mjs";

const template = readFileSync(new URL("../videosub-cf/wrangler.toml", import.meta.url), "utf8");
const ids = { D1_DATABASE_ID: "d1-database-id", KV_NAMESPACE_ID: "kv-namespace-id" };

test("renders deployment config from environment ids", () => {
  const output = renderWrangler(template, ids);
  assert.match(output, /database_id = "d1-database-id"/);
  assert.match(output, /id = "kv-namespace-id"/);
  assert.doesNotMatch(output, /REPLACE_WITH_/);
  assert.match(template, /REPLACE_WITH_D1_DATABASE_ID/);
  assert.match(template, /REPLACE_WITH_KV_NAMESPACE_ID/);
});

test("rejects missing ids", () => {
  for (const name of Object.keys(ids)) {
    assert.throws(() => renderWrangler(template, { ...ids, [name]: " " }), new RegExp(name));
    assert.throws(() => renderWrangler(template, { ...ids, [name]: undefined }), new RegExp(name));
  }
});

test("rejects ids that would alter the TOML", () => {
  assert.throws(() => renderWrangler(template, { ...ids, KV_NAMESPACE_ID: 'x"\n' }), /KV_NAMESPACE_ID/);
});
