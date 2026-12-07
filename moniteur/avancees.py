"""Derniers commits du labo et progression du projet courant."""

from __future__ import annotations

import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Iterable

from moniteur.config import Config


_ETAPE = re.compile(r"^(\d+)\. \[([ xX])\] (.+)$")


def derniers_commits(depots: Iterable[Path], n: int = 10) -> list[dict]:
    """Renvoie les `n` commits les plus récents de l'ensemble des dépôts."""
    if n <= 0:
        return []

    commits = []
    for depot in depots:
        chemin = Path(depot).expanduser()
        try:
            resultat = subprocess.run(
                ["git", "log", "-n", str(n), "--format=%cI%x09%s"],
                cwd=chemin,
                check=False,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError:
            continue
        if resultat.returncode != 0:
            continue

        for ligne in resultat.stdout.splitlines():
            try:
                date, sujet = ligne.split("\t", 1)
                instant = datetime.fromisoformat(date)
            except (ValueError, TypeError):
                continue
            commits.append(
                {
                    "depot": chemin.name,
                    "sujet": sujet,
                    "date": date,
                    "_instant": instant,
                }
            )

    commits.sort(key=lambda commit: commit["_instant"], reverse=True)
    return [
        {cle: valeur for cle, valeur in commit.items() if cle != "_instant"}
        for commit in commits[:n]
    ]


def progression(fiche: Path) -> dict:
    """Calcule l'avancement des étapes numérotées d'une fiche projet."""
    resultat = {
        "nom": fiche.stem,
        "faites": 0,
        "total": 0,
        "prochaine": None,
    }
    try:
        lignes = fiche.read_text(encoding="utf-8").splitlines()
    except OSError:
        return resultat

    dans_etapes = False
    for ligne in lignes:
        if not dans_etapes:
            if ligne.strip() == "## Étapes":
                dans_etapes = True
            continue
        if ligne.startswith("## "):
            break

        correspondance = _ETAPE.fullmatch(ligne)
        if correspondance is None:
            continue
        resultat["total"] += 1
        if correspondance.group(2).lower() == "x":
            resultat["faites"] += 1
        elif resultat["prochaine"] is None:
            resultat["prochaine"] = correspondance.group(3).strip()

    return resultat


def avancees(cfg: Config) -> dict:
    """Rassemble les derniers commits et la progression du projet courant."""
    depots = []
    deja_vus = set()
    for depot in (cfg.hub, *cfg.racines):
        try:
            chemin_resolu = depot.expanduser().resolve()
        except OSError:
            continue
        if chemin_resolu in deja_vus:
            continue
        deja_vus.add(chemin_resolu)
        depots.append(chemin_resolu)

    fiche = cfg.hub / "projets" / f"{cfg.projet_courant}.md"
    return {
        "commits": derniers_commits(depots),
        "projet": progression(fiche),
    }
