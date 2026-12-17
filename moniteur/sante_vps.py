"""Santé du VPS pour la Vigie : relevé lu par SSH à la demande (cache 60 s), voyants calculés ici."""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Callable

DUREE_CACHE = 60.0
_CACHE: dict[str, tuple[float, dict]] = {}
SERVICES = ("ssh", "docker", "fail2ban", "ufw")


def _executer_ssh() -> str:
    hote = os.environ.get("LABO_VPS_HOTE", "vps")
    resultat = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", hote, "/usr/local/bin/sante-vps"],
        capture_output=True, text=True, timeout=40, check=True,
    )
    return resultat.stdout


def evaluer(r: dict) -> tuple[str, list[dict]]:
    """Renvoie l'état global (vert, orange, rouge) et la liste des alertes."""
    alertes: list[dict] = []

    def alerte(niveau: str, texte: str) -> None:
        alertes.append({"niveau": niveau, "texte": texte})

    disque = r.get("disque") or {}
    pct = float(disque.get("utilise_pct") or 0)
    if pct >= 90:
        alerte("rouge", f"disque plein à {pct:.0f} %")
    elif pct >= 70:
        alerte("orange", f"disque rempli à {pct:.0f} %")
    if float(disque.get("inodes_pct") or 0) >= 90:
        alerte("rouge", f"inodes épuisés à {float(disque['inodes_pct']):.0f} %")
    memoire = r.get("memoire") or {}
    total = memoire.get("total_mo") or 0
    if total:
        utilise = 100 * (1 - (memoire.get("disponible_mo") or 0) / total)
        if utilise >= 90:
            alerte("rouge", f"mémoire utilisée à {utilise:.0f} %")
        elif utilise >= 80:
            alerte("orange", f"mémoire utilisée à {utilise:.0f} %")
    charge = (r.get("charge") or [0])[0]
    coeurs = r.get("coeurs") or 1
    if charge > coeurs:
        alerte("rouge", f"charge {charge} pour {coeurs} cœurs")
    elif charge > 0.7 * coeurs:
        alerte("orange", f"charge {charge} pour {coeurs} cœurs")
    for service in SERVICES:
        etat = (r.get("services") or {}).get(service)
        if etat != "active":
            alerte("rouge", f"service {service} : {etat or 'inconnu'}")
    for unite in r.get("unites_en_echec") or []:
        alerte("rouge", f"unité en échec : {unite}")
    if r.get("redemarrage_requis"):
        paquets = ", ".join(r.get("paquets_redemarrage") or []) or "mise à jour"
        alerte("orange", f"redémarrage requis ({paquets})")
    securite = (r.get("maj") or {}).get("securite") or 0
    if securite:
        alerte("orange", f"{securite} mise(s) à jour de sécurité en attente")
    enclume = r.get("enclume") or {}
    if not enclume.get("gvisor") or not enclume.get("pare_feu"):
        alerte("rouge", "Enclume non conforme (gVisor ou pare-feu)")
    niveaux = {a["niveau"] for a in alertes}
    etat_global = "rouge" if "rouge" in niveaux else "orange" if "orange" in niveaux else "vert"
    return etat_global, alertes


def releve_vps(executer: Callable[[], str] = _executer_ssh) -> dict:
    maintenant = time.time()
    cache = _CACHE.get("vps")
    if cache is not None and maintenant - cache[0] < DUREE_CACHE:
        return cache[1]
    try:
        brut = json.loads(executer())
        if not isinstance(brut, dict):
            raise ValueError("relevé invalide")
        etat, alertes = evaluer(brut)
        resultat = {"joignable": True, "etat": etat, "alertes": alertes, **brut}
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        resultat = {"joignable": False, "etat": "rouge",
                    "alertes": [{"niveau": "rouge", "texte": f"VPS injoignable ({type(exc).__name__})"}]}
    resultat["releve"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(maintenant))
    _CACHE["vps"] = (maintenant, resultat)
    return resultat
