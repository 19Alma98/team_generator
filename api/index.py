"""API web del generatore di squadre, per prove locali.

Il sito pubblicato su Vercel non la usa: il calcolo avviene nel browser (public/engine.js)
e `.vercelignore` esclude questa cartella dal deploy.

In locale:  uvicorn api.index:app --reload   →  http://127.0.0.1:8000
"""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))  # il pacchetto non è installato sulla piattaforma

from fastapi import FastAPI, File, Form, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field, ValidationError  # noqa: E402

from team_generator.config import Config  # noqa: E402
from team_generator.core import genera  # noqa: E402
from team_generator.loader import InputError, filter_presenti, load_players_bytes  # noqa: E402
from team_generator.report import summary_table, write_excel  # noqa: E402

ESEMPIO = ROOT / "esempi" / "giocatori.csv"
MAX_BYTES = 2 * 1024 * 1024
PAROLE_PORTIERE = ("porta", "portiere", "portieri", "gk", "goalkeeper")

app = FastAPI(title="Team generator", docs_url="/api/docs", openapi_url="/api/openapi.json")


class Impostazioni(BaseModel):
    normalizzazione: Literal["zscore", "minmax", "nessuna"] = "zscore"
    pesi: dict[str, float] = Field(default_factory=dict)
    colonna_portiere: str | None = None
    bonus_uomo_in_piu: float = Field(0.2, ge=0, le=5)
    peso_equilibrio_qualita: float = Field(0.5, ge=0, le=10)
    tentativi: int = Field(200, ge=1, le=2000)


class Richiesta(BaseModel):
    squadre: int = Field(2, ge=2, le=20)
    presenti: list[str] | None = None
    soluzioni: int = Field(3, ge=1, le=10)
    seed: int | None = None
    impostazioni: Impostazioni = Field(default_factory=Impostazioni)


@app.exception_handler(InputError)
async def _input_error(_, exc: InputError):
    return JSONResponse(status_code=400, content={"errore": str(exc)})


async def _players(file: UploadFile):
    content = await file.read()
    if len(content) > MAX_BYTES:
        raise InputError("File troppo grande (massimo 2 MB).")
    return load_players_bytes(content, file.filename or "")


def _richiesta(params: str) -> Richiesta:
    try:
        return Richiesta.model_validate_json(params or "{}")
    except ValidationError as e:
        dettagli = "; ".join(
            f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()
        )
        raise InputError(f"Parametri non validi: {dettagli}") from e


async def _calcola(file: UploadFile, params: str):
    req = _richiesta(params)
    players = await _players(file)
    if req.presenti is not None:
        players = filter_presenti(players, req.presenti)
    imp = req.impostazioni
    config = Config(
        normalizzazione=imp.normalizzazione,
        pesi={q: w for q, w in imp.pesi.items() if q in players.columns},
        colonna_portiere=imp.colonna_portiere or None,
        bonus_uomo_in_piu=imp.bonus_uomo_in_piu,
        peso_equilibrio_qualita=imp.peso_equilibrio_qualita,
        tentativi=imp.tentativi,
    )
    results = genera(players, req.squadre, config, n_soluzioni=req.soluzioni, seed=req.seed)
    return players, results


@app.get("/api/esempio")
def esempio():
    return FileResponse(ESEMPIO, media_type="text/csv", filename="giocatori.csv")


@app.post("/api/giocatori")
async def giocatori(file: UploadFile = File(...)):
    """Legge il file e restituisce nomi e qualità, per costruire il modulo."""
    players = await _players(file)
    portiere = next(
        (q for q in players.columns if q.strip().casefold() in PAROLE_PORTIERE), None
    )
    return {
        "giocatori": list(players.index),
        "qualita": list(players.columns),
        "valori": [[round(float(x), 2) for x in row] for row in players.to_numpy()],
        "colonna_portiere_suggerita": portiere,
    }


@app.post("/api/squadre")
async def squadre(file: UploadFile = File(...), params: str = Form("{}")):
    players, results = await _calcola(file, params)
    qualita = list(players.columns)
    soluzioni = []
    for sol, views in results:
        medie = summary_table(views, players)
        soluzioni.append(
            {
                "squilibrio": round(sol.objective, 4),
                "squadre": [
                    {
                        "nome": v.name,
                        "forza": round(v.strength, 3),
                        "giocatori": [
                            {
                                "nome": nome,
                                "forza": round(float(row["Forza"]), 3),
                                "portiere": bool(row["Portiere"]),
                            }
                            for nome, row in v.players.iterrows()
                        ],
                        "medie": {q: round(float(medie.loc[v.name, q]), 2) for q in qualita},
                    }
                    for v in views
                ],
            }
        )
    return {"qualita": qualita, "n_giocatori": len(players), "soluzioni": soluzioni}


@app.post("/api/excel")
async def excel(file: UploadFile = File(...), params: str = Form("{}")):
    players, results = await _calcola(file, params)
    buf = io.BytesIO()
    write_excel(buf, [views for _, views in results], players)
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="squadre.xlsx"'},
    )


# Serve anche la pagina statica (che fa i calcoli da sola nel browser).
if (ROOT / "public").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "public", html=True), name="public")
