// Windows launcher for the bash hooks: `node windows.cjs <script.sh>`.
// Codex runs hook commands in PowerShell there, which cannot parse or run the
// .sh command. Any failure to start the script exits 2 (deny).
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

// Git Bash is found next to git.exe. A bare `bash` is often WSL, and a bare
// name is also searched for in the current folder, which the agent can write.
function gitBash() {
  for (const dir of (process.env.PATH || "").split(path.delimiter)) {
    if (!path.isAbsolute(dir) || !fs.existsSync(path.join(dir, "git.exe"))) continue;
    for (const up of ["..", "../.."]) {
      const bash = path.resolve(dir, up, "bin", "bash.exe");
      if (fs.existsSync(bash)) return bash;
    }
  }
}

const bash = process.env.CLAUDE_CODE_GIT_BASH_PATH || gitBash();
const script = path.join(__dirname, process.argv[2]).replace(/\\/g, "/");
const run = bash && spawnSync(bash, [script], { stdio: "inherit" });
if (!run || run.status === null) {
  console.error("hook: cannot run Git Bash (install Git for Windows), denying (fail-closed).");
  process.exit(2);
}
process.exit(run.status);
