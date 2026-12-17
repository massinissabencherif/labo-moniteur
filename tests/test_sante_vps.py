import subprocess

import pytest

from moniteur import sante_vps
from moniteur.sante_vps import evaluer, releve_vps


def releve(**surcharge):
    base = {
        "hote": "vps-test", "uptime_s": 864000, "charge": [0.1, 0.2, 0.3], "coeurs": 4,
        "memoire": {"total_mo": 7800, "disponible_mo": 7000},
        "disque": {"total_go": 72.0, "libre_go": 67.0, "utilise_pct": 8.0, "inodes_pct": 3.0},
        "services": {"ssh": "active", "docker": "active", "fail2ban": "active", "ufw": "active"},
        "unites_en_echec": [], "redemarrage_requis": False, "paquets_redemarrage": [],
        "maj": {"total": 0, "securite": 0}, "fail2ban": {"bannis": 0, "total": 78},
        "enclume": {"gvisor": True, "pare_feu": True}, "veille": {"derniere_collecte": "2026-12-17"},
    }
    base.update(surcharge)
    return base


def test_tout_va_bien():
    etat, alertes = evaluer(releve())
    assert etat == "vert" and alertes == []


@pytest.mark.parametrize("surcharge, niveau, mot", [
    ({"disque": {"total_go": 72, "libre_go": 5, "utilise_pct": 93.0, "inodes_pct": 3.0}}, "rouge", "disque"),
    ({"disque": {"total_go": 72, "libre_go": 20, "utilise_pct": 72.0, "inodes_pct": 3.0}}, "orange", "disque"),
    ({"disque": {"total_go": 72, "libre_go": 60, "utilise_pct": 10.0, "inodes_pct": 95.0}}, "rouge", "inodes"),
    ({"memoire": {"total_mo": 8000, "disponible_mo": 500}}, "rouge", "mémoire"),
    ({"charge": [5.0, 1.0, 1.0]}, "rouge", "charge"),
    ({"services": {"ssh": "active", "docker": "inactive", "fail2ban": "active", "ufw": "active"}}, "rouge", "docker"),
    ({"unites_en_echec": ["truc.service"]}, "rouge", "truc.service"),
    ({"redemarrage_requis": True, "paquets_redemarrage": ["linux-image-7.0"]}, "orange", "redémarrage"),
    ({"maj": {"total": 5, "securite": 2}}, "orange", "sécurité"),
    ({"enclume": {"gvisor": True, "pare_feu": False}}, "rouge", "Enclume"),
])
def test_alertes(surcharge, niveau, mot):
    etat, alertes = evaluer(releve(**surcharge))
    assert etat == niveau
    assert any(a["niveau"] == niveau and mot in a["texte"] for a in alertes)


def test_rouge_domine_orange():
    etat, _ = evaluer(releve(redemarrage_requis=True, unites_en_echec=["x.service"]))
    assert etat == "rouge"


def test_releve_mis_en_cache(monkeypatch):
    appels = []

    def executer():
        appels.append(1)
        return '{"hote": "vps-test"}'

    monkeypatch.setattr(sante_vps, "_CACHE", {})
    instants = iter([1000.0, 1030.0, 1061.0])
    monkeypatch.setattr(sante_vps.time, "time", lambda: next(instants))
    for _ in range(3):
        resultat = releve_vps(executer)
    assert len(appels) == 2 and resultat["joignable"] is True


@pytest.mark.parametrize("panne", [
    subprocess.TimeoutExpired(["ssh"], 30),
    subprocess.CalledProcessError(255, ["ssh"]),
    OSError("ssh introuvable"),
])
def test_vps_injoignable(monkeypatch, panne):
    def executer():
        raise panne

    monkeypatch.setattr(sante_vps, "_CACHE", {})
    resultat = releve_vps(executer)
    assert resultat["joignable"] is False and resultat["etat"] == "rouge"


def test_reponse_illisible(monkeypatch):
    monkeypatch.setattr(sante_vps, "_CACHE", {})
    resultat = releve_vps(lambda: "pas du json")
    assert resultat["joignable"] is False
