"""Hook Claude Code : traduit chaque événement de hook en événements du journal.

Règle absolue : ne jamais gêner Claude. Le script sort toujours avec le code 0 et n'écrit rien
sur la sortie standard (sur UserPromptSubmit, ce texte serait injecté dans le contexte de Claude).
"""

from __future__ import annotations

import json
import sys
import traceback
from datetime import datetime
from pathlib import Path, PurePath

from moniteur.config import Config, charger_config, projet_de
from moniteur.journal import ecrire, nouvel_evenement

_MODIFICATIONS = {"Edit": "Modifie", "MultiEdit": "Modifie", "NotebookEdit": "Modifie", "Write": "Écrit"}


def _nom(chemin: str | None) -> str:
    return PurePath(chemin).name if chemin else "?"


def _resume_et_detail_outil(outil: str, entree: dict) -> tuple[str, str, str | None]:
    """(type, résumé, détail) de l'action qu'un outil a effectuée."""
    if outil == "Bash":
        return "action", entree.get("description") or "Lance une commande", entree.get("command")
    if outil in _MODIFICATIONS:
        chemin = entree.get("file_path") or entree.get("notebook_path")
        return "action", f"{_MODIFICATIONS[outil]} {_nom(chemin)}", chemin
    if outil == "Read":
        chemin = entree.get("file_path")
        return "lecture", f"Lit {_nom(chemin)}", chemin
    if outil in ("Grep", "Glob"):
        motif = entree.get("pattern", "")
        return "lecture", f"Cherche « {motif} »", entree.get("path")
    if outil == "LS":
        chemin = entree.get("path")
        return "lecture", f"Liste {_nom(chemin)}", chemin
    return "action", f"Utilise {outil}", None


def evenements_depuis_hook(payload: dict, cfg: Config) -> list[dict]:
    """Événements du journal correspondant à un appel de hook (liste vide si rien à journaliser)."""
    cwd = payload.get("cwd")
    projet = projet_de(Path(cwd), cfg) if cwd else None
    if projet is None:
        return []
    commun = {"projet": projet, "session": payload.get("session_id")}
    evenement = payload.get("hook_event_name")

    if evenement == "UserPromptSubmit":
        prompt = str(payload.get("prompt") or "")
        return [
            nouvel_evenement("claude", "statut", "Au travail", statut="actif", **commun),
            nouvel_evenement("claude", "message", "Nouvelle demande", detail=prompt[:200], **commun),
        ]
    if evenement == "Stop":
        return [nouvel_evenement("claude", "statut", "En attente", statut="attente", **commun)]
    if evenement == "SessionEnd":
        return [nouvel_evenement("claude", "statut", "Session terminée", statut="inactif", **commun)]
    if evenement == "SubagentStop":
        return [nouvel_evenement("claude", "message", "Sous-agent terminé", detail=payload.get("agent_type"), **commun)]
    if evenement in ("PostToolUse", "PostToolUseFailure"):
        outil = str(payload.get("tool_name") or "?")
        entree = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
        type_, resume, detail = _resume_et_detail_outil(outil, entree)
        if evenement == "PostToolUse":
            return [nouvel_evenement("claude", type_, resume, detail=detail, **commun)]
        erreur = str(payload.get("error") or "").splitlines()
        premiere = erreur[0] if erreur else "Échec"
        detail_erreur = f"{premiere}\n{detail}" if detail else premiere
        return [nouvel_evenement("claude", "erreur", f"✖ {resume}", detail=detail_erreur, **commun)]
    return []


def _noter_erreur(exc: BaseException) -> None:
    try:
        dossier = charger_config().dossier
    except Exception:
        dossier = Path.home() / ".labo-ia"
    try:
        dossier.mkdir(parents=True, exist_ok=True)
        with (dossier / "hook-erreurs.log").open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {exc!r}\n")
            f.write("".join(traceback.format_exception(exc)))
    except Exception:
        pass


def main() -> int:
    try:
        brut = sys.stdin.read()
        if not brut.strip():
            return 0
        payload = json.loads(brut)
        if not isinstance(payload, dict):
            return 0
        cfg = charger_config()
        for evt in evenements_depuis_hook(payload, cfg):
            ecrire(evt, cfg)
    except json.JSONDecodeError:
        return 0
    except BaseException as exc:  # noqa: BLE001 — le hook ne doit jamais échouer
        _noter_erreur(exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
