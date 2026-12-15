"""Pipeline completa (normalizzazione → punteggio → ricerca → viste), condivisa da CLI e web."""

from __future__ import annotations

import pandas as pd

from .balancer import Solution, balance
from .config import Config
from .loader import InputError
from .report import TeamView, build_views
from .scoring import normalize, overall, weights_vector


def genera(
    players: pd.DataFrame,
    n_squadre: int,
    config: Config,
    *,
    n_soluzioni: int = 3,
    seed: int | None = None,
) -> list[tuple[Solution, list[TeamView]]]:
    """Restituisce le migliori soluzioni, ciascuna con le viste per squadra."""
    qualita = list(players.columns)
    config.validate(qualita)

    if n_squadre < 2:
        raise InputError("Servono almeno 2 squadre.")
    if len(players) < n_squadre:
        raise InputError(f"Troppo pochi giocatori ({len(players)}) per {n_squadre} squadre.")
    if n_soluzioni < 1:
        raise InputError("Serve almeno 1 soluzione.")

    Z = normalize(players, config.normalizzazione)
    ov = overall(Z, config)

    keepers_mask = None
    keepers: set[str] = set()
    if config.colonna_portiere:
        top = players[config.colonna_portiere].sort_values(ascending=False, kind="stable")
        keepers = set(top.index[:n_squadre])
        keepers_mask = players.index.isin(keepers)

    solutions = balance(
        Z.to_numpy(),
        ov.to_numpy(),
        n_squadre,
        weights_vector(qualita, config),
        lam=config.peso_equilibrio_qualita,
        bonus=config.bonus_uomo_in_piu,
        keepers=keepers_mask,
        restarts=config.tentativi,
        n_solutions=n_soluzioni,
        seed=seed,
    )
    return [(sol, build_views(sol, players, ov, keepers)) for sol in solutions]
