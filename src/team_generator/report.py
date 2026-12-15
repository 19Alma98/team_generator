"""Presentazione dei risultati (testo e Excel)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .balancer import Solution


@dataclass
class TeamView:
    name: str
    players: pd.DataFrame  # righe: giocatori; colonne: Forza + qualità originali
    strength: float  # forza media (punteggio complessivo)


def build_views(
    solution: Solution,
    players: pd.DataFrame,
    overall: pd.Series,
    keepers: set[str],
) -> list[TeamView]:
    views = []
    for idx in solution.teams:
        names = players.index[idx]
        df = pd.concat([overall.loc[names], players.loc[names]], axis=1)
        df = df.sort_values("Forza", ascending=False)
        df.insert(0, "Portiere", ["sì" if n in keepers else "" for n in df.index])
        views.append(TeamView(name="", players=df, strength=float(overall.loc[names].mean())))
    # squadre più numerose prima, poi per forza
    views.sort(key=lambda v: (-len(v.players), -v.strength))
    for i, v in enumerate(views):
        v.name = f"Squadra {chr(ord('A') + i)}"
    return views


def summary_table(views: list[TeamView], players: pd.DataFrame) -> pd.DataFrame:
    rows = {}
    for v in views:
        row = {"Giocatori": len(v.players), "Forza media": v.strength}
        row.update(v.players[players.columns].mean().to_dict())
        rows[v.name] = row
    return pd.DataFrame(rows).T


def format_text(views: list[TeamView], players: pd.DataFrame, title: str) -> str:
    out = [title, "=" * len(title)]
    for v in views:
        out.append(f"\n{v.name} ({len(v.players)} giocatori) - forza media {v.strength:+.2f}")
        for name, row in v.players.iterrows():
            tag = " [P]" if row["Portiere"] else ""
            out.append(f"  - {name}{tag}  ({row['Forza']:+.2f})")
    summary = summary_table(views, players)
    out.append("\nMedie per qualità (scala originale):")
    out.append(summary.to_string(float_format=lambda x: f"{x:.2f}"))
    return "\n".join(out)


def write_excel(path: str | Path, all_views: list[list[TeamView]], players: pd.DataFrame) -> None:
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for i, views in enumerate(all_views, start=1):
            frames = []
            for v in views:
                df = v.players.copy()
                df.insert(0, "Squadra", v.name)
                frames.append(df)
            pd.concat(frames).rename_axis("Giocatore").to_excel(
                writer, sheet_name=f"Soluzione {i}"
            )
            summary_table(views, players).rename_axis("Squadra").to_excel(
                writer, sheet_name=f"Soluzione {i} - medie"
            )
