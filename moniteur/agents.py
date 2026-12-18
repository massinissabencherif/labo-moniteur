"""Binaires, environnement, consignes et lignes de commande des agents délégués (Codex, Antigravity)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from moniteur.espace import Espace

_VERSION_CODEX = re.compile(r"openai\.chatgpt-([\d.]+)-darwin-arm64")

# Commandes autorisées à Antigravity, par mode. Jamais de push, de remote, de SSH ni de joker.
# En mode non interactif, toute autre commande annule la session entière (voir TraducteurAgy._fin) :
# la liste doit couvrir le travail courant, et le préambule la donne à l'agent.
# Lecture : uniquement des commandes incapables d'écrire (pas sort -o, tree -o, uniq, find -delete, sed -i).
_COMMANDES_LECTURE = (
    "git status", "git diff", "git log", "git show", "git branch", "git rev-parse", "git ls-files",
    "ls", "cat", "head", "tail", "wc", "rg", "grep", "pwd", "diff", "stat", "file", "du", "which",
    "basename", "dirname",
)
_COMMANDES_ECRITURE = (
    "git add", "git commit", "git checkout", "git switch", "git restore", "git stash", "git mv", "git rm",
    "python3", "python", "pytest", "uv run", "mkdir", "touch", "cp", "mv", "find", "sed",
)
ALLOW_AGY: tuple[str, ...] = tuple(f"command({c})" for c in _COMMANDES_LECTURE + _COMMANDES_ECRITURE)
DENY_AGY: tuple[str, ...] = (
    "command(git push)", "command(git remote)", "command(ssh)", "command(scp)", "command(sftp)", "command(rsync)",
    "command(curl)", "command(wget)", "command(sudo)",
)


def trouver_codex() -> Path:
    """Binaire Codex : $LABO_IA_CODEX, sinon celui de la version la plus récente de l'extension VS Code."""
    if os.environ.get("LABO_IA_CODEX"):
        return Path(os.environ["LABO_IA_CODEX"])
    candidats = []
    racine = Path.home() / ".vscode" / "extensions"
    for binaire in racine.glob("openai.chatgpt-*-darwin-arm64/bin/macos-aarch64/codex"):
        version = _VERSION_CODEX.search(binaire.parts[-4])
        if version and binaire.is_file():
            candidats.append((tuple(int(p) for p in version.group(1).split(".")), binaire))
    if not candidats:
        raise FileNotFoundError(f"Codex introuvable : aucune extension OpenAI dans {racine}")
    return max(candidats)[1]


def trouver_agy() -> Path:
    """Binaire Antigravity : $LABO_IA_AGY, sinon ~/.gemini/bin/agy."""
    if os.environ.get("LABO_IA_AGY"):
        return Path(os.environ["LABO_IA_AGY"])
    binaire = Path.home() / ".gemini" / "bin" / "agy"
    if not binaire.is_file():
        raise FileNotFoundError(f"Antigravity introuvable : {binaire} n'existe pas")
    return binaire


# Seules ces variables sont transmises aux agents : leur bac à sable ne protège pas l'environnement
# (vérifié le 2026-12-08 : une variable du parent était lisible par Antigravity via python3).
ENV_TRANSMIS = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "LC_MESSAGES",
                "TERM", "TMPDIR", "TZ", "__CF_USER_TEXT_ENCODING")
PREFIXE_TRANSMIS = "LABO_IA_AGENT_"


def env_agent() -> dict[str, str]:
    """Environnement minimal de l'agent : liste blanche, sans agent SSH, git incapable d'utiliser SSH."""
    env = {k: v for k, v in os.environ.items() if k in ENV_TRANSMIS or k.startswith(PREFIXE_TRANSMIS)}
    env["GIT_SSH_COMMAND"] = "false"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def python_du_depot(depot: Path | None) -> Path | None:
    """Python de l'environnement du dépôt d'origine (dépendances de dev, pytest), s'il existe."""
    if depot is None:
        return None
    python = Path(depot).resolve() / ".venv" / "bin" / "python"
    return python if python.exists() else None


def preambule(agent: str, mode: str, python: Path | None = None) -> str:
    """Règles fixes placées en tête de chaque consigne."""
    nom = {"codex": "Codex", "antigravity": "Antigravity"}.get(agent, agent)
    roles = {
        "developpement": "Tu travailles en mode développement sur une branche dédiée d'un clone isolé du dépôt. "
                         "Commite ton travail sur cette branche ; si ton bac à sable t'en empêche, écris le "
                         "message de commit voulu (une ligne) dans .equipe/message-commit.txt et laisse les "
                         "fichiers en place : ils seront commités pour toi.",
        "relecture": "Tu travailles en mode relecture, en lecture seule : ne modifie aucun fichier du dépôt.",
        "recherche": "Tu travailles en mode recherche : aucun dépôt, donne des sources vérifiables.",
    }
    return "\n".join([
        f"# Règles de l'équipe IA du labo (tu es {nom}, sous la direction de Claude, architecte)",
        "",
        roles[mode],
        "",
        "Interdictions absolues :",
        "- ne jamais faire de git push ni modifier les remotes ;",
        "- ne jamais toucher à la branche main ;",
        "- ne jamais accéder au VPS, à SSH ou à un serveur distant ;",
        "- ne jamais lire ni afficher un fichier .env ou un secret ;",
        "- ne jamais installer de logiciel global.",
        "",
        "Travail en équipe :",
        "- lis d'abord le dossier .equipe/ : consignes, rapports et notes des autres IA du chantier ;",
        "- écris dans .equipe/a-transmettre.md ce que les autres IA doivent savoir (découvertes, pièges, décisions).",
        "",
        "Termine par un compte rendu en français : ce qui est fait, ce qui reste, les points d'attention.",
        "",
        *_commandes_agy(agent, mode, python),
        "---",
        "",
    ])


def commandes_permises(mode: str) -> tuple[str, ...]:
    return _COMMANDES_LECTURE + (_COMMANDES_ECRITURE if mode == "developpement" else ())


def _commandes_agy(agent: str, mode: str, python: Path | None = None) -> list[str]:
    """Antigravity annule toute sa session sur une commande non permise : il doit connaître la liste."""
    if agent != "antigravity" or mode == "recherche":
        return []
    tests = []
    if python is not None:
        tests = [f"Pour les tests, lance exactement `{python} -m pytest -q` (Python du dépôt, avec ses dépendances), "
                 "sans préfixe `PYTHONPATH=` ni `cd … &&` : un préfixe fait refuser la commande."]
    return [
        "Commandes shell permises (et rien d'autre) : " + ", ".join(commandes_permises(mode)) + ".",
        *tests,
        "Toute autre commande arrête immédiatement ta session, sans compte rendu : pour lire, créer ou "
        "modifier des fichiers, préfère tes outils de fichiers.",
        "Vérifie chaque commande d'une chaîne (`|`, `&&`, `;`) : toutes doivent être dans la liste. "
        "`xargs`, `sh`, `bash`, `env`, `awk` et les sous-shells `$( )` sont refusés ; pour compter ou parcourir "
        "des fichiers, utilise `rg`, `wc` sur des fichiers nommés, ou tes outils de fichiers.",
        "",
    ]


def settings_agy(mode: str, dossier: Path, python: Path | None = None) -> str:
    """Réglages de permissions d'Antigravity pour un espace donné (chemins absolus, jamais de joker)."""
    dossier = Path(dossier).resolve()
    allow = [f"read_file({dossier})", *(f"command({c})" for c in commandes_permises(mode))]
    if python is not None:
        allow.append(f"command({python})")
    allow.append(f"write_file({dossier})" if mode == "developpement" else f"write_file({dossier / '.equipe'})")
    return json.dumps({"permissions": {"allow": allow, "deny": list(DENY_AGY)}}, ensure_ascii=False)


def commande_codex(espace: Espace, effort: str, sortie: Path) -> list[str]:
    bac_a_sable = "workspace-write" if espace.mode == "developpement" else "read-only"
    return [
        str(trouver_codex()), "exec", "--json", "--skip-git-repo-check", "-C", str(espace.dossier),
        "-s", bac_a_sable, "-c", f"model_reasoning_effort={effort}", "-o", str(sortie),
    ]


def commande_agy(espace: Espace, effort: str, delai_s: int, modele: str | None = None) -> list[str]:
    # Le mode « plan » n'exécute rien : hors développement on garde le mode par défaut, borné par les permissions.
    mode = ["--mode", "accept-edits"] if espace.mode == "developpement" else []
    return [
        str(trouver_agy()), "--output-format", "stream-json", "--sandbox", *mode,
        "--effort", effort, "--settings", settings_agy(espace.mode, espace.dossier, python_du_depot(espace.depot)),
        "--print-timeout", f"{delai_s}s", *(["--model", modele] if modele else []), "-p",
    ]
