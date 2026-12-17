import json
from pathlib import Path

import pytest

from moniteur.traducteurs import Contexte, TraducteurAgy, TraducteurCodex, traduire_codex

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def ctx_codex():
    return Contexte(agent="codex", session="s1", projet="labo-moniteur")


@pytest.fixture
def ctx_agy():
    return Contexte(agent="antigravity", session="s2", projet="labo-moniteur")


def _rejouer(traducteur, fichier: str) -> list[dict]:
    evenements = []
    for ligne in (FIXTURES / fichier).read_text(encoding="utf-8").splitlines():
        evenements.extend(traducteur.traduire(json.loads(ligne)))
    return evenements


def test_codex_fixture(ctx_codex):
    traducteur = TraducteurCodex(ctx_codex)
    evenements = _rejouer(traducteur, "codex.jsonl")
    assert [e["type"] for e in evenements] == ["message", "action", "message"]
    assert evenements[1]["resume"] == "Lance ls"
    assert all(e["agent"] == "codex" and e["session"] == "s1" and e["projet"] == "labo-moniteur" for e in evenements)
    assert traducteur.dernier_message == "La commande `ls` affiche le fichier `a.txt`."
    assert traducteur.jetons == 37573 + 99


def test_codex_commande_entre_guillemets(ctx_codex):
    ligne = {"type": "item.started", "item": {"type": "command_execution", "command": "/bin/zsh -lc 'pytest -q'"}}
    (evt,) = traduire_codex(ligne, ctx_codex)
    assert evt["resume"] == "Lance pytest -q"
    assert evt["detail"] == "pytest -q"


def test_codex_code_sortie_non_nul(ctx_codex):
    ligne = {
        "type": "item.completed",
        "item": {"type": "command_execution", "command": "/bin/zsh -lc pytest", "aggregated_output": "1 failed",
                 "exit_code": 2, "status": "failed"},
    }
    (evt,) = traduire_codex(ligne, ctx_codex)
    assert (evt["type"], evt["resume"]) == ("erreur", "✖ Lance pytest (code 2)")
    assert "1 failed" in evt["detail"]


def test_codex_commande_reussie_silencieuse(ctx_codex):
    ligne = {"type": "item.completed", "item": {"type": "command_execution", "command": "ls", "exit_code": 0}}
    assert traduire_codex(ligne, ctx_codex) == []


def test_codex_file_change(ctx_codex):
    ligne = {"type": "item.completed", "item": {"type": "file_change",
             "changes": [{"path": "/x/a.py", "kind": "update"}, {"path": "/x/b.py", "kind": "add"}]}}
    (evt,) = traduire_codex(ligne, ctx_codex)
    assert (evt["type"], evt["resume"]) == ("action", "Modifie a.py, b.py")
    assert evt["detail"] == "/x/a.py\n/x/b.py"


def test_codex_message_long_tronque(ctx_codex):
    texte = "mot " * 100
    ligne = {"type": "item.completed", "item": {"type": "agent_message", "text": texte}}
    (evt,) = traduire_codex(ligne, ctx_codex)
    assert len(evt["resume"]) <= 200
    assert evt["detail"] == texte.strip()


def test_codex_ligne_inconnue(ctx_codex):
    assert traduire_codex({"type": "thread.started", "thread_id": "x"}, ctx_codex) == []
    assert traduire_codex({"pas": "de type"}, ctx_codex) == []


def test_agy_fixture(ctx_agy):
    traducteur = TraducteurAgy(ctx_agy)
    evenements = _rejouer(traducteur, "agy.jsonl")
    actions = [e for e in evenements if e["type"] == "action"]
    messages = [e for e in evenements if e["type"] == "message"]
    assert [a["resume"] for a in actions] == ["run_command : ls"]
    assert len(messages) == 1
    assert messages[0]["detail"].startswith("Le répertoire courant contient")
    assert traducteur.dernier_message.startswith("Le répertoire courant contient")
    assert traducteur.jetons > 0
    assert all(e["agent"] == "antigravity" for e in evenements)


def test_agy_commande_en_echec(ctx_agy):
    ligne = {"event": "step_update", "step_update": {"step_index": 4, "state": "DONE", "step_type": "tool",
             "tool_name": "run_command", "tool_info": {"name": "run_command", "parameters": {"CommandLine": "pytest"},
             "output": "Command exited with code 1.\n\nCommand output:\n1 failed"}}}
    (evt,) = TraducteurAgy(ctx_agy).traduire(ligne)
    assert (evt["type"], evt["resume"]) == ("erreur", "✖ run_command : pytest")


def test_agy_outil_sans_commande(ctx_agy):
    ligne = {"event": "step_update", "step_update": {"step_index": 2, "state": "DONE", "step_type": "tool",
             "tool_name": "view_file", "tool_info": {"name": "view_file", "parameters": {"AbsolutePath": "/x/a.py"}}}}
    (evt,) = TraducteurAgy(ctx_agy).traduire(ligne)
    assert evt["resume"] == "view_file : /x/a.py"


def test_agy_outil_actif_ignore(ctx_agy):
    ligne = {"event": "step_update", "step_update": {"step_index": 2, "state": "ACTIVE", "step_type": "tool",
             "tool_name": "run_command", "tool_info": {"parameters": {"CommandLine": "ls"}}}}
    assert TraducteurAgy(ctx_agy).traduire(ligne) == []


def test_agy_ligne_inconnue(ctx_agy):
    assert TraducteurAgy(ctx_agy).traduire({"event": "bizarre"}) == []
    assert TraducteurAgy(ctx_agy).traduire({}) == []


def test_agy_commande_refusee(ctx_agy):
    """Flux réel (2026-12-18) : commande hors liste blanche → Antigravity annule tout, statut SUCCESS, réponse vide."""
    traducteur = TraducteurAgy(ctx_agy)
    evenements = _rejouer(traducteur, "agy-refus.jsonl")
    assert traducteur.refus == ["ls && mkdir sousdossier"]
    assert traducteur.dernier_message == ""
    erreurs = [e for e in evenements if e["type"] == "erreur"]
    assert [e["resume"] for e in erreurs] == ["✖ refusé : run_command : ls && mkdir sousdossier"]


def test_agy_refus_sans_etape_visible(ctx_agy):
    traducteur = TraducteurAgy(ctx_agy)
    traducteur.traduire({"event": "result", "result": {"status": "SUCCESS", "response": "",
                         "denied_actions": [{"action": "command", "display_name": "Bash"}]}})
    assert traducteur.refus == ["Bash"]


def test_agy_sans_refus(ctx_agy):
    traducteur = TraducteurAgy(ctx_agy)
    _rejouer(traducteur, "agy.jsonl")
    assert traducteur.refus == []
