"""Interfaccia a riga di comando: team-gen giocatori.xlsx --squadre 2"""

from __future__ import annotations

import argparse
import sys

from .config import load_config
from .core import genera
from .loader import InputError, filter_presenti, load_players, parse_presenti
from .report import format_text, write_excel


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="team-gen",
        description="Genera squadre equilibrate da una tabella giocatori x qualità "
        "(prima colonna: nome, altre colonne: qualità numeriche).",
    )
    p.add_argument("file", help="File .xlsx o .csv con i giocatori")
    p.add_argument("-k", "--squadre", type=int, required=True, help="Numero di squadre")
    p.add_argument(
        "-p",
        "--presenti",
        help="Chi gioca: file con un nome per riga oppure 'Nome1,Nome2,...' "
        "(default: tutti i giocatori del file)",
    )
    p.add_argument("-c", "--config", help="File di configurazione YAML")
    p.add_argument("-n", "--soluzioni", type=int, default=3, help="Quante alternative mostrare")
    p.add_argument("--seed", type=int, help="Seme casuale, per risultati riproducibili")
    p.add_argument("-o", "--output", help="Salva le squadre anche in un file .xlsx")
    return p


def run(args: argparse.Namespace) -> str:
    config = load_config(args.config)
    players = load_players(args.file)
    if args.presenti:
        players = filter_presenti(players, parse_presenti(args.presenti))

    results = genera(players, args.squadre, config, n_soluzioni=args.soluzioni, seed=args.seed)

    blocks = [
        format_text(views, players, f"Soluzione {i} (squilibrio {sol.objective:.3f})")
        for i, (sol, views) in enumerate(results, start=1)
    ]
    if args.output:
        write_excel(args.output, [views for _, views in results], players)
        blocks.append(f"\nSalvato in {args.output}")
    return "\n\n".join(blocks)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        print(run(args))
    except InputError as e:
        print(f"Errore: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
