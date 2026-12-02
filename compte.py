"""
Le compte connecté à « Mes factures » : une adresse e-mail, retenue sur cet ordinateur.

- L'adresse est gardée hors du projet : %LOCALAPPDATA%\\Fenyx\\compte.json.
- Le code d'accès Google n'est jamais enregistré : il reste en mémoire tant que l'outil est ouvert.
- Chaque compte a son dossier sur le Bureau. Le premier garde « Factures », les suivants
  ont « Factures (leur adresse) » : les documents de deux personnes ne se mélangent pas.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from pathlib import Path

from tableau_de_bord import FICHIER_CACHE, ecrire_fichier_cache

FICHIER_COMPTE = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Fenyx" / "compte.json"

# Volontairement strict : l'adresse sert aussi à nommer un dossier
RE_ADRESSE = re.compile(r"[a-z0-9_](?:[a-z0-9._%+-]{0,62}[a-z0-9_+-])?@(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}")


def nettoyer_adresse(texte) -> str | None:
    """L'adresse en minuscules, ou None si elle n'est pas valable."""
    adresse = str(texte or "").strip().lower()
    return adresse if len(adresse) <= 120 and RE_ADRESSE.fullmatch(adresse) else None


def _adresse_dans(fichier: Path) -> str | None:
    try:
        return nettoyer_adresse(json.loads(fichier.read_text(encoding="utf-8"))["adresse"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Compte:
    def __init__(self, base: Path, fichier: Path = FICHIER_COMPTE, dossier_impose: bool = False,
                 preparer: Callable[[Path], object] | None = None):
        self.base = base                      # dossier du premier compte (Bureau\Factures)
        self.fichier = fichier
        self.dossier_impose = dossier_impose  # option --dossier : le même dossier pour tous les comptes
        self.preparer = preparer              # appelé à la connexion, avec le dossier du compte

    def lire(self) -> str | None:
        return _adresse_dans(self.fichier)

    def oublier(self) -> None:
        self.fichier.unlink(missing_ok=True)

    def proposition(self) -> str:
        """Adresse à préremplir : celle des factures déjà présentes sur cet ordinateur."""
        return _adresse_dans(self.base / FICHIER_CACHE) or ""

    def dossier(self, adresse: str) -> Path:
        if self.dossier_impose or _adresse_dans(self.base / FICHIER_CACHE) in (None, adresse):
            return self.base
        return self.base.with_name(f"{self.base.name} ({adresse})")

    def connecter(self, adresse: str) -> Path:
        """Retient l'adresse et prépare son dossier, qui est renvoyé."""
        dossier = self.dossier(adresse)
        dossier.mkdir(parents=True, exist_ok=True)
        if _adresse_dans(dossier / FICHIER_CACHE) is None:  # dossier neuf : il appartient désormais à ce compte
            ecrire_fichier_cache(dossier / FICHIER_CACHE, json.dumps({"adresse": adresse, "messages": {}}))
        if self.preparer:
            self.preparer(dossier)
        self.fichier.parent.mkdir(parents=True, exist_ok=True)
        self.fichier.write_text(json.dumps({"adresse": adresse}), encoding="utf-8")
        return dossier
