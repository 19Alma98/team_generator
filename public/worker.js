/* Calcolo delle squadre fuori dal thread della pagina, così l'interfaccia non si blocca. */
importScripts("engine.js");

self.onmessage = ({ data: { id, players, params } }) => {
  try {
    const out = TeamEngine.calcola(players, params);
    self.postMessage({ id, response: TeamEngine.toResponse(out), sheets: TeamEngine.excelSheets(out) });
  } catch (e) {
    self.postMessage({ id, error: e instanceof TeamEngine.InputError ? e.message : `Errore inatteso: ${e.message || e}` });
  }
};
