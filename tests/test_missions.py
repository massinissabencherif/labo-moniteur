import json
from datetime import datetime, timedelta

import pytest

from moniteur.config import Config
from moniteur.missions import missions

MAINTENANT = datetime.fromisoformat("2026-12-17T18:20:00+01:00")


@pytest.fixture
def cfg(tmp_path):
    return Config(
        dossier=tmp_path / ".labo-ia",
        hub=tmp_path / "hub",
        racines=(tmp_path / "hub",),
        projet_courant="veille-ia",
        port=8765,
    )


def _ecrire(cfg, jour, evenements):
    dossier = cfg.dossier / "journal"
    dossier.mkdir(parents=True, exist_ok=True)
    with (dossier / f"{jour}.jsonl").open("a", encoding="utf-8") as f:
        for evt in evenements:
            f.write(json.dumps(evt, ensure_ascii=False) + "\n")


def _evt(ts, agent, type, resume, session, detail=None):
    return {"v": 1, "ts": ts, "agent": agent, "session": session, "projet": None,
            "type": type, "resume": resume, "detail": detail, "statut": None}


def test_mission_en_cours_et_terminee(cfg):
    _ecrire(cfg, "2026-12-17", [
        _evt("2026-12-17T18:00:00+01:00", "codex", "delegation", "Claude → Codex : trone-livre", "s1",
             "mode développement, chantier livre"),
        _evt("2026-12-17T18:01:00+01:00", "codex", "action", "pytest", "s1"),
        _evt("2026-12-17T18:06:00+01:00", "codex", "delegation", "Fin : trone-livre (succès)", "s1", "/x/rapport.md"),
        _evt("2026-12-17T18:14:00+01:00", "antigravity", "delegation", "Claude → Antigravity : lot A editorial", "s2",
             "mode recherche, chantier longue-vue"),
        _evt("2026-12-17T18:15:00+01:00", "antigravity", "action", "search_web : mediapipe", "s2"),
        _evt("2026-12-17T18:16:00+01:00", "antigravity", "lecture", "read_file : lot-a.json", "s2"),
        _evt("2026-12-17T18:16:30+01:00", "claude", "action", "autre session", "s3"),
    ])

    resultat = missions(cfg, MAINTENANT)

    [en_cours] = resultat["en_cours"]
    assert en_cours["agent"] == "antigravity"
    assert en_cours["titre"] == "lot A editorial"
    assert en_cours["chantier"] == "longue-vue"
    assert en_cours["mode"] == "recherche"
    assert en_cours["duree_s"] == 6 * 60
    assert en_cours["actions"] == 2
    assert en_cours["derniere_action"] == "read_file : lot-a.json"
    assert en_cours["derniere_ts"] == "2026-12-17T18:16:00+01:00"

    [terminee] = resultat["terminees"]
    assert terminee["titre"] == "trone-livre"
    assert terminee["resultat"] == "succès"
    assert terminee["duree_s"] == 6 * 60
    assert terminee["actions"] == 1


def test_mission_commencee_hier(cfg):
    _ecrire(cfg, "2026-12-16", [
        _evt("2026-12-16T23:50:00+01:00", "codex", "delegation", "Claude → Codex : nuit", "s1", "mode développement, chantier x"),
    ])

    [en_cours] = missions(cfg, MAINTENANT)["en_cours"]
    assert en_cours["duree_s"] == int(timedelta(hours=18, minutes=30).total_seconds())


def test_terminees_limitees_aux_cinq_plus_recentes(cfg):
    evenements = []
    for i in range(7):
        evenements += [
            _evt(f"2026-12-17T1{i}:00:00+01:00", "codex", "delegation", f"Claude → Codex : t{i}", f"s{i}", "mode x, chantier y"),
            _evt(f"2026-12-17T1{i}:05:00+01:00", "codex", "delegation", f"Fin : t{i} (échec)", f"s{i}"),
        ]
    _ecrire(cfg, "2026-12-17", evenements)

    terminees = missions(cfg, MAINTENANT)["terminees"]
    assert [m["titre"] for m in terminees] == ["t6", "t5", "t4", "t3", "t2"]
    assert terminees[0]["resultat"] == "échec"


def test_journal_absent_ou_ligne_illisible(cfg):
    assert missions(cfg, MAINTENANT) == {"en_cours": [], "terminees": []}
    dossier = cfg.dossier / "journal"
    dossier.mkdir(parents=True)
    (dossier / "2026-12-17.jsonl").write_text("pas du json\n", encoding="utf-8")
    assert missions(cfg, MAINTENANT) == {"en_cours": [], "terminees": []}
