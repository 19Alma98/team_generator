"""La versione JavaScript (public/engine.js, usata dal sito) deve dare gli stessi risultati di quella Python."""

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from team_generator.config import Config
from team_generator.core import genera
from team_generator.loader import load_players, validate
from team_generator.scoring import normalize, overall

ROOT = Path(__file__).resolve().parents[1]
ESEMPIO = ROOT / "esempi" / "giocatori.csv"
HARNESS = Path(__file__).with_name("engine_harness.cjs")

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js non installato")


def js(**req):
    out = subprocess.run(
        ["node", str(HARNESS)], input=json.dumps(req), capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout)


def test_esempio_pubblico_allineato():
    assert (ROOT / "public" / "giocatori-esempio.csv").read_bytes() == ESEMPIO.read_bytes()


def test_lettura_csv():
    players = load_players(ESEMPIO)
    res = js(cmd="load", file=str(ESEMPIO))["ok"]
    assert res["giocatori"] == list(players.index)
    assert res["qualita"] == list(players.columns)
    assert np.allclose(res["valori"], players.to_numpy().round(2))
    assert res["colonna_portiere_suggerita"] == "Porta"


def test_lettura_xlsx_e_punto_e_virgola(tmp_path):
    players = load_players(ESEMPIO)
    xlsx = tmp_path / "g.xlsx"
    players.reset_index().to_excel(xlsx, index=False)
    assert js(cmd="load", file=str(xlsx))["ok"]["giocatori"] == list(players.index)

    csv = tmp_path / "g.csv"
    csv.write_text("Nome;Tecnica;Difesa\nA;7,5;5\nB;6;8\n", encoding="utf-8")
    res = js(cmd="load", file=str(csv))["ok"]
    assert res["qualita"] == ["Tecnica", "Difesa"]
    assert res["valori"] == [[7.5, 5], [6, 8]]


@pytest.mark.parametrize(
    "rows,frammento",
    [
        ([["Nome", "Tecnica"], ["A", 7], ["A", 6]], "Nomi duplicati: A"),
        ([["Nome", "Tecnica"], ["A", 7], ["B", None]], "'Tecnica': valori mancanti o non numerici per B"),
        ([["Nome", "Tecnica"], ["A", 7], ["B", "x"]], "per B"),
        ([["Nome"], ["A"]], "Servono almeno 2 colonne"),
    ],
)
def test_errori_input(rows, frammento):
    res = js(cmd="load", rows=rows)
    assert res["input_error"] and frammento in res["error"]


@pytest.mark.parametrize("method", ["zscore", "minmax", "nessuna"])
def test_normalizzazione_e_forza(method):
    players = load_players(ESEMPIO)
    pesi = {"Tecnica": 2.0, "Porta": 0.5}
    res = js(cmd="scores", file=str(ESEMPIO), method=method, pesi=pesi)["ok"]
    Z = normalize(players, method)
    assert np.allclose(res["Z"], Z.to_numpy())
    assert np.allclose(res["overall"], overall(Z, Config(pesi=pesi)).to_numpy())


@pytest.mark.parametrize("k,portiere", [(2, None), (2, "Porta"), (3, "Porta"), (4, None)])
def test_squadre_equilibrate_come_python(k, portiere):
    players = load_players(ESEMPIO)
    imp = {"colonna_portiere": portiere, "tentativi": 300}
    res = js(cmd="calcola", file=str(ESEMPIO), params={"squadre": k, "seed": 1, "soluzioni": 3, "impostazioni": imp})["ok"]

    best_py = genera(players, k, Config(colonna_portiere=portiere, tentativi=300), n_soluzioni=1, seed=1)[0][0]
    best_js = res["soluzioni"][0]["squilibrio"]
    # ricerca casuale con generatori diversi: stessa qualità, non per forza la stessa soluzione
    assert best_js <= best_py.objective * 1.05 + 1e-3

    for sol in res["soluzioni"]:
        squadre = sol["squadre"]
        assert sorted(len(t["giocatori"]) for t in squadre) == sorted(
            [len(players) // k + (i < len(players) % k) for i in range(k)]
        )
        nomi = [g["nome"] for t in squadre for g in t["giocatori"]]
        assert sorted(nomi) == sorted(players.index)
        if portiere:
            assert all(sum(g["portiere"] for g in t["giocatori"]) == 1 for t in squadre)


def test_squilibrio_ricalcolato_in_python():
    """Lo squilibrio dichiarato dal JS è quello che calcola la funzione obiettivo Python."""
    from team_generator.balancer import objective, team_sizes
    from team_generator.config import Config as C
    from team_generator.scoring import weights_vector

    players = load_players(ESEMPIO)
    presenti = list(players.index[:15])
    res = js(cmd="calcola", file=str(ESEMPIO), params={"squadre": 3, "presenti": presenti, "seed": 7, "soluzioni": 2})["ok"]
    sub = players.loc[presenti]
    cfg = C()
    Z = normalize(sub, cfg.normalizzazione)
    ov = overall(Z, cfg).to_numpy()
    w = weights_vector(list(sub.columns), cfg)
    pos = {n: i for i, n in enumerate(sub.index)}
    for sol in res["soluzioni"]:
        # le squadre del JS sono ordinate per dimensione decrescente, come team_sizes
        teams = [[pos[g["nome"]] for g in t["giocatori"]] for t in sol["squadre"]]
        sizes = team_sizes(len(sub), 3)
        S = np.array([Z.to_numpy()[t].sum(axis=0) for t in teams])
        O = np.array([ov[t].sum() for t in teams])
        assert objective(S, O, sizes, w, cfg.peso_equilibrio_qualita, cfg.bonus_uomo_in_piu) == pytest.approx(
            sol["squilibrio"], abs=1e-4
        )


def test_presenti_non_trovati():
    res = js(cmd="calcola", file=str(ESEMPIO), params={"squadre": 2, "presenti": ["Nessuno", "Alberto"]})
    assert "Giocatori presenti non trovati nel file: Nessuno" in res["error"]


def test_validate_python_e_js_concordano_su_virgola():
    import pandas as pd

    raw = pd.DataFrame({"Nome": ["A", "B"], "Tecnica": ["7,5", "6"], "Difesa": [5, 8]})
    py = validate(raw)
    res = js(cmd="load", rows=[["Nome", "Tecnica", "Difesa"], ["A", "7,5", 5], ["B", "6", 8]])["ok"]
    assert res["valori"] == py.to_numpy().tolist()


# ---------------------------------------------------------------- modifica dati nel browser


def test_modifiche_tabella():
    edits = [
        {"op": "set", "i": 0, "j": 1, "value": "7,5"},  # virgola decimale accettata come nel caricamento
        {"op": "rename", "i": 1, "name": "  Bruno B.  "},
        {"op": "add", "name": "Nuovo", "values": [5, 5, 5, 5, 5, 5, "4.5"]},
        {"op": "remove", "i": 2},
    ]
    res = js(cmd="edit", file=str(ESEMPIO), edits=edits)["ok"]
    players = load_players(ESEMPIO)
    assert res["qualities"] == list(players.columns)
    assert res["names"][:2] == [players.index[0], "Bruno B."]
    assert players.index[2] not in res["names"]
    assert res["names"][-1] == "Nuovo" and res["values"][-1] == [5, 5, 5, 5, 5, 5, 4.5]
    assert res["values"][0][1] == 7.5
    assert len(res["names"]) == len(players)


@pytest.mark.parametrize(
    "edit,frammento",
    [
        ({"op": "set", "i": 0, "j": 0, "value": "abc"}, "'abc' non è un numero ('Tecnica' di Alberto)"),
        ({"op": "add", "name": "Nuovo", "values": [5, 5, 5, 5, 5, 5, "x"]}, "'Porta': valori mancanti o non numerici per Nuovo"),
        ({"op": "set", "i": 0, "j": 0, "value": " "}, "Manca il valore di 'Tecnica' per Alberto"),
        ({"op": "rename", "i": 0, "name": "Bruno"}, "Nomi duplicati: Bruno"),
        ({"op": "rename", "i": 0, "name": ""}, "non può essere vuoto"),
        ({"op": "add", "name": "Nuovo", "values": [5, 5]}, "Mancano i valori di: Attacco, Resistenza"),
        ({"op": "add", "name": "Alberto", "values": [5] * 7}, "Nomi duplicati: Alberto"),
        ({"op": "remove", "i": 99}, "Giocatore inesistente"),
    ],
)
def test_modifiche_non_valide(edit, frammento):
    res = js(cmd="edit", file=str(ESEMPIO), edits=[edit])
    assert res["input_error"] and frammento in res["error"]


def test_non_si_elimina_l_ultimo_giocatore():
    res = js(cmd="edit", rows=[["Nome", "Tecnica"], ["A", 7]], edits=[{"op": "remove", "i": 0}])
    assert "almeno un giocatore" in res["error"]


def test_aggiungi_e_rimuovi_colonna():
    base = [["Nome", "Tecnica"], ["A", 7], ["B", 8]]
    added = js(cmd="edit", rows=base, edits=[{"op": "addColumn", "name": "Difesa"}])["ok"]
    assert added["qualities"] == ["Tecnica", "Difesa"]
    assert added["values"] == [[7, None], [8, None]]

    filled = js(
        cmd="edit",
        rows=base,
        edits=[
            {"op": "addColumn", "name": "Difesa"},
            {"op": "set", "i": 0, "j": 1, "value": "5"},
            {"op": "set", "i": 1, "j": 1, "value": "6"},
        ],
    )["ok"]
    assert filled["values"] == [[7, 5], [8, 6]]

    removed = js(
        cmd="edit",
        rows=base,
        edits=[{"op": "addColumn", "name": "Difesa"}, {"op": "removeColumn", "j": 1}],
    )["ok"]
    assert removed["qualities"] == ["Tecnica"]
    assert removed["values"] == [[7], [8]]


@pytest.mark.parametrize(
    "edit,frammento",
    [
        ({"op": "addColumn", "name": ""}, "nome della qualità"),
        ({"op": "addColumn", "name": "Tecnica"}, "Qualità duplicate"),
        ({"op": "removeColumn", "j": 0}, "almeno una qualità"),
        ({"op": "removeColumn", "j": 99}, "Qualità inesistente"),
    ],
)
def test_colonne_non_valide(edit, frammento):
    rows = [["Nome", "Tecnica"], ["A", 7]]
    res = js(cmd="edit", rows=rows, edits=[edit])
    assert res["input_error"] and frammento in res["error"]


def test_export_csv_si_ricarica_identico(tmp_path):
    edits = [{"op": "rename", "i": 0, "name": 'Al "Bomber", jr'}, {"op": "set", "i": 1, "j": 2, "value": "6,25"}]
    edited = js(cmd="edit", file=str(ESEMPIO), edits=edits)["ok"]
    csv = js(cmd="csv", rows=[["Giocatore", *edited["qualities"]], *[[n, *v] for n, v in zip(edited["names"], edited["values"])]])["ok"]
    f = tmp_path / "export.csv"
    f.write_text(csv, encoding="utf-8")
    again = js(cmd="load", file=str(f))["ok"]
    assert again["giocatori"] == edited["names"]
    assert again["valori"] == edited["values"]
    # lo legge anche la CLI Python
    py = load_players(f)
    assert list(py.index) == edited["names"]
