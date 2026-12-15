"""Ricerca delle squadre più equilibrate.

Funzione obiettivo (da minimizzare):

    squilibrio = (forza_max - forza_min)
               + peso_equilibrio_qualita * media_pesata_su_qualità(media_max - media_min)

dove la forza di una squadra è la media dei punteggi complessivi dei suoi giocatori,
più `bonus_uomo_in_piu` per ogni giocatore oltre la dimensione minima.

Algoritmo: ripartenze casuali + discesa con scambi (a ogni passo si applica lo scambio
di due giocatori tra squadre diverse che riduce di più lo squilibrio, finché nessuno
scambio migliora). Gli scambi mantengono le dimensioni delle squadre e, se configurato,
un portiere per squadra.
"""

from dataclasses import dataclass

import numpy as np


@dataclass
class Solution:
    """Rappresenta una possibile soluzione trovata dall'algoritmo di ricerca.

    Args:
        teams: lista di liste di indici dei giocatori per squadra
        objective: valore dell'obiettivo per la soluzione
    """
    teams: list[list[int]]
    objective: float


def team_sizes(n_players: int, n_teams: int) -> np.ndarray:
    """Dimensioni il più uguali possibile: le prime n % k squadre hanno un giocatore in più.

    Args:
        n_players: numero di giocatori
        n_teams: numero di squadre

    Returns:
        array di dimensioni delle squadre
    """
    base, extra = divmod(n_players, n_teams)
    return np.array([base + 1] * extra + [base] * (n_teams - extra), dtype=float)


def objective(
    skill_sums: np.ndarray,
    overall_sums: np.ndarray,
    sizes: np.ndarray,
    weights: np.ndarray,
    lam: float,
    bonus: float,
) -> np.ndarray:
    """Calcola il valore della funzione obiettivo per una possibile squadra.

    Args:
        skill_sums: array di somme dei punteggi delle skill dei giocatori per squadra
        overall_sums: array di somme dei punteggi delle overall dei giocatori per squadra
        sizes: array di dimensioni delle squadre
        weights: array di pesi dei punteggi delle skill
        lam: parametro di regolarizzazione
        bonus: bonus per i giocatori in più

    Returns:
        array di valori dell'obiettivo per ogni squadra
    """
    strength = overall_sums / sizes + bonus * (sizes - sizes.min())
    spread = strength.max(axis=-1) - strength.min(axis=-1)
    means = skill_sums / sizes.reshape(-1, 1)
    skill_spread = (means.max(axis=-2) - means.min(axis=-2)) @ weights / weights.sum()
    return spread + lam * skill_spread


def _initial(
    n: int, sizes: np.ndarray, keepers: np.ndarray | None, rng: np.random.Generator
) -> np.ndarray:
    """Inizializza una soluzione casuale.

    Args:
        n: numero di giocatori
        sizes: array di dimensioni delle squadre
        keepers: array di booleani indicanti se il giocatore è un portiere
        rng: generatore di numeri casuali

    Returns:
        array di interi che rappresenta la squadra di ogni giocatore
    """
    k = len(sizes)
    slots = np.repeat(np.arange(k), sizes.astype(int))
    assign = np.empty(n, dtype=int)
    if keepers is None:
        assign[rng.permutation(n)] = slots
        return assign
    kp = np.flatnonzero(keepers)
    others = np.flatnonzero(~keepers)
    assign[rng.permutation(kp)] = np.arange(k) 
    remaining = slots.copy()
    for t in range(k):
        remaining = np.delete(remaining, np.flatnonzero(remaining == t)[0])
    assign[rng.permutation(others)] = rng.permutation(remaining)
    return assign


def _descend(
    assign: np.ndarray,
    Z: np.ndarray,
    ov: np.ndarray,
    sizes: np.ndarray,
    weights: np.ndarray,
    lam: float,
    bonus: float,
    keepers: np.ndarray | None,
    I: np.ndarray,
    J: np.ndarray,
) -> tuple[np.ndarray, float]:
    """Effettua un aggiornamento della soluzione lungo la funzione obiettivo per una possibile squadra.

    Args:
        assign: array di interi che rappresenta la squadra di ogni giocatore
        Z: array di punteggi delle skill dei giocatori
        ov: array di punteggi delle overall dei giocatori
        sizes: array di dimensioni delle squadre
        weights: array di pesi dei punteggi delle skill
        lam: parametro di regolarizzazione
        bonus: bonus per i giocatori in più
        keepers: array di booleani indicanti se il giocatore è un portiere
        I: array di indici dei giocatori
        J: array di indici dei giocatori

    Returns:
        tuple[np.ndarray, float]: array di interi che rappresenta la squadra di ogni giocatore e il valore dell'obiettivo per la soluzione
    """
    k, s = len(sizes), Z.shape[1]
    S = np.zeros((k, s))
    np.add.at(S, assign, Z)
    O = np.bincount(assign, weights=ov, minlength=k).astype(float)
    current = float(objective(S, O, sizes, weights, lam, bonus))

    while True:
        mask = assign[I] != assign[J]
        if keepers is not None:
            mask &= keepers[I] == keepers[J]
        pi, pj = I[mask], J[mask]
        if len(pi) == 0:
            return assign, current
        a, b = assign[pi], assign[pj]
        rows = np.arange(len(pi))

        dZ = Z[pj] - Z[pi]
        dO = ov[pj] - ov[pi]
        T = np.broadcast_to(S, (len(pi), k, s)).copy()
        T[rows, a] += dZ
        T[rows, b] -= dZ
        To = np.broadcast_to(O, (len(pi), k)).copy()
        To[rows, a] += dO
        To[rows, b] -= dO

        values = objective(T, To, sizes, weights, lam, bonus)
        best = int(np.argmin(values))
        if values[best] >= current - 1e-12:
            return assign, current

        i, j = pi[best], pj[best]
        S, O = T[best], To[best]
        assign[i], assign[j] = assign[j], assign[i]
        current = float(values[best])


def balance(
    Z: np.ndarray,
    ov: np.ndarray,
    n_teams: int,
    weights: np.ndarray,
    *,
    lam: float = 0.5,
    bonus: float = 0.2,
    keepers: np.ndarray | None = None,
    restarts: int = 200,
    n_solutions: int = 3,
    seed: int | None = None,
) -> list[Solution]:
    """Trova le migliori `n_solutions` per le squadre.

    Args:
        Z: array di punteggi delle skill dei giocatori
        ov: array di punteggi delle overall dei giocatori
        n_teams: numero di squadre
        weights: array di pesi dei punteggi delle skill
        lam: parametro di regolarizzazione
        bonus: bonus per i giocatori in più
        keepers: array di booleani indicanti se il giocatore è un portiere
        restarts: numero di ripetizioni dell'algoritmo
        n_solutions: numero di soluzioni da trovare
        seed: seme per il generatore di numeri casuali

    Returns:
        list[Solution]: lista di soluzioni trovate
    """
    n = Z.shape[0]
    if n_teams < 2:
        raise ValueError("Servono almeno 2 squadre.")
    if n < n_teams:
        raise ValueError(f"Troppo pochi giocatori ({n}) per {n_teams} squadre.")
    if keepers is not None and keepers.sum() != n_teams:
        raise ValueError("Il numero di portieri deve essere uguale al numero di squadre.")

    rng = np.random.default_rng(seed)
    sizes = team_sizes(n, n_teams)
    I, J = np.triu_indices(n, k=1)

    found: dict[tuple, Solution] = {}
    for _ in range(restarts):
        assign = _initial(n, sizes, keepers, rng)
        assign, value = _descend(assign, Z, ov, sizes, weights, lam, bonus, keepers, I, J)
        teams = [sorted(np.flatnonzero(assign == t).tolist()) for t in range(n_teams)]
        key = tuple(sorted(tuple(t) for t in teams))
        if key not in found or value < found[key].objective:
            found[key] = Solution(teams=teams, objective=value)

    return sorted(found.values(), key=lambda sol: sol.objective)[:n_solutions]
