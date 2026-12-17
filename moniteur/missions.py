"""Missions déléguées en cours et récemment terminées, reconstituées depuis le journal."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from moniteur.config import Config
from moniteur.journal import _evenements_des_jours

_DEBUT = re.compile(r"^Claude → [^:]+ : (?P<titre>.+)$")
_FIN = re.compile(r"^Fin : (?P<titre>.+) \((?P<resultat>[^()]+)\)$")
_MODE = re.compile(r"mode (?P<mode>[^,]+)")
_CHANTIER = re.compile(r"chantier (?P<chantier>\S+)")
_ACTIVITES = ("action", "lecture", "message", "erreur")
MAX_TERMINEES = 5


def _instant(valeur: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(valeur))
    except ValueError:
        return None


def missions(cfg: Config, maintenant: datetime | None = None) -> dict:
    """Missions d'hier et d'aujourd'hui : en cours (sans fin) et 5 dernières terminées."""
    maintenant = maintenant or datetime.now().astimezone()
    jour = maintenant.date()
    jours = [(jour - timedelta(days=1)).isoformat(), jour.isoformat()]
    suivies: dict[str, dict] = {}
    for evt in _evenements_des_jours(cfg, jours):
        session = evt.get("session")
        if not isinstance(session, str):
            continue
        resume = str(evt.get("resume") or "")
        if evt.get("type") == "delegation":
            debut = _DEBUT.match(resume)
            fin = _FIN.match(resume)
            if debut:
                detail = str(evt.get("detail") or "")
                mode = _MODE.search(detail)
                chantier = _CHANTIER.search(detail)
                suivies[session] = {
                    "session": session,
                    "agent": evt.get("agent"),
                    "titre": debut.group("titre"),
                    "mode": mode.group("mode").strip() if mode else None,
                    "chantier": chantier.group("chantier") if chantier else None,
                    "debut": evt.get("ts"),
                    "fin": None,
                    "resultat": None,
                    "actions": 0,
                    "derniere_action": None,
                    "derniere_ts": None,
                }
            elif fin and session in suivies:
                suivies[session]["fin"] = evt.get("ts")
                suivies[session]["resultat"] = fin.group("resultat")
        elif evt.get("type") in _ACTIVITES and session in suivies:
            mission = suivies[session]
            mission["actions"] += 1
            mission["derniere_action"] = resume
            mission["derniere_ts"] = evt.get("ts")

    en_cours, terminees = [], []
    for mission in suivies.values():
        debut = _instant(mission["debut"])
        fin = _instant(mission["fin"]) if mission["fin"] else None
        reference = fin or maintenant
        mission["duree_s"] = int((reference - debut).total_seconds()) if debut else None
        (terminees if fin else en_cours).append(mission)
    en_cours.sort(key=lambda m: str(m["debut"]))
    terminees.sort(key=lambda m: str(m["fin"]), reverse=True)
    return {"en_cours": en_cours, "terminees": terminees[:MAX_TERMINEES]}
