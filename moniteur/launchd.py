"""Démarrage automatique du moniteur à l'ouverture de session macOS (agent launchd)."""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

ETIQUETTE = "fr.labo-ia.moniteur"


def chemin_plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{ETIQUETTE}.plist"


def contenu_plist(python: Path, depot: Path, journal: Path) -> bytes:
    return plistlib.dumps({
        "Label": ETIQUETTE,
        "ProgramArguments": [str(python), "-m", "moniteur.serveur", "serve"],
        "EnvironmentVariables": {"PYTHONPATH": str(depot)},
        "WorkingDirectory": str(depot),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(journal),
        "StandardErrorPath": str(journal),
    })


def _domaine() -> str:
    return f"gui/{os.getuid()}"


def installer(dossier_labo: Path) -> Path:
    """Écrit l'agent launchd et le charge ; le moniteur démarre aussitôt et à chaque ouverture de session."""
    depot = Path(__file__).resolve().parent.parent
    plist = chemin_plist()
    plist.parent.mkdir(parents=True, exist_ok=True)
    dossier_labo.mkdir(parents=True, exist_ok=True)
    if plist.exists():
        subprocess.run(["launchctl", "bootout", _domaine(), str(plist)], capture_output=True)
    plist.write_bytes(contenu_plist(Path(sys.executable), depot, dossier_labo / "moniteur.log"))
    subprocess.run(["launchctl", "bootstrap", _domaine(), str(plist)], check=True)
    return plist


def desinstaller() -> None:
    plist = chemin_plist()
    if plist.exists():
        subprocess.run(["launchctl", "bootout", _domaine(), str(plist)], capture_output=True)
        plist.unlink()
