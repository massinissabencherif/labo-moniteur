import json
import os
from pathlib import Path

import pytest

from moniteur.agents import (
    commande_agy,
    commande_codex,
    env_agent,
    preambule,
    python_du_depot,
    settings_agy,
    trouver_agy,
    trouver_codex,
)
from moniteur.espace import Espace


def _faux_codex(maison: Path, version: str) -> Path:
    binaire = maison / ".vscode" / "extensions" / f"openai.chatgpt-{version}-darwin-arm64" / "bin" / "macos-aarch64" / "codex"
    binaire.parent.mkdir(parents=True)
    binaire.write_text("#!/bin/sh\n", encoding="utf-8")
    binaire.chmod(0o755)
    return binaire


@pytest.fixture
def maison(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("LABO_IA_CODEX", raising=False)
    monkeypatch.delenv("LABO_IA_AGY", raising=False)
    return tmp_path


def test_codex_version_max(maison):
    _faux_codex(maison, "26.1123.101703")
    attendu = _faux_codex(maison, "26.1201.41126")
    _faux_codex(maison, "26.1123.92249")
    assert trouver_codex() == attendu


def test_codex_variable_d_environnement(maison, monkeypatch):
    faux = maison / "mon-codex"
    faux.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv("LABO_IA_CODEX", str(faux))
    assert trouver_codex() == faux


def test_codex_absent(maison):
    with pytest.raises(FileNotFoundError, match="Codex"):
        trouver_codex()


def test_agy(maison):
    with pytest.raises(FileNotFoundError, match="Antigravity"):
        trouver_agy()
    binaire = maison / ".gemini" / "bin" / "agy"
    binaire.parent.mkdir(parents=True)
    binaire.write_text("#!/bin/sh\n", encoding="utf-8")
    assert trouver_agy() == binaire


def test_env_agent_minimal(monkeypatch):
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.setenv("GH_TOKEN", "ghp_secret")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
    monkeypatch.setenv("VARIABLE_QUELCONQUE", "x")
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    env = env_agent()
    for absente in ("SSH_AUTH_SOCK", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "VARIABLE_QUELCONQUE"):
        assert absente not in env
    assert env["PATH"] == os.environ["PATH"] and env["HOME"] == os.environ["HOME"]
    assert env["LANG"] == "fr_FR.UTF-8"
    assert env["GIT_SSH_COMMAND"] == "false"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"  # pas de __pycache__ commités par le rapatriement
    assert "SSH_AUTH_SOCK" in os.environ  # l'environnement du parent n'est pas modifié


def _espace(tmp_path, mode):
    return Espace(dossier=tmp_path / "clone", mode=mode, depot=tmp_path / "depot", branche="ia/codex/x", base_main="abc")


def test_commande_codex_developpement(tmp_path, maison):
    codex = _faux_codex(maison, "26.1201.41126")
    commande = commande_codex(_espace(tmp_path, "developpement"), "high", tmp_path / "sortie.txt")
    assert commande == [
        str(codex), "exec", "--json", "--skip-git-repo-check", "-C", str(tmp_path / "clone"),
        "-s", "workspace-write", "-c", "model_reasoning_effort=high", "-o", str(tmp_path / "sortie.txt"),
    ]


@pytest.mark.parametrize("mode", ["relecture", "recherche"])
def test_commande_codex_lecture_seule(tmp_path, maison, mode):
    _faux_codex(maison, "26.1201.41126")
    commande = commande_codex(_espace(tmp_path, mode), "low", tmp_path / "s.txt")
    assert commande[commande.index("-s") + 1] == "read-only"


def test_commande_agy(tmp_path, maison):
    binaire = maison / ".gemini" / "bin" / "agy"
    binaire.parent.mkdir(parents=True)
    binaire.write_text("#!/bin/sh\n", encoding="utf-8")
    dev = commande_agy(_espace(tmp_path, "developpement"), "medium", 1800)
    assert dev[0] == str(binaire)
    assert dev[dev.index("--mode") + 1] == "accept-edits"
    assert dev[dev.index("--effort") + 1] == "medium"
    assert dev[dev.index("--print-timeout") + 1] == "1800s"
    assert dev[-1] == "-p"
    assert "--sandbox" in dev and "--dangerously-skip-permissions" not in dev
    # hors développement : mode par défaut (le mode plan n'exécute rien), ce sont les permissions qui bornent
    relecture = commande_agy(_espace(tmp_path, "relecture"), "high", 60)
    assert "--mode" not in relecture and "plan" not in relecture


def test_settings_agy_sans_push(tmp_path):
    for mode in ("developpement", "relecture", "recherche"):
        regles = json.loads(settings_agy(mode, tmp_path))["permissions"]
        for regle in regles["allow"]:
            assert not regle.endswith(("(*)", "(/)"))
            if regle.startswith("command("):
                assert not any(mot in regle for mot in ("push", "remote", "ssh", "scp", "curl", "sudo"))
        assert "command(git push)" in regles["deny"]
        assert "command(ssh)" in regles["deny"]


def test_settings_agy_ecriture_seulement_en_developpement(tmp_path):
    dev = json.loads(settings_agy("developpement", tmp_path))["permissions"]["allow"]
    relecture = json.loads(settings_agy("relecture", tmp_path))["permissions"]["allow"]
    assert f"write_file({tmp_path})" in dev
    assert f"read_file({tmp_path})" in relecture
    # hors développement, seule l'écriture dans .equipe/ (non versionné) est permise, pour a-transmettre.md
    assert [r for r in relecture if r.startswith("write_file")] == [f"write_file({tmp_path / '.equipe'})"]
    assert "command(git commit)" in dev and "command(git commit)" not in relecture


def test_preambule():
    texte = preambule("codex", "developpement")
    for consigne in (".equipe/", "a-transmettre.md", "message-commit.txt", "push", "main", "VPS", ".env", "compte rendu"):
        assert consigne in texte
    assert "lecture seule" in preambule("antigravity", "relecture")


def test_settings_agy_commandes_de_fichiers(tmp_path):
    dev = json.loads(settings_agy("developpement", tmp_path))["permissions"]["allow"]
    relecture = json.loads(settings_agy("relecture", tmp_path))["permissions"]["allow"]
    for commande in ("grep", "pwd", "diff", "stat"):
        assert f"command({commande})" in dev and f"command({commande})" in relecture
    # find (-delete, -exec) et sed (-i) peuvent écrire : développement seulement
    for commande in ("mkdir", "touch", "cp", "mv", "find", "sed"):
        assert f"command({commande})" in dev and f"command({commande})" not in relecture
    for commande in ("rm", "sort", "tree", "uniq", "echo", "chmod"):
        assert f"command({commande})" not in dev


def test_preambule_agy_liste_les_commandes():
    dev = preambule("antigravity", "developpement")
    assert "mkdir" in dev and "git commit" in dev and "arrête" in dev
    relecture = preambule("antigravity", "relecture")
    assert "git status" in relecture and "mkdir" not in relecture
    assert "mkdir" not in preambule("codex", "developpement")


def test_python_du_depot_permis_a_antigravity(tmp_path):
    """Sans lui, `pytest` est refusé en développement et toute la session est annulée (constaté le 2026-12-18)."""
    depot = tmp_path / "depot"
    python = depot / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    assert python_du_depot(depot) == python
    assert python_du_depot(tmp_path / "sans-venv") is None and python_du_depot(None) is None
    for mode in ("developpement", "relecture"):
        allow = json.loads(settings_agy(mode, tmp_path / "clone", python))["permissions"]["allow"]
        assert f"command({python})" in allow
    assert not any(".venv" in r for r in json.loads(settings_agy("developpement", tmp_path))["permissions"]["allow"])
    texte = preambule("antigravity", "developpement", python)
    assert f"{python} -m pytest -q" in texte and "PYTHONPATH" in texte
    assert str(python) not in preambule("codex", "developpement", python)


def test_commande_agy_avec_modele(tmp_path, maison):
    """Antigravity peut utiliser un autre modèle (quota séparé, ex. Claude) : --model passé tel quel."""
    binaire = maison / ".gemini" / "bin" / "agy"
    binaire.parent.mkdir(parents=True)
    binaire.write_text("#!/bin/sh\n", encoding="utf-8")
    cmd = commande_agy(_espace(tmp_path, "developpement"), "high", 60, modele="claude-opus-5-5-high")
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5-5-high"
    assert "--model" not in commande_agy(_espace(tmp_path, "developpement"), "high", 60)


def test_preambule_agy_interdit_les_chaines_detournees():
    texte = preambule("antigravity", "developpement")
    assert "xargs" in texte and "chaque commande d'une chaîne" in texte
