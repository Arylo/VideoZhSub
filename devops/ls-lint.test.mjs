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

function check(path, valid, workdir = fixture) {
  const target = join(workdir, path);
  mkdirSync(dirname(target), { recursive: true });
  if (path.endsWith("/")) mkdirSync(target);
  else writeFileSync(target, "");
  const result = spawnSync(
    join(root, "node_modules/.bin/ls-lint"),
    ["--config", join(root, "devops/.ls-lint.yml"), "--workdir", workdir],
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

test("ticket and milestone naming rules", () => {
  const docsFixture = mkdtempSync(join(cache, "ls-lint-docs-test-"));
  try {
    mkdirSync(join(docsFixture, local), { recursive: true });
    mkdirSync(join(docsFixture, remote), { recursive: true });
    for (const path of [
      "docs/tickets/AGENTS.md",
      "docs/tickets/README.md",
      "docs/tickets/VZS-1/",
      "docs/tickets/VZS-1/TICKET.md",
      "docs/tickets/VZS-12/plan/PLAN-1.md",
      "docs/tickets/VZS-12/plan/PLAN-10.md",
      "docs/milestones/AGENTS.md",
      "docs/milestones/v0.1.0/",
      "docs/milestones/v0.1.0/MILESTONE.md",
      "docs/milestones/v0.1.0/CHANGELOG.md",
      "docs/milestones/v12.34.56/plan/PLAN-9.md",
    ])
      check(path, true, docsFixture);
    for (const path of [
      "docs/tickets/TICKET.md",
      "docs/tickets/AGENTS",
      "docs/tickets/README.txt",
      "docs/tickets/VZS-0/",
      "docs/tickets/VZS-01/",
      "docs/tickets/VZS-1x/",
      "docs/tickets/vzs-99/",
      "docs/tickets/plan/",
      "docs/tickets/backup/",
      "docs/tickets/VZS-1/README.md",
      "docs/tickets/VZS-1/Ticket.md",
      "docs/tickets/VZS-1/TICKET.txt",
      "docs/tickets/VZS-1/PLAN-1.md",
      "docs/tickets/VZS-1/plan/PLAN-0.md",
      "docs/tickets/VZS-1/plan/PLAN-01.md",
      "docs/tickets/VZS-1/plan/plan-1.md",
      "docs/tickets/VZS-1/plan/README.md",
      "docs/tickets/VZS-1/backup/",
      "docs/tickets/VZS-1/plan/backup/",
      "docs/milestones/README.md",
      "docs/milestones/AGENTS",
      "docs/milestones/plan/",
      "docs/milestones/backup/",
      "docs/milestones/0.1.0/",
      "docs/milestones/v0.1/",
      "docs/milestones/v0.1.0.0/",
      "docs/milestones/v0.1.0/README.md",
      "docs/milestones/v0.1.0/changelog.md",
      "docs/milestones/v0.1.0/MILESTONE.txt",
      "docs/milestones/v0.1.0/CHANGELOG.txt",
      "docs/milestones/v0.1.0/PLAN-1.md",
      "docs/milestones/v0.1.0/plan/PLAN-0.md",
      "docs/milestones/v0.1.0/plan/PLAN-01.md",
      "docs/milestones/v0.1.0/plan/README.md",
      "docs/milestones/v0.1.0/backup/",
      "docs/milestones/v0.1.0/plan/backup/",
    ])
      check(path, false, docsFixture);
  } finally {
    assert.equal(dirname(resolve(docsFixture)), resolve(cache));
    rmSync(docsFixture, { recursive: true, force: true });
  }
});
