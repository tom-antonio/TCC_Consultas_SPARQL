#!/bin/bash
set -e

TARGET="/app/server/endpoints/workspaceThreads.js"
MARKER="RESET_ON_NEW_THREAD_SENTINEL"

if [ -f "$TARGET" ]; then
  node - "$TARGET" "$MARKER" <<'NODE'
const fs = require("fs");
const [target, marker] = process.argv.slice(2);
let source = fs.readFileSync(target, "utf8");
const needle = '        await Telemetry.sendTelemetry(\n';
const markerLine = `        // ${marker}\n`;
const hookCall = 'const resetResponse = await fetch("http://backend:8000/api/reset-ontology", { method: "POST" });';
const markerIndex = source.indexOf(markerLine);
const hookIndex = source.indexOf(hookCall);

if (markerIndex >= 0 || hookIndex >= 0) {
  const hookStart = markerIndex >= 0
    ? markerIndex
    : source.lastIndexOf("\n", hookIndex) + 1;
  const telemetryIndex = source.indexOf(needle, Math.max(hookIndex, markerIndex));
  if (telemetryIndex < 0) {
    throw new Error("Não foi possível localizar o fim do hook de reset.");
  }
  source = source.slice(0, hookStart) + source.slice(telemetryIndex);
  fs.writeFileSync(target, source);
  console.log("[startup] New-thread reset hook removed.");
}
NODE
else
  echo "[startup] Não foi encontrado o endpoint de criação de threads: $TARGET" >&2
  exit 1
fi

exec /usr/local/bin/docker-entrypoint.sh
