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
const hookCall = 'const resetResponse = await fetch("http://backend:8000/api/reset-ontology", { method: "POST" });';
if (source.includes(hookCall)) {
  process.exit(0);
}
const hook = `        // ${marker}\n        const resetResponse = await fetch("http://backend:8000/api/reset-ontology", { method: "POST" });\n        if (!resetResponse.ok) {\n          throw new Error(\`Falha ao resetar a ontologia: HTTP \${resetResponse.status}\`);\n        }\n\n`;
const markerLine = `        // ${marker}\n`;
const existingHookIndex = source.indexOf(markerLine);
if (existingHookIndex >= 0) {
  const telemetryIndex = source.indexOf(needle, existingHookIndex);
  if (telemetryIndex < 0) {
    throw new Error("Não foi possível localizar o ponto de criação de New Thread.");
  }
  source = source.slice(0, existingHookIndex) + hook + source.slice(telemetryIndex);
} else {
  if (!source.includes(needle)) {
    throw new Error("Não foi possível localizar o ponto de criação de New Thread.");
  }
  source = source.replace(needle, hook + needle);
}
fs.writeFileSync(target, source);
console.log("[startup] New-thread reset hook installed.");
NODE
else
  echo "[startup] Não foi encontrado o endpoint de criação de threads: $TARGET" >&2
  exit 1
fi

exec /usr/local/bin/docker-entrypoint.sh
