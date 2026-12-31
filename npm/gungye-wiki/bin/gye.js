#!/usr/bin/env node
"use strict";

const { spawnSync } = require("node:child_process");
const { accessSync, constants, realpathSync, statSync } = require("node:fs");
const { delimiter, isAbsolute, join, sep } = require("node:path");
const { version } = require("../package.json");

const windows = process.platform === "win32";
const self = realpathSync(__filename);

function executableOnPath(name) {
  for (const directory of (process.env.PATH || "").split(delimiter)) {
    if (!isAbsolute(directory)) continue;
    // On Windows, only native launchers can be run without cmd.exe.
    const path = join(directory, windows ? name + ".exe" : name);
    try {
      const target = realpathSync(path);
      if (target === self || target.endsWith(sep + ["gungye-wiki", "bin", "gye.js"].join(sep))) continue;
      if (!statSync(target).isFile()) continue;
      accessSync(target, constants.X_OK);
      return target;
    } catch (error) {
      if (!["ENOENT", "ENOTDIR", "EACCES", "EPERM", "ELOOP"].includes(error.code)) throw error;
    }
  }
}

const gye = executableOnPath("gye");
const uvx = gye ? undefined : executableOnPath("uvx");
if (gye || uvx) {
  const prefix = gye ? [] : ["--from", "gungye-wiki==" + version, "gye"];
  const result = spawnSync(gye || uvx, [...prefix, ...process.argv.slice(2)], { shell: false, stdio: "inherit" });
  if (result.error) console.error(result.error.message);
  if (result.signal) process.kill(process.pid, result.signal);
  process.exitCode = result.status ?? 1;
} else {
  console.error([
    "Gungye Wiki needs gye or uvx on PATH. Install gye with one of:",
    "  uv tool install gungye-wiki",
    "  pipx install gungye-wiki",
    "  brew install ko-itbuddy/tap/gungye-wiki",
    "  scoop install gungye-wiki",
    "  winget install ko-itbuddy.gungye-wiki",
  ].join("\n"));
  process.exitCode = 1;
}
