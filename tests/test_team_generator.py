from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from team_generator.balancer import balance, team_sizes
from team_generator.cli import main
from team_generator.loader import InputError, filter_presenti, validate

ESEMPIO = Path(__file__).resolve().parents[1] / "esempi" / "giocatori.csv"


# --- dimensioni squadre -------------------------------------------------------

@pytest.mark.parametrize(
    "n,k,expected",
    [(10, 2, [5, 5]), (11, 2, [6, 5]), (17, 3, [6, 6, 5]), (12, 4, [3, 3, 3, 3])],
)
def test_team_sizes(n, k, expected):
    assert team_sizes(n, k).tolist() == expected


# --- lettura input ------------------------------------------------------------

def test_validate_ok_e_virgola_decimale():
    raw = pd.DataFrame({"Nome": ["A", "B"], "Tecnica": ["7,5", "6"], "Difesa": [5, 8]})
    df = validate(raw)
    assert list(df.columns) == ["Tecnica", "Difesa"]
    assert df.loc["A", "Tecnica"] == 7.5


def test_validate_valore_mancante():
    raw = pd.DataFrame({"Nome": ["A", "B"], "Tecnica": [7, None]})
    with pytest.raises(InputError, match="B"):
        validate(raw)


def test_validate_nomi_duplicati():
    raw = pd.DataFrame({"Nome": ["A", "A"], "Tecnica": [7, 6]})
    with pytest.raises(InputError, match="duplicati"):
        validate(raw)


def test_filter_presenti():
    df = pd.DataFrame({"Tecnica": [1, 2, 3]}, index=["Marco", "Luca", "Gino"])
    assert list(filter_presenti(df, ["luca", "Gino"]).index) == ["Luca", "Gino"]
    with pytest.raises(InputError, match="Pippo"):
        filter_presenti(df, ["Pippo"])


# --- bilanciamento ------------------------------------------------------------

def test_equilibrio_perfetto():
    # 1+4 = 2+3: unica soluzione perfetta
    ov = np.array([1.0, 2.0, 3.0, 4.0])
    Z = ov[:, None]
    sols = balance(Z, ov, 2, np.ones(1), restarts=20, seed=0)
    best = sols[0]
    assert best.objective == pytest.approx(0.0)
    assert sorted(sorted(t) for t in best.teams) == [[0, 3], [1, 2]]


def test_ogni_giocatore_una_volta_e_dimensioni():
    rng = np.random.default_rng(0)
    Z = rng.normal(size=(17, 5))
    ov = Z.mean(axis=1)
    for sol in balance(Z, ov, 3, np.ones(5), restarts=30, seed=1):
        assert sorted(i for t in sol.teams for i in t) == list(range(17))
        assert sorted(len(t) for t in sol.teams) == [5, 6, 6]


def test_un_portiere_per_squadra():
    rng = np.random.default_rng(0)
    Z = rng.normal(size=(12, 3))
    ov = Z.mean(axis=1)
    keepers = np.zeros(12, dtype=bool)
    keepers[[0, 1, 2]] = True
    for sol in balance(Z, ov, 3, np.ones(3), keepers=keepers, restarts=30, seed=2):
        assert all(sum(keepers[i] for i in t) == 1 for t in sol.teams)


def test_soluzioni_distinte_e_ordinate():
    rng = np.random.default_rng(3)
    Z = rng.normal(size=(10, 4))
    sols = balance(Z, Z.mean(axis=1), 2, np.ones(4), restarts=50, n_solutions=3, seed=0)
    keys = {tuple(sorted(tuple(t) for t in s.teams)) for s in sols}
    assert len(keys) == len(sols)
    assert [s.objective for s in sols] == sorted(s.objective for s in sols)


# --- CLI ----------------------------------------------------------------------

def test_cli_esempio(tmp_path, capsys):
    out = tmp_path / "squadre.xlsx"
    code = main([str(ESEMPIO), "-k", "3", "--seed", "1", "-n", "1", "-o", str(out)])
    assert code == 0
    assert "Squadra C" in capsys.readouterr().out
    assert out.exists()


def test_cli_errore_leggibile(tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("Nome,Tecnica\nA,7\nB,\n", encoding="utf-8")
    assert main([str(bad), "-k", "2"]) == 1
    assert "valori mancanti" in capsys.readouterr().err
