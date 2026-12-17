import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { spawnSync } from "node:child_process";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const cache = join(root, ".cache");
mkdirSync(cache, { recursive: true });
const fixture = mkdtempSync(join(cache, "ls-lint-test-"));
const local = "videosub/migrations";
const remote = "videosub-cf/migrations";

function check(path, valid) {
  const target = join(fixture, path);
  mkdirSync(dirname(target), { recursive: true });
  if (path.endsWith("/")) mkdirSync(target);
  else writeFileSync(target, "");
  const result = spawnSync(
    join(root, "node_modules/.bin/ls-lint"),
    ["--config", join(root, "devops/.ls-lint.yml"), "--workdir", fixture],
    { encoding: "utf8" },
  );
  assert.ifError(result.error);
  assert.equal(result.status, valid ? 0 : 1, `${path}: ${result.stderr}`);
  rmSync(target, { recursive: true });
}

test("migration filename rules", () => {
  try {
    mkdirSync(join(fixture, local), { recursive: true });
    mkdirSync(join(fixture, remote), { recursive: true });
    for (const path of [
      `${local}/0001_init.sql`,
      `${local}/0002_init.py`,
      `${remote}/0001_init.sql`,
      `${local}/0003_a.sql`,
      `${local}/AGENTS.md`,
      `${remote}/AGENTS.md`,
      `${remote}/meta/_journal.json`,
      `${local}/__pycache__/migration.pyc`,
    ])
      check(path, true);
    for (const path of [
      `${local}/init.sql`,
      `${local}/123_init.py`,
      `${local}/12345_init.sql`,
      `${local}/0001.sql`,
      `${local}/0001_.sql`,
      `${local}/0001_init.json`,
      `${local}/README`,
      `${local}/README.md`,
      `${remote}/init.sql`,
      `${remote}/0001_init.py`,
      `${remote}/0001_.sql`,
      `${remote}/README`,
      `${remote}/README.md`,
      `${local}/backup/`,
      `${remote}/backup/`,
      `${local}/meta/`,
      `${remote}/__pycache__/`,
    ])
      check(path, false);
  } finally {
    assert.equal(dirname(resolve(fixture)), resolve(cache));
    rmSync(fixture, { recursive: true, force: true });
  }
});
