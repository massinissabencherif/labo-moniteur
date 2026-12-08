import subprocess
from pathlib import Path

import pytest

from moniteur.config import Config


def git(dossier: Path, *args: str) -> str:
    """Lance git dans `dossier` (identité de test, sans signature) et renvoie sa sortie."""
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
         *args],
        cwd=dossier, check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def depot(tmp_path) -> Path:
    """Dépôt git avec un commit initial sur main."""
    chemin = tmp_path / "mon-projet"
    chemin.mkdir()
    git(chemin, "init", "-q", "-b", "main")
    (chemin / "README.md").write_text("projet\n", encoding="utf-8")
    git(chemin, "add", "README.md")
    git(chemin, "commit", "-q", "-m", "initial")
    return chemin


@pytest.fixture
def cfg_labo(tmp_path) -> Config:
    return Config(
        dossier=tmp_path / ".labo-ia",
        hub=tmp_path / "hub",
        racines=(tmp_path / "hub", tmp_path / "mon-projet"),
        projet_courant="veille-ia",
        port=8765,
    )
