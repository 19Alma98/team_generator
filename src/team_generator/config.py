from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .loader import InputError

NORMALIZZAZIONI = ("zscore", "minmax", "nessuna")


@dataclass
class Config:
    normalizzazione: str = "zscore"
    pesi: dict[str, float] = field(default_factory=dict)
    colonna_portiere: str | None = None
    bonus_uomo_in_piu: float = 0.2
    peso_equilibrio_qualita: float = 0.5
    tentativi: int = 200

    def validate(self, qualita: list[str]) -> None:
        if self.normalizzazione not in NORMALIZZAZIONI:
            raise InputError(
                f"normalizzazione deve essere una tra {', '.join(NORMALIZZAZIONI)}"
            )
        unknown = [q for q in self.pesi if q not in qualita]
        if unknown:
            raise InputError(
                f"Pesi per qualità inesistenti: {', '.join(unknown)} "
                f"(colonne disponibili: {', '.join(qualita)})"
            )
        if any(w < 0 for w in self.pesi.values()):
            raise InputError("I pesi non possono essere negativi.")
        if sum(self.weight(q) for q in qualita) <= 0:
            raise InputError("Almeno una qualità deve avere peso maggiore di zero.")
        if self.colonna_portiere is not None and self.colonna_portiere not in qualita:
            raise InputError(f"colonna_portiere '{self.colonna_portiere}' non trovata.")
        if self.tentativi < 1:
            raise InputError("tentativi deve essere almeno 1.")

    def weight(self, qualita: str) -> float:
        return float(self.pesi.get(qualita, 1.0))


def load_config(path: str | Path | None) -> Config:
    if path is None:
        return Config()
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    known = set(Config.__dataclass_fields__)
    unknown = set(data) - known
    if unknown:
        raise InputError(f"Chiavi sconosciute nel config: {', '.join(sorted(unknown))}")
    data["pesi"] = {str(k): float(v) for k, v in (data.get("pesi") or {}).items()}
    return Config(**data)
