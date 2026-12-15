import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from api.index import app  # noqa: E402

ESEMPIO = Path(__file__).resolve().parents[1] / "esempi" / "giocatori.csv"
client = TestClient(app)


def _file():
    return {"file": ("giocatori.csv", ESEMPIO.read_bytes(), "text/csv")}


def test_giocatori():
    r = client.post("/api/giocatori", files=_file())
    assert r.status_code == 200
    data = r.json()
    assert len(data["giocatori"]) == 22
    assert len(data["valori"]) == 22
    assert all(len(r) == len(data["qualita"]) for r in data["valori"])
    assert data["colonna_portiere_suggerita"] == "Porta"


def test_squadre_con_presenti_e_portiere():
    presenti = client.post("/api/giocatori", files=_file()).json()["giocatori"][:13]
    params = {
        "squadre": 3,
        "presenti": presenti,
        "soluzioni": 2,
        "seed": 1,
        "impostazioni": {"colonna_portiere": "Porta", "pesi": {"Tecnica": 2}, "tentativi": 30},
    }
    r = client.post("/api/squadre", files=_file(), data={"params": json.dumps(params)})
    assert r.status_code == 200, r.text
    sol = r.json()["soluzioni"][0]
    assert sorted(len(t["giocatori"]) for t in sol["squadre"]) == [4, 4, 5]
    assert all(sum(g["portiere"] for g in t["giocatori"]) == 1 for t in sol["squadre"])
    nomi = sorted(g["nome"] for t in sol["squadre"] for g in t["giocatori"])
    assert nomi == sorted(presenti)


def test_errore_leggibile():
    bad = {"file": ("bad.csv", b"Nome,Tecnica\nA,7\nB,\n", "text/csv")}
    r = client.post("/api/squadre", files=bad, data={"params": "{}"})
    assert r.status_code == 400
    assert "valori mancanti" in r.json()["errore"]


def test_parametri_non_validi():
    r = client.post("/api/squadre", files=_file(), data={"params": '{"squadre": 1}'})
    assert r.status_code == 400
    assert "squadre" in r.json()["errore"]


def test_excel():
    r = client.post("/api/excel", files=_file(), data={"params": '{"seed": 1, "soluzioni": 1}'})
    assert r.status_code == 200
    assert r.content[:2] == b"PK"


def test_esempio_e_pagina():
    assert client.get("/api/esempio").status_code == 200
    assert "Generatore di squadre" in client.get("/").text
