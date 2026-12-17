"""Espace de travail isolé d'un agent délégué : clone local sans remote, ou dossier vide pour la recherche."""

from __future__ import annotations

import os
import shutil
import stat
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


LIMITE_FICHIER_AGENT = 64 * 1024


def _lire_fichier_agent(chemin: Path) -> str | None:
    """Lit un fichier écrit par l'agent seulement s'il est un vrai fichier (pas un lien) de taille raisonnable."""
    try:
        info = os.lstat(chemin)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > LIMITE_FICHIER_AGENT:
        return None
    try:
        descripteur = os.open(chemin, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(descripteur, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def lire_a_transmettre(espace: Espace) -> str | None:
    return _lire_fichier_agent(espace.dossier / ".equipe" / "a-transmettre.md")


def _message_de_l_agent(espace: Espace) -> str | None:
    """Première ligne non vide de .equipe/message-commit.txt (l'agent n'a pas pu commiter lui-même)."""
    texte = _lire_fichier_agent(espace.dossier / ".equipe" / "message-commit.txt")
    for ligne in (texte or "").splitlines():
        if ligne.strip():
            return ligne.strip()[:200]
    return None


def _git_confiance(dossier: Path, *args: str, verifier: bool = True) -> subprocess.CompletedProcess:
    """git dans une copie de confiance : sans hooks, sans fsmonitor, sans signature."""
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
         *args],
        cwd=dossier, check=verifier, capture_output=True, text=True,
    )


def _recopier_travail(source: Path, cible: Path) -> None:
    """Remplace le contenu de travail de `cible` par les fichiers ordinaires de `source` (sans .git, .equipe, liens)."""
    for element in cible.iterdir():
        if element.name == ".git":
            continue
        if element.is_dir() and not element.is_symlink():
            shutil.rmtree(element)
        else:
            element.unlink()
    for racine, dossiers, fichiers in os.walk(source, followlinks=False):
        relatif = Path(racine).relative_to(source)
        if relatif == Path("."):
            dossiers[:] = [d for d in dossiers if d not in (".git", ".equipe")]
        dossiers[:] = [d for d in dossiers if not (Path(racine) / d).is_symlink()]
        for nom in fichiers:
            origine = Path(racine) / nom
            if origine.is_symlink() or not origine.is_file():
                continue
            (cible / relatif).mkdir(parents=True, exist_ok=True)
            shutil.copy2(origine, cible / relatif / nom)


def finaliser(espace: Espace) -> str:
    """Développement : intègre le travail de l'agent dans une copie neuve et de confiance, puis rapatrie la branche.

    L'espace de l'agent est considéré comme hostile : aucune commande git n'y est lancée (ses hooks et sa
    configuration pourraient s'exécuter hors bac à sable). Seuls ses fichiers ordinaires sont recopiés.
    """
    if espace.mode != "developpement":
        return ""
    confiance = Path(tempfile.mkdtemp(prefix="ia-integration-"))
    try:
        copie = confiance / "depot"
        _git_confiance(confiance, "clone", "--quiet", "--no-local", str(espace.depot), str(copie))
        _git_confiance(copie, "checkout", "--quiet", "-b", espace.branche, espace.base_depart or espace.base_main)
        _recopier_travail(espace.dossier, copie)
        _git_confiance(copie, "add", "-A")
        if _git_confiance(copie, "diff", "--cached", "--quiet", verifier=False).returncode != 0:
            # Reprendre l'identité du dépôt d'origine (ex. adresse noreply d'un dépôt public), pas la config globale.
            identite = []
            for cle in ("user.name", "user.email"):
                valeur = _git_confiance(espace.depot, "config", cle, verifier=False).stdout.strip()
                if valeur:
                    identite += ["-c", f"{cle}={valeur}"]
            _git_confiance(copie, *identite, "commit", "--quiet", "-m", _message_de_l_agent(espace) or MESSAGE_RESTE)
        _git_confiance(espace.depot, "fetch", "--quiet", str(copie), f"{espace.branche}:{espace.branche}")
    finally:
        shutil.rmtree(confiance, ignore_errors=True)
    return _git_confiance(
        espace.depot, "diff", "--stat", f"{espace.base_depart or espace.base_main}...{espace.branche}"
    ).stdout.strip()


def retirer_branche_vide(espace: Espace) -> bool:
    """Supprime la branche rapatriée si elle n'apporte aucun commit (rien à relire). Vrai si supprimée."""
    if espace.mode != "developpement" or espace.depot is None or espace.branche is None:
        return False
    base = espace.base_depart or espace.base_main
    tete = _git(espace.depot, "rev-parse", "--verify", "--quiet", f"refs/heads/{espace.branche}", verifier=False)
    base_sha = _git(espace.depot, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", verifier=False)
    if tete.returncode != 0 or tete.stdout.strip() != base_sha.stdout.strip():
        return False
    _git(espace.depot, "branch", "-D", espace.branche)
    return True


def main_intact(espace: Espace) -> bool:
    """Vrai si la branche main du vrai dépôt n'a pas bougé depuis la préparation."""
    if espace.depot is None:
        return True
    return _git(espace.depot, "rev-parse", "main").stdout.strip() == espace.base_main


def nettoyer(espace: Espace) -> None:
    shutil.rmtree(espace.dossier, ignore_errors=True)
