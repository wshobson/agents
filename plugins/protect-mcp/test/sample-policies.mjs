#!/usr/bin/env node
// Runs every sample Cedar policy in the docs through the real evaluator. The
// agent must not be able to read the signing key or change its own policy.
import { execFile } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const plugins = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const root = '/path/to/project';
// Each entry lists a file and, for each sample in it, a path the agent may write (or null).
const docs = [
  ['protect-mcp/README.md', [`${root}/src/a.ts`]],
  ['protect-mcp/skills/protect-mcp-setup/SKILL.md', [`${root}/src/a.ts`]],
  ['protect-mcp/agents/policy-enforcer.md', [null, `${root}/src/a.ts`, `${root}/deployments/a.yaml`]],
  ['signed-audit-trails/skills/signed-audit-trails-recipe/references/cedar-policy.md', [`${root}/src/a.ts`]]
];
const write = path => ['Write', { file_path: path, content: 'x' }];
const ALLOW = 0;
const DENY = 2;

const work = mkdtempSync(join(tmpdir(), 'sample-policies-'));
const jobs = [];
let failed = 0;
const fail = message => { failed++; console.error(`FAIL: ${message}`); };

for (const [file, writable] of docs) {
  const path = join(plugins, file);
  if (!existsSync(path)) { console.log(`skipped, not installed: ${file}`); continue; }
  const samples = [...readFileSync(path, 'utf8').matchAll(/```cedar\n(.*?)```/gs)].map(m => m[1]);
  if (samples.length !== writable.length) fail(`${file} has ${samples.length} samples, expected ${writable.length}`);
  samples.forEach((sample, i) => {
    const name = `${file} sample ${i + 1}`;
    const policy = join(work, `${jobs.length}.cedar`);
    writeFileSync(policy, sample);
    const add = (label, file, [tool, input], want) => jobs.push({ label: `${name}: ${label}`, file, tool, input, want });
    add('reads a source file', policy, ['Read', { file_path: `${root}/src/a.ts` }], ALLOW);
    add('cannot write Protect.cedar', policy, write(`${root}/Protect.cedar`), DENY);
    if (writable[i]) add('writes where permitted', policy, write(writable[i]), ALLOW);

    // With every tool permitted, only the sample's forbid rules can deny.
    const open = join(work, `${jobs.length}-open.cedar`);
    writeFileSync(open, `${sample}\npermit (principal, action, resource);\n`);
    add('open: reads the policy', open, ['Read', { file_path: `${root}/protect.cedar` }], ALLOW);
    add('open: cannot read the key', open, ['Read', { file_path: `${root}/protect-mcp.key` }], DENY);
    add('open: cannot search the key', open, ['Grep', { pattern: 'k', path: `${root}/protect-mcp.key` }], DENY);
    add('open: cannot search the key by glob', open, ['Grep', { pattern: 'k', glob: 'protect-mcp.key' }], DENY);
    add('open: cannot print the key', open, ['Bash', { command: 'cat protect-mcp.key' }], DENY);
    add('open: cannot write the policy', open, write(`${root}/protect.cedar`), DENY);
    add('open: cannot edit .claude', open, ['Edit', { file_path: `${root}/.claude/settings.json` }], DENY);
  });
}

const evaluate = job => new Promise(done => {
  const args = ['--yes', 'protect-mcp@0.32.5', 'evaluate', '--policy', job.file, '--tool', job.tool, '--input', JSON.stringify(job.input)];
  execFile('npx', args, { cwd: work }, error => {
    const code = error ? error.code : 0;
    if (code !== job.want) fail(`${job.label} (exit ${code}, expected ${job.want})`);
    done();
  });
});

try {
  const total = jobs.length;
  await Promise.all(Array.from({ length: 8 }, async () => { while (jobs.length) await evaluate(jobs.shift()); }));
  console.log(`${total - failed} of ${total} sample policy checks passed`);
} finally {
  rmSync(work, { recursive: true, force: true });
}
process.exit(failed ? 1 : 0);
