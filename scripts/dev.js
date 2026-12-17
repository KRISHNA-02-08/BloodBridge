const { spawn } = require("node:child_process");
const { existsSync } = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const pythonCandidates = process.platform === "win32"
  ? [
      path.join(root, ".venv", "Scripts", "python.exe"),
      path.join(root, "venv", "Scripts", "python.exe"),
    ]
  : [
      path.join(root, ".venv", "bin", "python"),
      path.join(root, "venv", "bin", "python"),
    ];
const python = pythonCandidates.find(existsSync)
  || (process.platform === "win32" ? "python" : "python3");

const server = spawn(python, ["run.py"], {
  cwd: root,
  stdio: "inherit",
});

server.on("error", (error) => {
  console.error(`Unable to start Flask with ${python}: ${error.message}`);
  process.exitCode = 1;
});

server.on("exit", (code, signal) => {
  if (signal) {
    console.error(`Flask stopped after receiving ${signal}.`);
  }
  process.exitCode = code === null ? 1 : code;
});
