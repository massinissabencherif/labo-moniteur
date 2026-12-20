"""ia-delegue : Claude confie une tâche à Codex ou Antigravity, dans un espace isolé, avec trace et relais.

Usage :
  ia-delegue codex|antigravity --chantier <nom> --titre <titre> --consigne <fichier.md>
             [--repo <chemin> [--lecture] [--depuis <branche>]] [--recherche]
             [--effort low|medium|high|xhigh] [--delai 30m]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from moniteur.agents import commande_agy, commande_codex, env_agent, preambule, python_du_depot
from moniteur.config import Config, charger_config
from moniteur.espace import (
    Espace,
    copier_equipe,
    finaliser,
    lire_a_transmettre,
    main_intact,
    nettoyer,
    preparer_espace,
    retirer_branche_vide,
)
from moniteur.journal import ecrire, nouvel_evenement
from moniteur.masquage import masquer
from moniteur.traducteurs import Contexte, TraducteurAgy, TraducteurCodex

AGENTS_DELEGUES = ("codex", "antigravity")
NOMS = {"claude": "Claude", "codex": "Codex", "antigravity": "Antigravity"}
EFFORTS = ("low", "medium", "high", "xhigh")
MODES_LISIBLES = {"developpement": "développement", "relecture": "relecture", "recherche": "recherche"}
_DELAI = re.compile(r"^(\d+)([smh])$")
_BRANCHE_IA = re.compile(r"^ia/(codex|antigravity)/")
_MODELE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,62}$")


class ArretDemande(Exception):
    """La délégation a reçu SIGTERM ou SIGHUP : elle s'arrête proprement (rapport d'échec, session fermée)."""


def _signal_arret(signum, _frame) -> None:
    raise ArretDemande(signal.Signals(signum).name)


@dataclass
class Resultat:
    ok: bool
    rapport: Path
    branche: str | None


def analyser_delai(texte: str) -> int:
    """« 30m », « 90s », « 1h » → secondes."""
    trouve = _DELAI.match(texte.strip())
    if not trouve:
        raise ValueError(f"délai invalide : {texte!r} (exemples : 90s, 30m, 1h)")
    return int(trouve.group(1)) * {"s": 1, "m": 60, "h": 3600}[trouve.group(2)]


def _slug(titre: str) -> str:
    ascii_ = unicodedata.normalize("NFKD", titre).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-") or "tache"


def _refuser(message: str) -> None:
    print(f"ia-delegue : {message}", file=sys.stderr)
    raise SystemExit(2)


_CHANTIER = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def _valider(agent: str, depot: Path | None, lecture: bool, recherche: bool, depuis: str | None,
             chantier: str = "valide") -> str:
    if not _CHANTIER.match(chantier):
        _refuser(f"nom de chantier invalide {chantier!r} (minuscules, chiffres et tirets)")
    if agent not in AGENTS_DELEGUES:
        _refuser(f"agent inconnu {agent!r} (codex ou antigravity)")
    if (depot is None) == (not recherche):
        _refuser("choisir exactement un mode : --repo <chemin> [--lecture], ou --recherche")
    if recherche and (lecture or depuis):
        _refuser("--lecture et --depuis exigent --repo")
    if recherche:
        return "recherche"
    return "relecture" if lecture else "developpement"


def _dossier_delegation(cfg: Config, chantier: str, agent: str, slug: str) -> Path:
    base = cfg.hub / "delegations" / chantier
    nom = f"{datetime.now():%Y-%m-%d-%H%M}-{agent}-{slug}"
    dossier, n = base / nom, 1
    while dossier.exists():
        n += 1
        dossier = base / f"{nom}-{n}"
    dossier.mkdir(parents=True)
    return dossier


def _lancer(commande: list[str], cwd: Path, traducteur, ctx_ecrire, delai_s: int, stderr_fichier,
            silence_s: int = 900) -> tuple[int, bool, bool]:
    """Lance l'agent, traduit sa sortie au fil de l'eau.

    Renvoie (code de retour, délai dépassé, agent muet depuis `silence_s` secondes).
    """
    processus = subprocess.Popen(
        commande, cwd=cwd, env=env_agent(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=stderr_fichier, text=True, encoding="utf-8", errors="replace", start_new_session=True,
    )
    depasse, muet, fini = threading.Event(), threading.Event(), threading.Event()
    derniere = [time.monotonic()]

    def tuer() -> None:
        try:
            os.killpg(processus.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def delai_ecoule() -> None:
        depasse.set()
        tuer()

    def guetter_silence() -> None:
        # Un agent sans aucune sortie depuis `silence_s` est considéré comme figé (ex. Mac en veille).
        while not fini.wait(min(5.0, max(silence_s / 4, 0.2))):
            if time.monotonic() - derniere[0] > silence_s:
                muet.set()
                tuer()
                return

    minuteur = threading.Timer(delai_s, delai_ecoule)
    minuteur.start()
    guetteur = threading.Thread(target=guetter_silence, daemon=True)
    guetteur.start()
    try:
        for ligne in processus.stdout:
            derniere[0] = time.monotonic()
            try:
                donnees = json.loads(ligne)
            except json.JSONDecodeError:
                continue
            if isinstance(donnees, dict):
                for evt in traducteur.traduire(donnees):
                    ctx_ecrire(evt)
        code = processus.wait()
    except BaseException:
        # Toute erreur pendant la lecture : l'agent ne doit pas continuer seul en arrière-plan.
        try:
            os.killpg(processus.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        processus.wait()
        raise
    finally:
        minuteur.cancel()
        fini.set()
    return code, depasse.is_set(), muet.is_set() and not depasse.is_set()


def _ajouter_notes(chantier_dossier: Path, agent: str, titre: str, texte: str) -> None:
    notes = chantier_dossier / "notes-equipe.md"
    entete = "" if notes.exists() else "# Notes de l'équipe\n"
    with notes.open("a", encoding="utf-8") as f:
        f.write(f"{entete}\n## {datetime.now():%Y-%m-%d %H:%M} — {NOMS[agent]} ({titre})\n\n{masquer(texte.strip())}\n")


def _ecrire_rapport(chemin: Path, champs: dict[str, str], compte_rendu: str, stat: str, annexes: list[str]) -> None:
    lignes = [f"# Rapport de délégation — {champs['Titre']}", "", "| | |", "| --- | --- |"]
    lignes += [f"| {cle} | {valeur} |" for cle, valeur in champs.items()]
    lignes += ["", "## Compte rendu", "", compte_rendu.strip() or "(aucun message de l'agent)", ""]
    if stat:
        lignes += ["## Fichiers modifiés", "", "```", stat, "```", ""]
    lignes += annexes
    chemin.write_text(masquer("\n".join(lignes)) + "\n", encoding="utf-8")


def deleguer(
    agent: str,
    chantier: str,
    titre: str,
    consigne: Path,
    *,
    depot: Path | None,
    lecture: bool,
    recherche: bool,
    depuis: str | None,
    effort: str = "high",
    delai_s: int = 1800,
    cfg: Config,
    modele: str | None = None,
    silence_s: int = 900,
) -> Resultat:
    mode = _valider(agent, depot, lecture, recherche, depuis, chantier)
    texte_consigne = Path(consigne).read_text(encoding="utf-8")
    slug = _slug(titre)
    dossier = _dossier_delegation(cfg, chantier, agent, slug)
    (dossier / "consigne.md").write_text(masquer(texte_consigne), encoding="utf-8")
    chantier_dossier = cfg.hub / "delegations" / chantier

    espace: Espace = preparer_espace(mode, agent, slug, cfg, depot, depuis)
    copier_equipe(espace, chantier_dossier)

    projet = Path(depot).resolve().name if depot else None
    ctx = Contexte(agent=agent, session=dossier.name, projet=projet)
    def journaliser(evt: dict) -> None:
        """Le journal sert au suivi : son indisponibilité ne doit jamais interrompre une délégation."""
        try:
            ecrire(evt, cfg)
        except Exception:  # noqa: BLE001
            pass

    source = NOMS[_BRANCHE_IA.match(depuis).group(1)] if depuis and _BRANCHE_IA.match(depuis) else "Claude"
    journaliser(nouvel_evenement(agent, "delegation", f"{source} → {NOMS[agent]} : {titre}",
                                 detail=f"mode {MODES_LISIBLES[mode]}, chantier {chantier}",
                                 projet=projet, session=dossier.name))
    journaliser(nouvel_evenement(agent, "statut", f"Délégation : {titre}", statut="actif",
                                 projet=projet, session=dossier.name))

    traducteur = TraducteurCodex(ctx) if agent == "codex" else TraducteurAgy(ctx)
    debut = time.monotonic()
    temporaire = cfg.dossier / "tmp"
    temporaire.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w+", dir=temporaire, suffix=".stderr", delete=False) as err, \
            tempfile.NamedTemporaryFile("w+", dir=temporaire, suffix=".reponse", delete=False) as rep:
        chemin_err, chemin_rep = Path(err.name), Path(rep.name)
        prompt = preambule(agent, mode, python_du_depot(depot)) + masquer(texte_consigne)
        if agent == "codex":
            commande = [*commande_codex(espace, effort, chemin_rep), prompt]
        else:
            commande = [*commande_agy(espace, effort, delai_s, modele), prompt]
        raison = None
        anciens = {}
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGTERM, signal.SIGHUP):
                anciens[sig] = signal.signal(sig, _signal_arret)
        try:
            code, depasse, muet = _lancer(commande, espace.dossier, traducteur, journaliser, delai_s, err, silence_s)
        except ArretDemande as exc:
            code, depasse, muet = -1, False, False
            raison = f"arrêtée ({exc})"
        except OSError as exc:
            code, depasse, muet = -1, False, False
            err.write(f"lancement impossible : {exc}\n")
        except Exception as exc:  # noqa: BLE001 — toujours finir par un rapport et un statut
            code, depasse, muet = -1, False, False
            raison = f"erreur interne : {exc!r}"
        finally:
            for sig, ancien in anciens.items():
                signal.signal(sig, ancien)
    duree = round(time.monotonic() - debut)

    if raison is None and depasse:
        raison = f"délai dépassé ({delai_s} s)"
    elif raison is None and muet:
        raison = f"agent sans nouvelles depuis {silence_s} s (figé), arrêté"
    elif raison is None and code != 0:
        raison = f"l'agent s'est terminé avec le code {code}"

    compte_rendu = traducteur.dernier_message
    if not compte_rendu and chemin_rep.exists():
        compte_rendu = chemin_rep.read_text(encoding="utf-8", errors="replace")
    # Un code 0 ne suffit pas : Antigravity sort avec 0 et sans réponse quand il annule sa session.
    if raison is None and traducteur.refus:
        raison = "commande refusée (hors liste blanche) : " + " ; ".join(traducteur.refus)
    elif raison is None and not compte_rendu.strip():
        raison = "l'agent n'a rendu aucun compte rendu"

    stat, vide = "", False
    if raison is None:
        try:
            stat = finaliser(espace)
            vide = not stat and retirer_branche_vide(espace)
        except subprocess.CalledProcessError as exc:
            raison = f"rapatriement impossible : {exc.stderr or exc}"
        except Exception as exc:  # noqa: BLE001
            raison = f"erreur interne au rapatriement : {exc!r}"
    if not main_intact(espace):
        raison = "main a été modifié pendant la délégation"
        journaliser(nouvel_evenement(agent, "erreur", "✖ main a été modifié pendant la délégation",
                                     projet=projet, session=dossier.name))

    a_transmettre = lire_a_transmettre(espace)
    if a_transmettre and a_transmettre.strip():
        _ajouter_notes(chantier_dossier, agent, titre, a_transmettre)

    annexes = []
    if raison:
        erreurs = chemin_err.read_text(encoding="utf-8", errors="replace")[-3000:].strip()
        if erreurs:
            annexes += ["## Erreurs de l'agent", "", "```", erreurs, "```", ""]
        if espace.mode != "recherche" or espace.dossier.exists():
            annexes += ["## Espace conservé", "", f"`{espace.dossier}`", ""]
    ok = raison is None
    branche = espace.branche if ok and mode == "developpement" and not vide else None
    rapport = dossier / "rapport.md"
    _ecrire_rapport(rapport, {
        "Titre": titre,
        "Agent": NOMS[agent],
        "Mode": MODES_LISIBLES[mode],
        "Chantier": chantier,
        "Branche": branche or ("— (aucun changement)" if vide else "—"),
        "Durée": f"{duree} s",
        "Jetons": str(traducteur.jetons),
        "Résultat": "succès" if ok else f"échec : {raison}",
    }, compte_rendu, stat, annexes)

    # Résultat lisible par une machine (l'Atelier), à côté du rapport Markdown destiné aux humains.
    (dossier / "resultat.json").write_text(json.dumps({
        "ok": ok, "raison": raison, "agent": agent, "mode": mode, "chantier": chantier, "titre": titre,
        "branche": branche, "duree_s": duree, "jetons": traducteur.jetons, "rapport": rapport.name,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    journaliser(nouvel_evenement(agent, "delegation" if ok else "erreur",
                                 f"Fin : {titre} ({'succès' if ok else 'échec'})",
                                 detail=str(rapport) if ok else f"{raison}\n{rapport}", projet=projet,
                                 session=dossier.name))
    journaliser(nouvel_evenement(agent, "statut", "Délégation terminée", statut="inactif",
                                 projet=projet, session=dossier.name))
    for chemin in (chemin_err, chemin_rep):
        chemin.unlink(missing_ok=True)
    if ok:
        nettoyer(espace)
    return Resultat(ok=ok, rapport=rapport, branche=branche)


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(prog="ia-delegue", description="Délègue une tâche à Codex ou Antigravity.")
    parseur.add_argument("agent")
    parseur.add_argument("--chantier", required=True)
    parseur.add_argument("--titre", required=True)
    parseur.add_argument("--consigne", required=True, type=Path)
    parseur.add_argument("--repo", type=Path)
    parseur.add_argument("--lecture", action="store_true")
    parseur.add_argument("--recherche", action="store_true")
    parseur.add_argument("--depuis")
    parseur.add_argument("--effort", choices=EFFORTS, default="high")
    parseur.add_argument("--delai", default="30m")
    parseur.add_argument("--modele", help="Antigravity seulement : modèle à utiliser (voir `agy models`)")
    parseur.add_argument("--silence", default="15m", help="arrêter un agent muet depuis cette durée (ex. 15m)")
    args = parseur.parse_args(argv)
    if args.modele is not None and (args.agent != "antigravity" or not _MODELE.match(args.modele)):
        _refuser("--modele : réservé à antigravity, nom de modèle tel que donné par `agy models`")

    _valider(args.agent, args.repo, args.lecture, args.recherche, args.depuis, args.chantier)
    try:
        delai_s = analyser_delai(args.delai)
        silence_s = analyser_delai(args.silence)
        if silence_s <= 0:
            raise ValueError("--silence doit être positif")
    except ValueError as exc:
        _refuser(str(exc))
    resultat = deleguer(
        args.agent, args.chantier, args.titre, args.consigne, depot=args.repo, lecture=args.lecture,
        recherche=args.recherche, depuis=args.depuis, effort=args.effort, delai_s=delai_s, cfg=charger_config(),
        modele=args.modele, silence_s=silence_s,
    )
    print(f"{'Succès' if resultat.ok else 'Échec'} — rapport : {resultat.rapport}")
    if resultat.branche:
        print(f"Branche à relire : {resultat.branche}")
    return 0 if resultat.ok else 1


if __name__ == "__main__":
    sys.exit(main())
