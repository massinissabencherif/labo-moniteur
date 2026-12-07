"""Journal des agents : un fichier JSONL par jour dans <dossier>/journal/AAAA-MM-JJ.jsonl."""

from __future__ import annotations

import fcntl
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from moniteur.config import Config
from moniteur.masquage import masquer, masquer_detail

AGENTS = ("claude", "codex", "antigravity")
TYPES = ("statut", "action", "lecture", "message", "erreur", "delegation")
STATUTS = ("actif", "attente", "inactif")

_CURSEUR = re.compile(r"^(\d{4}-\d{2}-\d{2}):(\d+)$")


def nouvel_evenement(
    agent: str,
    type: str,
    resume: str,
    *,
    detail: str | None = None,
    projet: str | None = None,
    session: str | None = None,
    statut: str | None = None,
) -> dict:
    """Construit un événement validé, horodaté à l'heure locale."""
    if agent not in AGENTS:
        raise ValueError(f"agent inconnu : {agent!r}")
    if type not in TYPES:
        raise ValueError(f"type inconnu : {type!r}")
    if statut is not None and (type != "statut" or statut not in STATUTS):
        raise ValueError(f"statut invalide : {statut!r} pour le type {type!r}")
    if type == "statut" and statut is None:
        raise ValueError("un événement de type statut doit préciser le statut")
    return {
        "v": 1,
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
        "agent": agent,
        "session": session,
        "projet": projet,
        "type": type,
        "resume": resume,
        "detail": detail,
        "statut": statut,
    }


def dossier_journal(cfg: Config) -> Path:
    return cfg.dossier / "journal"


def fichier_du_jour(jour: str, cfg: Config) -> Path:
    return dossier_journal(cfg) / f"{jour}.jsonl"


def ecrire(evt: dict, cfg: Config) -> None:
    """Masque puis ajoute l'événement au fichier de son jour, sous verrou exclusif."""
    propre = dict(evt)
    propre["resume"] = masquer(str(propre.get("resume", "")))
    propre["detail"] = masquer_detail(propre.get("detail"))
    ligne = (json.dumps(propre, ensure_ascii=False) + "\n").encode("utf-8")
    chemin = fichier_du_jour(str(propre["ts"])[:10], cfg)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.open("ab") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.write(ligne)
            f.flush()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _jours_disponibles(cfg: Config) -> list[str]:
    dossier = dossier_journal(cfg)
    if not dossier.is_dir():
        return []
    jours = []
    for chemin in dossier.glob("*.jsonl"):
        try:
            date.fromisoformat(chemin.stem)
        except ValueError:
            continue
        jours.append(chemin.stem)
    return sorted(jours)


def _lignes_completes(chemin: Path, debut: int) -> tuple[list[dict], int]:
    """Événements des lignes complètes à partir de l'octet `debut`, et l'octet qui suit la dernière."""
    with chemin.open("rb") as f:
        f.seek(debut)
        donnees = f.read()
    coupure = donnees.rfind(b"\n")
    if coupure < 0:
        return [], debut
    evenements = []
    for brute in donnees[:coupure].split(b"\n"):
        try:
            evt = json.loads(brute)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(evt, dict):
            evenements.append(evt)
    return evenements, debut + coupure + 1


def _analyser_curseur(curseur: str) -> tuple[str, int]:
    trouve = _CURSEUR.match(curseur)
    if not trouve:
        raise ValueError(f"curseur invalide : {curseur!r}")
    jour, octet = trouve.group(1), int(trouve.group(2))
    try:
        date.fromisoformat(jour)
    except ValueError as exc:
        raise ValueError(f"curseur invalide : {curseur!r}") from exc
    return jour, octet


def lire_depuis(curseur: str | None, cfg: Config, limite: int = 200) -> tuple[list[dict], str]:
    """Nouveaux événements depuis le curseur, ou les `limite` derniers si curseur est None."""
    jours = _jours_disponibles(cfg)

    if curseur is None:
        if not jours:
            return [], f"{date.today().isoformat()}:0"
        collectes: list[dict] = []
        fin_plus_recent = 0
        for jour in reversed(jours):
            evenements, fin = _lignes_completes(fichier_du_jour(jour, cfg), 0)
            if jour == jours[-1]:
                fin_plus_recent = fin
            collectes = evenements + collectes
            if len(collectes) >= limite:
                break
        return collectes[-limite:] if limite > 0 else [], f"{jours[-1]}:{fin_plus_recent}"

    jour_curseur, octet = _analyser_curseur(curseur)
    resultat: list[dict] = []
    nouveau = curseur
    for jour in jours:
        if jour < jour_curseur:
            continue
        debut = octet if jour == jour_curseur else 0
        chemin = fichier_du_jour(jour, cfg)
        debut = min(debut, chemin.stat().st_size)
        evenements, fin = _lignes_completes(chemin, debut)
        resultat.extend(evenements)
        nouveau = f"{jour}:{fin}"
    return resultat, nouveau


def _evenements_des_jours(cfg: Config, jours: list[str]) -> list[dict]:
    evenements: list[dict] = []
    for jour in jours:
        chemin = fichier_du_jour(jour, cfg)
        if chemin.is_file():
            evenements.extend(_lignes_completes(chemin, 0)[0])
    return evenements


def etat_agents(cfg: Config) -> dict[str, dict]:
    """État de chaque agent d'après les journaux d'hier et d'aujourd'hui."""
    aujourd_hui = date.today()
    jours = [(aujourd_hui - timedelta(days=1)).isoformat(), aujourd_hui.isoformat()]
    etat = {a: {"statut": "inactif", "depuis": None, "derniere_action": None, "ts_derniere": None} for a in AGENTS}
    for evt in _evenements_des_jours(cfg, jours):
        agent = evt.get("agent")
        if agent not in etat:
            continue
        if evt.get("type") == "statut" and evt.get("statut") in STATUTS:
            etat[agent]["statut"] = evt["statut"]
            etat[agent]["depuis"] = evt.get("ts")
        elif evt.get("type") in TYPES:
            etat[agent]["derniere_action"] = evt.get("resume")
        etat[agent]["ts_derniere"] = evt.get("ts")
    return etat


def actions_du_jour(cfg: Config) -> int:
    """Nombre d'événements « action » et « erreur » du jour."""
    evenements = _evenements_des_jours(cfg, [date.today().isoformat()])
    return sum(1 for e in evenements if e.get("type") in ("action", "erreur"))
