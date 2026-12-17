"""Usage des quotas des stagiaires (Codex, Antigravity), lu à la demande, sans tâche de fond."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

DUREE_CACHE = 60.0
_CACHE: dict[str, tuple[float, dict | None]] = {}

_NOMS_CODEX = (("primary", "5 h"), ("secondary", "7 j"))
_GROUPES_AGY = (("Gemini", "Gemini"), ("Claude and GPT", "Claude et GPT"))
_FENETRES_AGY = (("Five Hour", "5 h"), ("Weekly", "7 j"))
_POURCENT = re.compile(r"^(\d+(?:\.\d+)?)%$")


def _sessions_par_recence(sessions: Path) -> list[Path]:
    try:
        fichiers = list(sessions.glob("*/*/*/*.jsonl"))
        return sorted(fichiers, key=lambda f: f.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _dernier_releve(fichier: Path) -> tuple[str | None, dict] | None:
    try:
        lignes = fichier.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for ligne in reversed(lignes):
        if '"rate_limits"' not in ligne:
            continue
        try:
            evenement = json.loads(ligne)
            limites = evenement["payload"]["rate_limits"]
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(limites, dict):
            return evenement.get("timestamp"), limites
    return None


def lire_usage_codex(sessions: Path, maintenant: float) -> dict | None:
    """Dernier relevé de quotas écrit par Codex dans ses journaux de session."""
    for fichier in _sessions_par_recence(sessions)[:20]:
        releve = _dernier_releve(fichier)
        if releve is None:
            continue
        horodatage, limites = releve
        fenetres = []
        for cle, nom in _NOMS_CODEX:
            fenetre = limites.get(cle)
            if not isinstance(fenetre, dict):
                continue
            try:
                utilise = float(fenetre["used_percent"])
            except (KeyError, TypeError, ValueError):
                continue
            remise = fenetre.get("resets_at")
            reinitialisee = isinstance(remise, (int, float)) and remise <= maintenant
            fenetres.append({
                "nom": nom,
                "utilise": 0.0 if reinitialisee else utilise,
                "reinitialise_a": remise if isinstance(remise, (int, float)) else None,
                "reinitialisee": reinitialisee,
            })
        if fenetres:
            return {"releve": horodatage, "fenetres": fenetres}
    return None


def lire_usage_antigravity(executer: Callable[[], str]) -> dict | None:
    """Quotas d'Antigravity d'après `agy usage` (pourcentage restant converti en consommé)."""
    try:
        sortie = executer()
    except (OSError, subprocess.SubprocessError):
        return None
    groupes: dict[str, list[dict]] = {}
    for ligne in sortie.splitlines():
        champs = [champ.strip() for champ in ligne.split("\t")]
        if len(champs) < 3:
            continue
        groupe = next((nom for prefixe, nom in _GROUPES_AGY if champs[0].startswith(prefixe)), None)
        fenetre = next((nom for prefixe, nom in _FENETRES_AGY if champs[1].startswith(prefixe)), None)
        pourcent = _POURCENT.match(champs[2])
        if groupe is None or fenetre is None or pourcent is None:
            continue
        remise = champs[3] if len(champs) > 3 and champs[3] else None
        groupes.setdefault(groupe, []).append({
            "nom": fenetre,
            "utilise": round(100.0 - float(pourcent.group(1)), 1),
            "reinitialise_a": remise,
        })
    if not groupes:
        return None
    ordre = [nom for _, nom in _GROUPES_AGY if nom in groupes]
    return {
        "releve": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "groupes": [
            {"nom": nom, "fenetres": sorted(groupes[nom], key=lambda f: f["nom"] != "5 h")}
            for nom in ordre
        ],
    }


def _executer_agy() -> str:
    commande = os.environ.get("LABO_AGY") or str(Path.home() / ".gemini" / "bin" / "agy")
    resultat = subprocess.run(
        [commande, "usage"], capture_output=True, text=True, timeout=15, check=True
    )
    return resultat.stdout


def usage_stagiaires(
    sessions_codex: Path | None = None,
    executer_agy: Callable[[], str] = _executer_agy,
) -> dict:
    """Usage de Codex (relu à chaque appel) et d'Antigravity (mis en cache 60 s)."""
    maintenant = time.time()
    sessions = sessions_codex or Path.home() / ".codex" / "sessions"
    cache = _CACHE.get("antigravity")
    if cache is not None and maintenant - cache[0] < DUREE_CACHE:
        antigravity = cache[1]
    else:
        antigravity = lire_usage_antigravity(executer_agy)
        _CACHE["antigravity"] = (maintenant, antigravity)
    return {"codex": lire_usage_codex(sessions, maintenant), "antigravity": antigravity}
