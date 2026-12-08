"""Espace de travail isolé d'un agent délégué : clone local sans remote, ou dossier vide pour la recherche."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from moniteur.config import Config

MODES = ("developpement", "relecture", "recherche")
MESSAGE_RESTE = "ia-delegue : modifications non commitées"


@dataclass
class Espace:
    dossier: Path
    mode: str
    depot: Path | None
    branche: str | None
    base_main: str | None
    base_depart: str | None = None  # commit de départ de la branche (main ou --depuis)


def _git(dossier: Path, *args: str, verifier: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=dossier, check=verifier, capture_output=True, text=True,
    )


def _branche_existe(depot: Path, branche: str) -> bool:
    return _git(depot, "rev-parse", "--verify", "--quiet", f"refs/heads/{branche}", verifier=False).returncode == 0


def _slug_libre(depot: Path, agent: str, slug: str, clones: Path) -> str:
    candidat, n = slug, 1
    while _branche_existe(depot, f"ia/{agent}/{candidat}") or (clones / f"{depot.name}-{candidat}").exists():
        n += 1
        candidat = f"{slug}-{n}"
    return candidat


def preparer_espace(
    mode: str, agent: str, slug: str, cfg: Config, depot: Path | None = None, depuis: str | None = None
) -> Espace:
    """Prépare l'espace de l'agent. Développement/relecture : clone sans remote sur la branche ia/<agent>/<slug>."""
    if mode not in MODES:
        raise ValueError(f"mode inconnu : {mode!r}")
    if mode == "recherche":
        return Espace(Path(tempfile.mkdtemp(prefix="ia-recherche-")), mode, None, None, None)
    if depot is None:
        raise ValueError(f"le mode {mode} exige un dépôt")

    depot = Path(depot).resolve()
    clones = cfg.dossier / "clones"
    clones.mkdir(parents=True, exist_ok=True)
    slug = _slug_libre(depot, agent, slug, clones)
    branche = f"ia/{agent}/{slug}"
    dossier = clones / f"{depot.name}-{slug}"
    base_main = _git(depot, "rev-parse", "main").stdout.strip()

    _git(clones, "clone", "--quiet", "--no-local", str(depot), str(dossier))
    depart = f"origin/{depuis}" if depuis else "origin/main"
    _git(dossier, "checkout", "--quiet", "-b", branche, depart)
    base_depart = _git(dossier, "rev-parse", "HEAD").stdout.strip()
    _git(dossier, "remote", "remove", "origin")
    _git(dossier, "config", "commit.gpgsign", "false")
    _git(dossier, "config", "tag.gpgsign", "false")
    return Espace(dossier, mode, depot, branche, base_main, base_depart)


def copier_equipe(espace: Espace, dossier_chantier: Path) -> None:
    """Copie le dossier du chantier dans <espace>/.equipe/ (exclu de git)."""
    cible = espace.dossier / ".equipe"
    cible.mkdir(parents=True, exist_ok=True)
    source = Path(dossier_chantier)
    if source.is_dir() and not source.is_symlink():
        # Copie sans jamais suivre un lien : un lien vers ~/.ssh ne doit pas ouvrir l'extérieur à l'agent.
        for racine, dossiers, fichiers in os.walk(source, followlinks=False):
            relatif = Path(racine).relative_to(source)
            dossiers[:] = [d for d in dossiers if not (Path(racine) / d).is_symlink()]
            (cible / relatif).mkdir(parents=True, exist_ok=True)
            for nom in fichiers:
                origine = Path(racine) / nom
                if origine.is_symlink() or not origine.is_file():
                    continue
                shutil.copy2(origine, cible / relatif / nom)
    exclusion = espace.dossier / ".git" / "info" / "exclude"
    if exclusion.parent.is_dir():
        with exclusion.open("a", encoding="utf-8") as f:
            f.write("\n.equipe/\n")


def lire_a_transmettre(espace: Espace) -> str | None:
    fichier = espace.dossier / ".equipe" / "a-transmettre.md"
    return fichier.read_text(encoding="utf-8") if fichier.is_file() else None


def _message_de_l_agent(espace: Espace) -> str | None:
    """Première ligne non vide de .equipe/message-commit.txt (l'agent n'a pas pu commiter lui-même)."""
    fichier = espace.dossier / ".equipe" / "message-commit.txt"
    if not fichier.is_file():
        return None
    for ligne in fichier.read_text(encoding="utf-8").splitlines():
        if ligne.strip():
            return ligne.strip()
    return None


def finaliser(espace: Espace) -> str:
    """Développement : commite le reste, rapatrie la branche dans le vrai dépôt, renvoie le diff --stat."""
    if espace.mode != "developpement":
        return ""
    _git(espace.dossier, "add", "-A")
    if _git(espace.dossier, "diff", "--cached", "--quiet", verifier=False).returncode != 0:
        _git(espace.dossier, "commit", "--quiet", "-m", _message_de_l_agent(espace) or MESSAGE_RESTE)
    _git(espace.depot, "fetch", "--quiet", str(espace.dossier), f"{espace.branche}:{espace.branche}")
    return _git(espace.depot, "diff", "--stat", f"{espace.base_depart or espace.base_main}...{espace.branche}").stdout.strip()


def main_intact(espace: Espace) -> bool:
    """Vrai si la branche main du vrai dépôt n'a pas bougé depuis la préparation."""
    if espace.depot is None:
        return True
    return _git(espace.depot, "rev-parse", "main").stdout.strip() == espace.base_main


def nettoyer(espace: Espace) -> None:
    shutil.rmtree(espace.dossier, ignore_errors=True)
