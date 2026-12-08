import json
import multiprocessing
from datetime import date, datetime, timedelta

import pytest

from moniteur.config import Config
from moniteur.journal import (
    actions_du_jour,
    ecrire,
    etat_agents,
    fichier_du_jour,
    lire_depuis,
    nouvel_evenement,
)


@pytest.fixture
def cfg(tmp_path):
    return Config(
        dossier=tmp_path / ".labo-ia",
        hub=tmp_path / "hub",
        racines=(tmp_path / "hub",),
        projet_courant="veille-ia",
        port=8765,
    )


def _evt_date(jour: str, resume: str, agent: str = "claude", type: str = "action") -> dict:
    evt = nouvel_evenement(agent, type, resume)
    evt["ts"] = f"{jour}T12:00:00+01:00"
    return evt


def _taille(cfg, jour: str) -> int:
    return (cfg.dossier / "journal" / f"{jour}.jsonl").stat().st_size


def test_nouvel_evenement_champs():
    evt = nouvel_evenement("codex", "action", "Lance ls", detail="ls", projet="hub", session="s1")
    assert evt["v"] == 1
    assert (evt["agent"], evt["type"], evt["resume"], evt["detail"]) == ("codex", "action", "Lance ls", "ls")
    assert (evt["projet"], evt["session"], evt["statut"]) == ("hub", "s1", None)
    assert datetime.fromisoformat(evt["ts"]).tzinfo is not None


def test_enumeration_invalide():
    with pytest.raises(ValueError):
        nouvel_evenement("gemini", "action", "x")
    with pytest.raises(ValueError):
        nouvel_evenement("claude", "bavardage", "x")
    with pytest.raises(ValueError):
        nouvel_evenement("claude", "statut", "x", statut="endormi")
    with pytest.raises(ValueError):
        nouvel_evenement("claude", "action", "x", statut="actif")


def test_aller_retour(cfg):
    for i in range(3):
        ecrire(nouvel_evenement("claude", "action", f"action {i}"), cfg)
    evenements, curseur = lire_depuis(None, cfg)
    assert [e["resume"] for e in evenements] == ["action 0", "action 1", "action 2"]
    jour = date.today().isoformat()
    assert curseur == f"{jour}:{_taille(cfg, jour)}"


def test_curseur_incremental(cfg):
    ecrire(nouvel_evenement("claude", "action", "premier"), cfg)
    _, curseur = lire_depuis(None, cfg)
    ecrire(nouvel_evenement("codex", "action", "second"), cfg)
    evenements, curseur2 = lire_depuis(curseur, cfg)
    assert [e["resume"] for e in evenements] == ["second"]
    assert lire_depuis(curseur2, cfg) == ([], curseur2)


def test_ligne_partielle_ignoree(cfg):
    ecrire(nouvel_evenement("claude", "action", "complet"), cfg)
    jour = date.today().isoformat()
    chemin = fichier_du_jour(jour, cfg)
    avant = chemin.stat().st_size
    with chemin.open("a", encoding="utf-8") as f:
        f.write('{"v":1,"ag')
    evenements, curseur = lire_depuis(None, cfg)
    assert [e["resume"] for e in evenements] == ["complet"]
    assert curseur == f"{jour}:{avant}"
    with chemin.open("a", encoding="utf-8") as f:
        f.write('ent":"codex","type":"action","resume":"fini","ts":"x"}\n')
    evenements, _ = lire_depuis(curseur, cfg)
    assert [e["resume"] for e in evenements] == ["fini"]


def test_ligne_invalide_ignoree(cfg):
    ecrire(nouvel_evenement("claude", "action", "avant"), cfg)
    with fichier_du_jour(date.today().isoformat(), cfg).open("a", encoding="utf-8") as f:
        f.write("pas du json\n")
    ecrire(nouvel_evenement("claude", "action", "après"), cfg)
    evenements, _ = lire_depuis(None, cfg)
    assert [e["resume"] for e in evenements] == ["avant", "après"]


def test_minuit(cfg):
    for i in range(4):
        ecrire(_evt_date("2026-12-07", f"veille {i}"), cfg)
    # curseur placé juste après les deux premiers événements du 07
    lignes = fichier_du_jour("2026-12-07", cfg).read_bytes().split(b"\n")
    milieu = len(lignes[0]) + 1 + len(lignes[1]) + 1
    for i in range(2):
        ecrire(_evt_date("2026-12-08", f"jour {i}"), cfg)
    evenements, curseur = lire_depuis(f"2026-12-07:{milieu}", cfg)
    assert [e["resume"] for e in evenements] == ["veille 2", "veille 3", "jour 0", "jour 1"]
    assert curseur == f"2026-12-08:{_taille(cfg, '2026-12-08')}"


def test_limite_remonte_les_jours(cfg):
    for i in range(150):
        ecrire(_evt_date("2026-12-07", f"v{i}"), cfg)
    for i in range(100):
        ecrire(_evt_date("2026-12-08", f"j{i}"), cfg)
    evenements, curseur = lire_depuis(None, cfg, limite=200)
    assert len(evenements) == 200
    assert evenements[0]["resume"] == "v50"
    assert evenements[-1]["resume"] == "j99"
    assert curseur == f"2026-12-08:{_taille(cfg, '2026-12-08')}"


def test_journal_vide(cfg):
    evenements, curseur = lire_depuis(None, cfg)
    assert evenements == []
    assert curseur == f"{date.today().isoformat()}:0"


def test_curseur_invalide(cfg):
    for mauvais in ["n'importe quoi", "2026-13-45:10", "2026-12-07:-3", "2026-12-07:abc"]:
        with pytest.raises(ValueError):
            lire_depuis(mauvais, cfg)


def test_masquage_a_l_ecriture(cfg):
    ecrire(nouvel_evenement("claude", "action", "Exporte token=abc123", detail="export TOKEN=abc123"), cfg)
    contenu = fichier_du_jour(date.today().isoformat(), cfg).read_text(encoding="utf-8")
    assert "abc123" not in contenu
    assert "‹masqué›" in contenu


def test_etat_agents(cfg):
    ecrire(nouvel_evenement("claude", "statut", "Nouvelle demande", statut="actif"), cfg)
    ecrire(nouvel_evenement("claude", "lecture", "Lit x"), cfg)
    etat = etat_agents(cfg)
    assert etat["claude"]["statut"] == "actif"
    assert etat["claude"]["derniere_action"] == "Lit x"
    assert etat["claude"]["depuis"] is not None and etat["claude"]["ts_derniere"] is not None
    assert etat["codex"] == {"statut": "inactif", "depuis": None, "derniere_action": None, "ts_derniere": None}
    assert set(etat) == {"claude", "codex", "antigravity"}


def test_etat_agents_ignore_avant_hier(cfg):
    vieux = (date.today() - timedelta(days=3)).isoformat()
    evt = nouvel_evenement("codex", "statut", "vieux", statut="actif")
    evt["ts"] = f"{vieux}T10:00:00+01:00"
    ecrire(evt, cfg)
    assert etat_agents(cfg)["codex"]["statut"] == "inactif"


def test_actions_du_jour(cfg):
    ecrire(nouvel_evenement("claude", "action", "a"), cfg)
    ecrire(nouvel_evenement("claude", "erreur", "b"), cfg)
    ecrire(nouvel_evenement("claude", "lecture", "c"), cfg)
    ecrire(nouvel_evenement("claude", "statut", "d", statut="attente"), cfg)
    ecrire(_evt_date("2020-01-01", "ancien"), cfg)
    assert actions_du_jour(cfg) == 2


def _ecrire_lot(cfg, numero):
    for i in range(50):
        ecrire(nouvel_evenement("codex", "action", f"p{numero}-{i}", detail="x" * 1500), cfg)


def test_ecritures_concurrentes(cfg):
    ctx = multiprocessing.get_context("spawn")
    processus = [ctx.Process(target=_ecrire_lot, args=(cfg, n)) for n in range(8)]
    for p in processus:
        p.start()
    for p in processus:
        p.join(timeout=60)
        assert p.exitcode == 0
    lignes = fichier_du_jour(date.today().isoformat(), cfg).read_text(encoding="utf-8").splitlines()
    assert len(lignes) == 400
    assert all(json.loads(l)["agent"] == "codex" for l in lignes)
