import json
import os
from pathlib import Path

import pytest

from moniteur import usage as module_usage
from moniteur.usage import lire_usage_antigravity, lire_usage_codex, usage_stagiaires

MAINTENANT = 1_797_500_000.0  # 2026-12-17 (époque Unix)


def _evenement(rate_limits, ts="2026-12-17T17:30:00.000Z"):
    return json.dumps({"timestamp": ts, "type": "event_msg",
                       "payload": {"type": "token_count", "info": None, "rate_limits": rate_limits}})


def _limites(p5=54.0, r5=MAINTENANT + 3600, p7=13.0, r7=MAINTENANT + 86400):
    return {"limit_id": "codex",
            "primary": {"used_percent": p5, "window_minutes": 300, "resets_at": r5},
            "secondary": {"used_percent": p7, "window_minutes": 10080, "resets_at": r7}}


def _session(racine: Path, nom: str, lignes: list[str], mtime: float) -> Path:
    chemin = racine / "2026" / "12" / "17" / nom
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    os.utime(chemin, (mtime, mtime))
    return chemin


def test_codex_derniere_session_dernier_releve(tmp_path):
    _session(tmp_path, "ancienne.jsonl", [_evenement(_limites(p5=99.0))], MAINTENANT - 500)
    _session(tmp_path, "recente.jsonl", [
        _evenement(_limites(p5=10.0)),
        json.dumps({"type": "event_msg", "payload": {"type": "agent_message"}}),
        _evenement(_limites(p5=54.0, p7=13.0), ts="2026-12-17T17:31:00.000Z"),
    ], MAINTENANT - 10)

    resultat = lire_usage_codex(tmp_path, MAINTENANT)

    assert resultat["releve"] == "2026-12-17T17:31:00.000Z"
    assert [f["nom"] for f in resultat["fenetres"]] == ["5 h", "7 j"]
    assert resultat["fenetres"][0]["utilise"] == 54.0
    assert resultat["fenetres"][1]["utilise"] == 13.0
    assert resultat["fenetres"][0]["reinitialise_a"] == MAINTENANT + 3600


def test_codex_fenetre_reinitialisee(tmp_path):
    _session(tmp_path, "s.jsonl", [_evenement(_limites(p5=80.0, r5=MAINTENANT - 1))], MAINTENANT)

    fenetre = lire_usage_codex(tmp_path, MAINTENANT)["fenetres"][0]

    assert fenetre["utilise"] == 0.0
    assert fenetre["reinitialisee"] is True


def test_codex_ignore_session_sans_releve(tmp_path):
    _session(tmp_path, "avec.jsonl", [_evenement(_limites(p5=20.0))], MAINTENANT - 100)
    _session(tmp_path, "sans.jsonl", [json.dumps({"type": "session_meta"})], MAINTENANT - 1)

    assert lire_usage_codex(tmp_path, MAINTENANT)["fenetres"][0]["utilise"] == 20.0


@pytest.mark.parametrize("contenu", [None, "pas du json\n", _evenement(None) + "\n"])
def test_codex_absent_ou_illisible(tmp_path, contenu):
    if contenu is not None:
        (tmp_path / "2026/12/17").mkdir(parents=True)
        (tmp_path / "2026/12/17/s.jsonl").write_text(contenu, encoding="utf-8")

    assert lire_usage_codex(tmp_path, MAINTENANT) is None


SORTIE_AGY = (
    "Gemini Models\tWeekly Limit Remaining\t94%\t2026-12-22T18:06:05Z\n"
    "Gemini Models\tFive Hour Limit Remaining\t98%\t2026-12-17T20:45:54Z\n"
    "Claude and GPT models\tWeekly Limit Remaining\t100%\t\n"
    "Claude and GPT models\tFive Hour Limit Remaining\t100%\n"
)


def test_antigravity_converti_en_consomme():
    resultat = lire_usage_antigravity(lambda: SORTIE_AGY)

    groupes = {g["nom"]: g for g in resultat["groupes"]}
    assert list(groupes) == ["Gemini", "Claude et GPT"]
    gemini = {f["nom"]: f for f in groupes["Gemini"]["fenetres"]}
    assert gemini["5 h"]["utilise"] == 2.0
    assert gemini["7 j"]["utilise"] == 6.0
    assert gemini["5 h"]["reinitialise_a"] == "2026-12-17T20:45:54Z"
    autres = {f["nom"]: f for f in groupes["Claude et GPT"]["fenetres"]}
    assert autres["5 h"]["utilise"] == 0.0
    assert autres["7 j"]["reinitialise_a"] is None


@pytest.mark.parametrize("comportement", ["vide", "erreur", "illisible"])
def test_antigravity_indisponible(comportement):
    def executer():
        if comportement == "erreur":
            raise OSError("agy introuvable")
        return "" if comportement == "vide" else "rien d'utile ici\n"

    assert lire_usage_antigravity(executer) is None


def test_usage_stagiaires_cache_antigravity(tmp_path, monkeypatch):
    appels = []

    def executer():
        appels.append(1)
        return SORTIE_AGY

    monkeypatch.setattr(module_usage, "_CACHE", {})
    instants = iter([1000.0, 1030.0, 1061.0])
    monkeypatch.setattr(module_usage.time, "time", lambda: next(instants))

    for _ in range(3):
        resultat = usage_stagiaires(sessions_codex=tmp_path, executer_agy=executer)

    assert len(appels) == 2  # 1000 → lu ; 1030 → cache ; 1061 → relu (> 60 s)
    assert resultat["codex"] is None
    assert resultat["antigravity"]["groupes"][0]["nom"] == "Gemini"
