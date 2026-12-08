import plistlib
from pathlib import Path

from moniteur.launchd import ETIQUETTE, chemin_plist, contenu_plist


def test_chemin_plist(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert chemin_plist() == tmp_path / "Library" / "LaunchAgents" / "fr.labo-ia.moniteur.plist"


def test_contenu_plist(tmp_path):
    depot = tmp_path / "labo-moniteur"
    journal = tmp_path / ".labo-ia" / "moniteur.log"
    donnees = plistlib.loads(contenu_plist(Path("/opt/homebrew/bin/python3"), depot, journal))
    assert donnees["Label"] == ETIQUETTE == "fr.labo-ia.moniteur"
    assert donnees["ProgramArguments"] == ["/opt/homebrew/bin/python3", "-m", "moniteur.serveur", "serve"]
    assert donnees["EnvironmentVariables"]["PYTHONPATH"] == str(depot)
    assert donnees["WorkingDirectory"] == str(depot)
    assert donnees["RunAtLoad"] is True
    assert donnees["KeepAlive"] is True
    assert donnees["StandardOutPath"] == donnees["StandardErrorPath"] == str(journal)
