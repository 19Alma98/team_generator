"""Lettura e validazione della tabella giocatori x qualità.

Formato atteso (Excel o CSV):
- prima colonna: nome del giocatore;
- ogni altra colonna: una qualità, con valori numerici (qualsiasi scala);
- nessun valore mancante.
"""

import io
from pathlib import Path

import pandas as pd


class InputError(ValueError):
    """Errore nei dati di input, con messaggio leggibile per l'utente."""


EXCEL = {".xlsx", ".xlsm", ".xls"}
CSV = {".csv", ".txt"}


def _read(source, suffix: str) -> pd.DataFrame:
    """`source` è un percorso o un file-like (es. BytesIO da un upload)."""
    suffix = suffix.lower()
    if suffix in EXCEL:
        return pd.read_excel(source, sheet_name=0)
    if suffix in CSV:
        # sep=None: riconosce automaticamente ',' o ';' (CSV esportati da Excel in italiano)
        return pd.read_csv(source, sep=None, engine="python")
    raise InputError(f"Formato non supportato: {suffix or '(nessuna estensione)'} (usa .xlsx o .csv)")


def read_table(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if not path.exists():
        raise InputError(f"File non trovato: {path}")
    return _read(path, path.suffix)


def read_table_bytes(content: bytes, filename: str) -> pd.DataFrame:
    """Come `read_table`, ma da contenuto in memoria (il formato si deduce dal nome)."""
    if not content:
        raise InputError("Il file è vuoto.")
    try:
        return _read(io.BytesIO(content), Path(filename).suffix)
    except InputError:
        raise
    except Exception as e:  # file corrotto o formato non leggibile
        raise InputError(f"Impossibile leggere il file '{filename}': {e}") from e


def _to_numeric(col: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(col):
        return col.astype(float)
    # Supporta la virgola decimale ("7,5")
    cleaned = col.astype(str).str.strip().str.replace(",", ".", regex=False)
    return pd.to_numeric(cleaned, errors="coerce")


def validate(raw: pd.DataFrame) -> pd.DataFrame:
    """Restituisce un DataFrame indicizzato per nome giocatore, con sole colonne numeriche."""
    raw = raw.dropna(how="all")  # ignora righe completamente vuote
    raw = raw.loc[:, ~raw.columns.astype(str).str.startswith("Unnamed")]  # colonne vuote di Excel

    if raw.shape[1] < 2:
        raise InputError("Servono almeno 2 colonne: nome giocatore + almeno una qualità.")

    name_col = raw.columns[0]
    names = raw[name_col].astype(str).str.strip()
    if (raw[name_col].isna() | (names == "")).any():
        raise InputError("Ci sono righe senza nome del giocatore.")
    dup = names[names.duplicated()].unique()
    if len(dup):
        raise InputError(f"Nomi duplicati: {', '.join(dup)}")

    data = pd.DataFrame(index=pd.Index(names, name="Giocatore"))
    problems: list[str] = []
    for col in raw.columns[1:]:
        values = _to_numeric(raw[col])
        bad = names[values.isna().to_numpy()]
        if len(bad):
            problems.append(f"- '{col}': valori mancanti o non numerici per {', '.join(bad)}")
        data[str(col).strip()] = values.to_numpy()

    if problems:
        raise InputError("Dati non validi:\n" + "\n".join(problems))
    return data


def load_players(path: str | Path) -> pd.DataFrame:
    return validate(read_table(path))


def load_players_bytes(content: bytes, filename: str) -> pd.DataFrame:
    return validate(read_table_bytes(content, filename))


def parse_presenti(spec: str) -> list[str]:
    """`spec` è un file (un nome per riga) oppure una lista separata da virgole."""
    p = Path(spec)
    if p.is_file():
        lines = p.read_text(encoding="utf-8").splitlines()
    else:
        lines = spec.split(",")
    return [s.strip() for s in lines if s.strip()]


def filter_presenti(players: pd.DataFrame, presenti: list[str]) -> pd.DataFrame:
    lookup = {n.casefold(): n for n in players.index}
    missing = [p for p in presenti if p.casefold() not in lookup]
    if missing:
        raise InputError(f"Giocatori presenti non trovati nel file: {', '.join(missing)}")
    selected = list(dict.fromkeys(lookup[p.casefold()] for p in presenti))
    return players.loc[selected]
