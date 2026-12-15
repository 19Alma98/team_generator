"""Normalizzazione delle colonne e punteggio complessivo per giocatore."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config


def normalize(players: pd.DataFrame, method: str) -> pd.DataFrame:
    """Rende le colonne confrontabili, così nessuna qualità pesa di più solo per la scala."""
    if method == "nessuna":
        return players.astype(float)
    if method == "zscore":
        std = players.std(ddof=0).replace(0, np.nan)
        return ((players - players.mean()) / std).fillna(0.0)
    if method == "minmax":
        span = (players.max() - players.min()).replace(0, np.nan)
        return ((players - players.min()) / span).fillna(0.0)
    raise ValueError(method)


def weights_vector(columns: list[str], config: Config) -> np.ndarray:
    return np.array([config.weight(c) for c in columns], dtype=float)


def overall(normalized: pd.DataFrame, config: Config) -> pd.Series:
    """Media pesata delle qualità normalizzate."""
    w = weights_vector(list(normalized.columns), config)
    return pd.Series(normalized.to_numpy() @ w / w.sum(), index=normalized.index, name="Forza")
