/* Motore del generatore di squadre, eseguito interamente nel browser.
 *
 * Porting in JavaScript del pacchetto Python `src/team_generator` (loader, scoring,
 * balancer, core, report): stessi controlli, stessi messaggi d'errore, stessa funzione
 * obiettivo e stessa ricerca. La versione Python resta per la CLI e i test locali;
 * `tests/test_engine_js.py` verifica che le due implementazioni diano gli stessi numeri.
 *
 * Nessuna dipendenza dal DOM: funziona nella pagina, in un Web Worker e in Node.
 * La lettura/scrittura .xlsx usa le librerie globali `readXlsxFile` / `writeXlsxFile`
 * (public/vendor), caricate solo dove servono.
 */
(function (root) {
  "use strict";

  class InputError extends Error {
    constructor(msg) { super(msg); this.name = "InputError"; }
  }

  const MAX_BYTES = 2 * 1024 * 1024;
  const EXCEL = [".xlsx", ".xlsm"];
  const EXCEL_OLD = [".xls"];
  const CSV = [".csv", ".txt"];
  const NORMALIZZAZIONI = ["zscore", "minmax", "nessuna"];
  const PAROLE_PORTIERE = ["porta", "portiere", "portieri", "gk", "goalkeeper"];
  const DEFAULT_CONFIG = {
    normalizzazione: "zscore",
    pesi: {},
    colonna_portiere: null,
    bonus_uomo_in_piu: 0.2,
    peso_equilibrio_qualita: 0.5,
    tentativi: 200,
  };

  // ------------------------------------------------------------------ lettura file

  function suffixOf(name) {
    const m = /\.[^./\\]*$/.exec(name || "");
    return m ? m[0].toLowerCase() : "";
  }

  /** Separatore più probabile tra , ; tab | (come `sep=None` di pandas). */
  function sniffDelimiter(text) {
    const lines = text.split(/\r\n|\n|\r/).filter((l) => l.trim()).slice(0, 20);
    let best = ",", bestScore = -1;
    for (const d of [",", ";", "\t", "|"]) {
      const counts = lines.map((l) => countOutsideQuotes(l, d));
      if (!counts.length || counts[0] === 0) continue;
      const consistent = counts.filter((c) => c === counts[0]).length;
      const score = consistent * 1000 + counts[0];
      if (score > bestScore) { bestScore = score; best = d; }
    }
    return best;
  }
  function countOutsideQuotes(line, d) {
    let n = 0, q = false;
    for (const ch of line) { if (ch === '"') q = !q; else if (ch === d && !q) n++; }
    return n;
  }

  /** CSV con campi tra virgolette ("" = virgolette letterali). Restituisce righe di stringhe. */
  function parseCSV(text) {
    text = text.replace(/^﻿/, "");
    const d = sniffDelimiter(text);
    const rows = [];
    let row = [], field = "", q = false, i = 0;
    while (i < text.length) {
      const ch = text[i];
      if (q) {
        if (ch === '"') {
          if (text[i + 1] === '"') { field += '"'; i += 2; continue; }
          q = false; i++; continue;
        }
        field += ch; i++; continue;
      }
      if (ch === '"') { q = true; i++; continue; }
      if (ch === d) { row.push(field); field = ""; i++; continue; }
      if (ch === "\r" || ch === "\n") {
        row.push(field); rows.push(row); row = []; field = "";
        i += ch === "\r" && text[i + 1] === "\n" ? 2 : 1;
        continue;
      }
      field += ch; i++;
    }
    if (field !== "" || row.length) { row.push(field); rows.push(row); }
    return rows;
  }

  /** Legge un File/Blob (o ArrayBuffer + nome) e restituisce le righe grezze del primo foglio. */
  async function readTable(file, filename) {
    const name = filename ?? file.name ?? "";
    const buf = file instanceof ArrayBuffer ? file : await file.arrayBuffer();
    if (!buf.byteLength) throw new InputError("Il file è vuoto.");
    if (buf.byteLength > MAX_BYTES) throw new InputError("File troppo grande (massimo 2 MB).");
    const suffix = suffixOf(name);
    try {
      if (CSV.includes(suffix)) return parseCSV(new TextDecoder("utf-8").decode(buf));
      if (EXCEL.includes(suffix)) {
        if (typeof root.readXlsxFile !== "function") throw new Error("lettore Excel non disponibile");
        const sheets = await root.readXlsxFile(new Blob([buf]));
        return sheets.length ? sheets[0].data : [];
      }
    } catch (e) {
      throw new InputError(`Impossibile leggere il file '${name}': ${e.message || e}`);
    }
    if (EXCEL_OLD.includes(suffix)) {
      throw new InputError("Il vecchio formato .xls non è supportato: salva il file come .xlsx o .csv.");
    }
    throw new InputError(`Formato non supportato: ${suffix || "(nessuna estensione)"} (usa .xlsx o .csv)`);
  }

  const isBlank = (v) => v === null || v === undefined || (typeof v === "string" && v.trim() === "");

  function toNumber(v) {
    if (typeof v === "number") return v;
    if (typeof v === "boolean") return v ? 1 : 0;
    if (isBlank(v)) return NaN;
    const s = String(v).trim().replace(/,/g, ".");   // virgola decimale ("7,5")
    if (!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(s)) return NaN;
    return Number(s);
  }
  function cellText(v) {
    if (v instanceof Date) return v.toISOString().slice(0, 10);
    return String(v).trim();
  }

  /**
   * Equivalente di `loader.validate`: righe grezze (intestazione inclusa) →
   * { names, qualities, values } con values[i][j] = qualità j del giocatore i.
   * Con `requireComplete: false` le celle vuote restano `null` (bozza in modifica dati).
   */
  function validate(rows, { requireComplete = true } = {}) {
    if (!rows.length) throw new InputError("Il file è vuoto.");
    const header = rows[0].map((h) => (isBlank(h) ? "" : cellText(h)));
    const body = rows.slice(1).filter((r) => r.some((v) => !isBlank(v)));   // righe vuote ignorate
    // colonne senza intestazione (colonne vuote di Excel) ignorate
    const cols = header.map((h, j) => j).filter((j) => header[j] !== "");
    if (cols.length < 2) throw new InputError("Servono almeno 2 colonne: nome giocatore + almeno una qualità.");

    const [nameCol, ...qCols] = cols;
    const names = body.map((r) => (isBlank(r[nameCol]) ? "" : cellText(r[nameCol])));
    if (!names.length) throw new InputError("Nessun giocatore nel file.");
    if (names.some((n) => n === "")) throw new InputError("Ci sono righe senza nome del giocatore.");
    const seen = new Set(), dup = [];
    for (const n of names) { if (seen.has(n) && !dup.includes(n)) dup.push(n); seen.add(n); }
    if (dup.length) throw new InputError(`Nomi duplicati: ${dup.join(", ")}`);

    const qualities = qCols.map((j) => header[j]);
    const dupQ = qualities.filter((q, i) => qualities.indexOf(q) !== i);
    if (dupQ.length) throw new InputError(`Qualità duplicate: ${[...new Set(dupQ)].join(", ")}`);

    const problems = [];
    const values = body.map((r, i) => qCols.map((j, c) => {
      if (isBlank(r[j])) {
        if (requireComplete) problems.push({ q: header[j], name: names[i] });
        return null;
      }
      const n = toNumber(r[j]);
      if (!Number.isFinite(n)) problems.push({ q: header[j], name: names[i], raw: r[j] });
      return Number.isFinite(n) ? n : null;
    }));
    if (problems.length) {
      const byQ = new Map();
      for (const p of problems) {
        if (!byQ.has(p.q)) byQ.set(p.q, []);
        byQ.get(p.q).push(p.name);
      }
      const lines = [...byQ.entries()].map(([q, ns]) => `- '${q}': valori mancanti o non numerici per ${[...new Set(ns)].join(", ")}`);
      throw new InputError("Dati non validi:\n" + lines.join("\n"));
    }
    return { names, qualities, values };
  }

  /** True se ogni valore di qualità è un numero finito. */
  function isComplete(players) {
    return !!players && players.values.every((row) => row.every((v) => Number.isFinite(v)));
  }

  async function loadPlayers(file, filename) {
    return validate(await readTable(file, filename));
  }

  // ------------------------------------------------------------------ modifica ed export della tabella

  const NAME_HEADER = "Giocatore";

  /** Tabella → righe grezze (intestazione inclusa), lo stesso formato che `validate` accetta. */
  function toRows(players) {
    return [[NAME_HEADER, ...players.qualities], ...players.names.map((n, i) => [n, ...players.values[i]])];
  }

  /**
   * Applica una modifica alla tabella e la rivalida con le stesse regole del caricamento
   * (nomi unici, valori numerici, virgola decimale accettata). Non modifica l'originale.
   *   { op: "set", i, j, value }          valore della qualità j del giocatore i
   *   { op: "rename", i, name }           nuovo nome del giocatore i
   *   { op: "add", name, values }         nuovo giocatore in fondo (un valore per qualità)
   *   { op: "remove", i }                 elimina il giocatore i
   *   { op: "addColumn", name }           nuova qualità in fondo (celle vuote / null)
   *   { op: "removeColumn", j }           elimina la qualità j
   * Con tabella già incompleta, oppure dopo `addColumn`, la validazione accetta celle vuote
   * (`null`) finché non si richiede il commit completo (`requireComplete: true`).
   */
  function editPlayers(players, edit, opts = {}) {
    const rows = toRows(players);
    const row = (i) => {
      if (!Number.isInteger(i) || i < 0 || i >= players.names.length) throw new InputError("Giocatore inesistente.");
      return rows[i + 1];
    };
    const need = (v, msg) => { if (isBlank(v)) throw new InputError(msg); };
    let requireComplete = opts.requireComplete !== undefined
      ? !!opts.requireComplete
      : (edit.op !== "addColumn" && isComplete(players));
    switch (edit.op) {
      case "set": {
        const r = row(edit.i);
        if (!Number.isInteger(edit.j) || edit.j < 0 || edit.j >= players.qualities.length) throw new InputError("Qualità inesistente.");
        if (isBlank(edit.value)) {
          if (requireComplete) throw new InputError(`Manca il valore di '${players.qualities[edit.j]}' per ${players.names[edit.i]}.`);
          r[edit.j + 1] = "";
          break;
        }
        if (!Number.isFinite(toNumber(edit.value))) {
          throw new InputError(`'${String(edit.value).trim()}' non è un numero ('${players.qualities[edit.j]}' di ${players.names[edit.i]}).`);
        }
        r[edit.j + 1] = edit.value;
        break;
      }
      case "rename":
        need(edit.name, "Il nome del giocatore non può essere vuoto.");
        row(edit.i)[0] = edit.name;
        break;
      case "add": {
        need(edit.name, "Inserisci il nome del nuovo giocatore.");
        const vals = edit.values || [];
        const missing = players.qualities.filter((_, j) => isBlank(vals[j]));
        if (missing.length) throw new InputError(`Mancano i valori di: ${missing.join(", ")}`);
        rows.push([edit.name, ...players.qualities.map((_, j) => vals[j])]);
        break;
      }
      case "remove":
        row(edit.i);
        if (players.names.length <= 1) throw new InputError("Deve restare almeno un giocatore.");
        rows.splice(edit.i + 1, 1);
        break;
      case "addColumn": {
        need(edit.name, "Inserisci il nome della qualità.");
        const name = cellText(edit.name);
        if (!name) throw new InputError("Inserisci il nome della qualità.");
        if (players.qualities.some((q) => q === name)) throw new InputError(`Qualità duplicate: ${name}`);
        rows[0].push(name);
        for (let i = 1; i < rows.length; i++) rows[i].push("");
        requireComplete = false;
        break;
      }
      case "removeColumn": {
        if (!Number.isInteger(edit.j) || edit.j < 0 || edit.j >= players.qualities.length) throw new InputError("Qualità inesistente.");
        if (players.qualities.length <= 1) throw new InputError("Deve restare almeno una qualità.");
        const col = edit.j + 1;
        for (const r of rows) r.splice(col, 1);
        break;
      }
      default:
        throw new Error(`Modifica sconosciuta: ${edit.op}`);
    }
    return validate(rows, { requireComplete });
  }

  /** CSV con separatore "," e punto decimale: si ricarica identico con `loadPlayers`. */
  function toCSV(players) {
    const cell = (v) => {
      const s = String(v);
      return /[",\r\n]/.test(s) || s !== s.trim() ? `"${s.replace(/"/g, '""')}"` : s;
    };
    return toRows(players).map((r) => r.map(cell).join(",")).join("\n") + "\n";
  }

  /** Foglio Excel della tabella giocatori (per `writeXlsxFile`). */
  function playersSheet(players) {
    const [header, ...body] = toRows(players);
    return {
      sheet: "Giocatori",
      data: [
        header.map((v) => ({ value: String(v), fontWeight: "bold" })),
        ...body.map(([n, ...vals]) => [{ value: String(n) }, ...vals.map((v) => ({ value: v }))]),
      ],
      stickyRowsCount: 1,
    };
  }

  function suggestKeeper(qualities) {
    return qualities.find((q) => PAROLE_PORTIERE.includes(q.trim().toLowerCase())) ?? null;
  }

  function filterPresenti(players, presenti) {
    const lookup = new Map(players.names.map((n, i) => [n.toLowerCase(), i]));
    const missing = presenti.filter((p) => !lookup.has(p.toLowerCase()));
    if (missing.length) throw new InputError(`Giocatori presenti non trovati nel file: ${missing.join(", ")}`);
    const idx = [...new Set(presenti.map((p) => lookup.get(p.toLowerCase())))];
    return {
      names: idx.map((i) => players.names[i]),
      qualities: players.qualities,
      values: idx.map((i) => players.values[i]),
    };
  }

  // ------------------------------------------------------------------ punteggi

  /** Rende le colonne confrontabili (z-score / min-max / nessuna). */
  function normalize(values, method) {
    const n = values.length, s = n ? values[0].length : 0;
    if (method === "nessuna") return values.map((r) => r.slice());
    const out = values.map(() => new Array(s));
    for (let c = 0; c < s; c++) {
      const col = values.map((r) => r[c]);
      if (method === "zscore") {
        const mean = col.reduce((a, b) => a + b, 0) / n;
        const std = Math.sqrt(col.reduce((a, b) => a + (b - mean) ** 2, 0) / n);   // ddof=0
        for (let i = 0; i < n; i++) out[i][c] = std === 0 ? 0 : (col[i] - mean) / std;
      } else if (method === "minmax") {
        const lo = Math.min(...col), span = Math.max(...col) - lo;
        for (let i = 0; i < n; i++) out[i][c] = span === 0 ? 0 : (col[i] - lo) / span;
      } else {
        throw new Error(method);
      }
    }
    return out;
  }

  const weightOf = (config, q) => (q in (config.pesi || {}) ? Number(config.pesi[q]) : 1.0);

  /** Media pesata delle qualità normalizzate. */
  function overall(Z, weights) {
    const tot = weights.reduce((a, b) => a + b, 0);
    return Z.map((r) => r.reduce((a, v, c) => a + v * weights[c], 0) / tot);
  }

  function validateConfig(config, qualities) {
    if (!NORMALIZZAZIONI.includes(config.normalizzazione)) {
      throw new InputError(`normalizzazione deve essere una tra ${NORMALIZZAZIONI.join(", ")}`);
    }
    const pesi = config.pesi || {};
    const unknown = Object.keys(pesi).filter((q) => !qualities.includes(q));
    if (unknown.length) {
      throw new InputError(`Pesi per qualità inesistenti: ${unknown.join(", ")} (colonne disponibili: ${qualities.join(", ")})`);
    }
    if (Object.values(pesi).some((w) => w < 0)) throw new InputError("I pesi non possono essere negativi.");
    if (qualities.reduce((a, q) => a + weightOf(config, q), 0) <= 0) {
      throw new InputError("Almeno una qualità deve avere peso maggiore di zero.");
    }
    if (config.colonna_portiere != null && !qualities.includes(config.colonna_portiere)) {
      throw new InputError(`colonna_portiere '${config.colonna_portiere}' non trovata.`);
    }
    if (!(config.tentativi >= 1)) throw new InputError("tentativi deve essere almeno 1.");
  }

  // ------------------------------------------------------------------ ricerca

  /** Generatore pseudo-casuale con seme (mulberry32): stessi parametri + seed = stesso risultato. */
  function makeRng(seed) {
    let a = (seed ?? Math.floor(Math.random() * 2 ** 32)) >>> 0;
    const next = () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    const permutation = (arr) => {
      const p = Array.from(arr);
      for (let i = p.length - 1; i > 0; i--) {
        const j = Math.floor(next() * (i + 1));
        [p[i], p[j]] = [p[j], p[i]];
      }
      return p;
    };
    return { next, permutation };
  }

  /** Le prime n % k squadre hanno un giocatore in più. */
  function teamSizes(n, k) {
    const base = Math.floor(n / k), extra = n % k;
    return Array.from({ length: k }, (_, i) => base + (i < extra ? 1 : 0));
  }

  /**
   * squilibrio = (forza_max - forza_min) + lam * media_pesata_q(media_max - media_min)
   * S[t][q] = somma qualità q in squadra t, O[t] = somma punteggi complessivi.
   */
  function objective(S, O, sizes, weights, wsum, lam, bonus, minSize) {
    const k = sizes.length, s = weights.length;
    let hi = -Infinity, lo = Infinity;
    for (let t = 0; t < k; t++) {
      const st = O[t] / sizes[t] + bonus * (sizes[t] - minSize);
      if (st > hi) hi = st;
      if (st < lo) lo = st;
    }
    let skill = 0;
    for (let c = 0; c < s; c++) {
      let mh = -Infinity, ml = Infinity;
      for (let t = 0; t < k; t++) {
        const m = S[t][c] / sizes[t];
        if (m > mh) mh = m;
        if (m < ml) ml = m;
      }
      skill += (mh - ml) * weights[c];
    }
    return hi - lo + lam * (skill / wsum);
  }

  function initial(n, sizes, keepers, rng) {
    const k = sizes.length;
    const slots = [];
    sizes.forEach((sz, t) => { for (let x = 0; x < sz; x++) slots.push(t); });
    const assign = new Array(n);
    if (!keepers) {
      rng.permutation(Array.from({ length: n }, (_, i) => i)).forEach((p, x) => { assign[p] = slots[x]; });
      return assign;
    }
    const kp = [], others = [];
    for (let i = 0; i < n; i++) (keepers[i] ? kp : others).push(i);
    rng.permutation(kp).forEach((p, t) => { assign[p] = t; });
    const remaining = slots.slice();
    for (let t = 0; t < k; t++) remaining.splice(remaining.indexOf(t), 1);
    const shuffled = rng.permutation(remaining);
    rng.permutation(others).forEach((p, x) => { assign[p] = shuffled[x]; });
    return assign;
  }

  /** Discesa: applica lo scambio che riduce di più lo squilibrio, finché nessuno migliora. */
  function descend(assign, Z, ov, sizes, weights, wsum, lam, bonus, keepers) {
    const n = Z.length, k = sizes.length, s = weights.length;
    const minSize = Math.min(...sizes);
    const S = Array.from({ length: k }, () => new Array(s).fill(0));
    const O = new Array(k).fill(0);
    for (let i = 0; i < n; i++) {
      O[assign[i]] += ov[i];
      for (let c = 0; c < s; c++) S[assign[i]][c] += Z[i][c];
    }
    let current = objective(S, O, sizes, weights, wsum, lam, bonus, minSize);

    const apply = (a, b, i, j, sign) => {   // giocatore i: a → b, giocatore j: b → a
      const dO = sign * (ov[j] - ov[i]);
      O[a] += dO; O[b] -= dO;
      for (let c = 0; c < s; c++) {
        const d = sign * (Z[j][c] - Z[i][c]);
        S[a][c] += d; S[b][c] -= d;
      }
    };

    for (;;) {
      let best = Infinity, bi = -1, bj = -1;
      for (let i = 0; i < n; i++) {
        for (let j = i + 1; j < n; j++) {
          const a = assign[i], b = assign[j];
          if (a === b) continue;
          if (keepers && keepers[i] !== keepers[j]) continue;
          apply(a, b, i, j, 1);
          const v = objective(S, O, sizes, weights, wsum, lam, bonus, minSize);
          apply(a, b, i, j, -1);
          if (v < best) { best = v; bi = i; bj = j; }
        }
      }
      if (bi < 0 || best >= current - 1e-12) return { assign, value: current };
      const a = assign[bi], b = assign[bj];
      apply(a, b, bi, bj, 1);
      assign[bi] = b; assign[bj] = a;
      // ricalcolo esatto per non accumulare errori di arrotondamento
      current = objective(S, O, sizes, weights, wsum, lam, bonus, minSize);
    }
  }

  /** Migliori `nSolutions` soluzioni distinte (ripartenze casuali + discesa). */
  function balance(Z, ov, nTeams, weights, opts = {}) {
    const { lam = 0.5, bonus = 0.2, keepers = null, restarts = 200, nSolutions = 3, seed = null } = opts;
    const n = Z.length;
    if (nTeams < 2) throw new InputError("Servono almeno 2 squadre.");
    if (n < nTeams) throw new InputError(`Troppo pochi giocatori (${n}) per ${nTeams} squadre.`);
    if (keepers && keepers.filter(Boolean).length !== nTeams) {
      throw new InputError("Il numero di portieri deve essere uguale al numero di squadre.");
    }
    const rng = makeRng(seed);
    const sizes = teamSizes(n, nTeams);
    const wsum = weights.reduce((a, b) => a + b, 0);

    const found = new Map();
    for (let r = 0; r < restarts; r++) {
      const start = initial(n, sizes, keepers, rng);
      const { assign, value } = descend(start, Z, ov, sizes, weights, wsum, lam, bonus, keepers);
      const teams = Array.from({ length: nTeams }, (_, t) => {
        const idx = [];
        for (let i = 0; i < n; i++) if (assign[i] === t) idx.push(i);
        return idx;
      });
      const key = teams.map((t) => t.join(",")).sort().join("|");
      const prev = found.get(key);
      if (!prev || value < prev.objective) found.set(key, { teams, objective: value });
    }
    return [...found.values()].sort((a, b) => a.objective - b.objective).slice(0, nSolutions);
  }

  // ------------------------------------------------------------------ pipeline e viste

  function buildViews(solution, players, ov, keeperSet) {
    const views = solution.teams.map((idx) => {
      const rows = idx.map((i) => ({
        nome: players.names[i],
        forza: ov[i],
        portiere: keeperSet.has(players.names[i]),
        valori: players.values[i],
      }));
      rows.sort((a, b) => b.forza - a.forza);
      return { nome: "", giocatori: rows, forza: rows.reduce((a, r) => a + r.forza, 0) / rows.length };
    });
    views.sort((a, b) => b.giocatori.length - a.giocatori.length || b.forza - a.forza);
    views.forEach((v, i) => { v.nome = `Squadra ${String.fromCharCode(65 + i)}`; });
    return views;
  }

  function teamMeans(view, qualities) {
    return Object.fromEntries(qualities.map((q, c) => [
      q, view.giocatori.reduce((a, g) => a + g.valori[c], 0) / view.giocatori.length,
    ]));
  }

  /** Equivalente di `core.genera`: restituisce [{ objective, views }]. */
  function genera(players, nSquadre, config, { nSoluzioni = 3, seed = null } = {}) {
    config = { ...DEFAULT_CONFIG, ...config };
    const { qualities, values } = players;
    validateConfig(config, qualities);
    if (nSquadre < 2) throw new InputError("Servono almeno 2 squadre.");
    if (players.names.length < nSquadre) {
      throw new InputError(`Troppo pochi giocatori (${players.names.length}) per ${nSquadre} squadre.`);
    }
    if (nSoluzioni < 1) throw new InputError("Serve almeno 1 soluzione.");

    const weights = qualities.map((q) => weightOf(config, q));
    const Z = normalize(values, config.normalizzazione);
    const ov = overall(Z, weights);

    let keepersMask = null;
    const keeperSet = new Set();
    if (config.colonna_portiere) {
      const c = qualities.indexOf(config.colonna_portiere);
      const order = players.names.map((_, i) => i).sort((a, b) => values[b][c] - values[a][c]);   // stabile
      order.slice(0, nSquadre).forEach((i) => keeperSet.add(players.names[i]));
      keepersMask = players.names.map((nm) => keeperSet.has(nm));
    }

    const solutions = balance(Z, ov, nSquadre, weights, {
      lam: config.peso_equilibrio_qualita,
      bonus: config.bonus_uomo_in_piu,
      keepers: keepersMask,
      restarts: config.tentativi,
      nSolutions: nSoluzioni,
      seed,
    });
    return solutions.map((sol) => ({ objective: sol.objective, views: buildViews(sol, players, ov, keeperSet) }));
  }

  const r = (x, d) => Math.round(x * 10 ** d) / 10 ** d;

  /** Stesse informazioni della vecchia `POST /api/giocatori`. */
  function describePlayers(players) {
    return {
      giocatori: players.names,
      qualita: players.qualities,
      valori: players.values.map((row) => row.map((v) => r(v, 2))),
      colonna_portiere_suggerita: suggestKeeper(players.qualities),
    };
  }

  /**
   * Stesso input e stessa risposta della vecchia `POST /api/squadre`:
   * params = { squadre, presenti, soluzioni, seed, impostazioni }.
   */
  function calcola(allPlayers, params = {}) {
    const players = params.presenti ? filterPresenti(allPlayers, params.presenti) : allPlayers;
    const imp = params.impostazioni || {};
    const config = {
      ...DEFAULT_CONFIG,
      ...imp,
      pesi: Object.fromEntries(Object.entries(imp.pesi || {}).filter(([q]) => players.qualities.includes(q))),
      colonna_portiere: imp.colonna_portiere || null,
    };
    const results = genera(players, params.squadre ?? 2, config, { nSoluzioni: params.soluzioni ?? 3, seed: params.seed ?? null });
    return { players, results };
  }

  function toResponse({ players, results }) {
    return {
      qualita: players.qualities,
      n_giocatori: players.names.length,
      soluzioni: results.map(({ objective, views }) => ({
        squilibrio: r(objective, 4),
        squadre: views.map((v) => {
          const medie = teamMeans(v, players.qualities);
          return {
            nome: v.nome,
            forza: r(v.forza, 3),
            giocatori: v.giocatori.map((g) => ({ nome: g.nome, forza: r(g.forza, 3), portiere: g.portiere })),
            medie: Object.fromEntries(players.qualities.map((q) => [q, r(medie[q], 2)])),
          };
        }),
      })),
    };
  }

  /** Fogli per l'export Excel (stessa struttura di `report.write_excel`). */
  function excelSheets({ players, results }) {
    const q = players.qualities;
    // solo dati semplici: il risultato deve poter uscire dal Web Worker (structured clone)
    const H = (v) => ({ value: v, fontWeight: "bold" });
    const N = (v) => ({ value: v });
    const T = (v) => ({ value: String(v) });
    const sheets = [];
    results.forEach(({ views }, s) => {
      const rows = [["Giocatore", "Squadra", "Portiere", "Forza", ...q].map(H)];
      for (const v of views) {
        for (const g of v.giocatori) rows.push([T(g.nome), T(v.nome), T(g.portiere ? "sì" : ""), N(g.forza), ...g.valori.map(N)]);
      }
      const summary = [["Squadra", "Giocatori", "Forza media", ...q].map(H)];
      for (const v of views) {
        const m = teamMeans(v, q);
        summary.push([T(v.nome), N(v.giocatori.length), N(v.forza), ...q.map((x) => N(m[x]))]);
      }
      sheets.push({ sheet: `Soluzione ${s + 1}`, data: rows, stickyRowsCount: 1 });
      sheets.push({ sheet: `Soluzione ${s + 1} - medie`, data: summary, stickyRowsCount: 1 });
    });
    return sheets;
  }

  const api = {
    InputError, MAX_BYTES,
    parseCSV, readTable, validate, loadPlayers, filterPresenti, suggestKeeper,
    toRows, editPlayers, isComplete, toCSV, playersSheet,
    normalize, overall, teamSizes, objective, balance, genera,
    describePlayers, calcola, toResponse, excelSheets, makeRng,
  };
  root.TeamEngine = api;
  if (typeof module === "object" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
