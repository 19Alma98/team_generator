// Esegue public/engine.js in Node per tests/test_engine_js.py.
// Input (stdin): {"file": percorso, "cmd": ..., ...}  Output (stdout): JSON.
const fs = require("node:fs");
const path = require("node:path");
globalThis.readXlsxFile = require(path.join(__dirname, "..", "public", "vendor", "read-excel-file.min.js"));
const E = require(path.join(__dirname, "..", "public", "engine.js"));

(async () => {
  const req = JSON.parse(fs.readFileSync(0, "utf8"));
  try {
    let players;
    if (req.file) {
      const buf = fs.readFileSync(req.file);
      players = await E.loadPlayers(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length), path.basename(req.file));
    } else if (req.rows) {
      players = E.validate(req.rows);
    }
    let out;
    if (req.cmd === "load") out = E.describePlayers(players);
    else if (req.cmd === "scores") {
      const Z = E.normalize(players.values, req.method);
      const w = players.qualities.map((q) => req.pesi?.[q] ?? 1);
      out = { Z, overall: E.overall(Z, w) };
    } else if (req.cmd === "calcola") out = E.toResponse(E.calcola(players, req.params));
    else if (req.cmd === "edit") out = (req.edits || []).reduce((p, e) => E.editPlayers(p, e, req.opts || {}), players);
    else if (req.cmd === "csv") out = E.toCSV(players);
    else throw new Error("cmd sconosciuto");
    process.stdout.write(JSON.stringify({ ok: out }));
  } catch (e) {
    process.stdout.write(JSON.stringify({ error: e.message, input_error: e instanceof E.InputError }));
  }
})();
