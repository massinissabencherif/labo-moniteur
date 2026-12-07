import io
import json
import time
from datetime import date

import pytest

from moniteur import hook_claude
from moniteur.config import charger_config
from moniteur.hook_claude import evenements_depuis_hook, main
from moniteur.journal import fichier_du_jour


@pytest.fixture
def labo(tmp_path, monkeypatch):
    """Dossier du labo (racine « projet-x ») et configuration pointant dessus."""
    racine = tmp_path / "projet-x"
    (racine / "src").mkdir(parents=True)
    base = tmp_path / ".labo-ia"
    base.mkdir()
    (base / "config.toml").write_text(f'racines = ["{racine}"]\nhub = "{tmp_path / "hub"}"\n', encoding="utf-8")
    monkeypatch.setenv("LABO_IA_DIR", str(base))
    return racine


@pytest.fixture
def cfg(labo):
    return charger_config()


def _payload(labo, evenement, **champs):
    return {"session_id": "sess-1", "cwd": str(labo / "src"), "hook_event_name": evenement, **champs}


def _outil(labo, outil, entree, evenement="PostToolUse", **champs):
    return _payload(labo, evenement, tool_name=outil, tool_input=entree, **champs)


def test_hors_racines(cfg, tmp_path):
    payload = {"session_id": "s", "cwd": str(tmp_path), "hook_event_name": "Stop"}
    assert evenements_depuis_hook(payload, cfg) == []


def test_user_prompt_submit(labo, cfg):
    evts = evenements_depuis_hook(_payload(labo, "UserPromptSubmit", prompt="x" * 500), cfg)
    assert [(e["type"], e["statut"]) for e in evts] == [("statut", "actif"), ("message", None)]
    assert evts[1]["resume"] == "Nouvelle demande"
    assert evts[1]["detail"] == "x" * 200
    assert all(e["agent"] == "claude" and e["projet"] == "projet-x" and e["session"] == "sess-1" for e in evts)


def test_stop(labo, cfg):
    (evt,) = evenements_depuis_hook(_payload(labo, "Stop", last_assistant_message="fini"), cfg)
    assert (evt["type"], evt["statut"]) == ("statut", "attente")


def test_session_end(labo, cfg):
    (evt,) = evenements_depuis_hook(_payload(labo, "SessionEnd", reason="logout"), cfg)
    assert (evt["type"], evt["statut"]) == ("statut", "inactif")


def test_subagent_stop(labo, cfg):
    (evt,) = evenements_depuis_hook(_payload(labo, "SubagentStop", agent_type="Explore"), cfg)
    assert (evt["type"], evt["resume"]) == ("message", "Sous-agent terminé")


def test_bash_avec_description(labo, cfg):
    payload = _outil(labo, "Bash", {"command": "sudo ufw --force enable", "description": "Active le pare-feu UFW"})
    (evt,) = evenements_depuis_hook(payload, cfg)
    assert (evt["type"], evt["resume"], evt["detail"]) == ("action", "Active le pare-feu UFW", "sudo ufw --force enable")


def test_bash_sans_description(labo, cfg):
    (evt,) = evenements_depuis_hook(_outil(labo, "Bash", {"command": "ls"}), cfg)
    assert evt["resume"] == "Lance une commande"


@pytest.mark.parametrize(
    "outil,entree,resume",
    [
        ("Edit", {"file_path": "/a/b/VPS.md"}, "Modifie VPS.md"),
        ("MultiEdit", {"file_path": "/a/b/c.py"}, "Modifie c.py"),
        ("NotebookEdit", {"notebook_path": "/a/n.ipynb"}, "Modifie n.ipynb"),
        ("Write", {"file_path": "/a/b/nouveau.py"}, "Écrit nouveau.py"),
    ],
)
def test_modifications(labo, cfg, outil, entree, resume):
    (evt,) = evenements_depuis_hook(_outil(labo, outil, entree), cfg)
    assert (evt["type"], evt["resume"]) == ("action", resume)
    assert evt["detail"] == next(iter(entree.values()))


@pytest.mark.parametrize(
    "outil,entree,resume",
    [
        ("Read", {"file_path": "/a/b/ROADMAP.md"}, "Lit ROADMAP.md"),
        ("Grep", {"pattern": "TODO", "path": "/a"}, "Cherche « TODO »"),
        ("Glob", {"pattern": "**/*.py"}, "Cherche « **/*.py »"),
        ("LS", {"path": "/a/dossier"}, "Liste dossier"),
    ],
)
def test_lectures(labo, cfg, outil, entree, resume):
    (evt,) = evenements_depuis_hook(_outil(labo, outil, entree), cfg)
    assert (evt["type"], evt["resume"]) == ("lecture", resume)


@pytest.mark.parametrize("outil", ["mcp__claude-artifacts__guide", "Agent", "WebSearch"])
def test_autre_outil(labo, cfg, outil):
    (evt,) = evenements_depuis_hook(_outil(labo, outil, {"q": "x"}), cfg)
    assert (evt["type"], evt["resume"]) == ("action", f"Utilise {outil}")


def test_echec_bash(labo, cfg):
    payload = _outil(
        labo,
        "Bash",
        {"command": "git commit -m x", "description": "Commite le hub"},
        evenement="PostToolUseFailure",
        error="Exit code 128\nerror: gpg failed to sign the data",
        is_interrupt=False,
    )
    (evt,) = evenements_depuis_hook(payload, cfg)
    assert (evt["type"], evt["resume"]) == ("erreur", "✖ Commite le hub")
    assert evt["detail"] == "Exit code 128\ngit commit -m x"


def test_echec_edit(labo, cfg):
    payload = _outil(labo, "Edit", {"file_path": "/a/x.md"}, evenement="PostToolUseFailure", error="String not found")
    (evt,) = evenements_depuis_hook(payload, cfg)
    assert (evt["type"], evt["resume"], evt["detail"]) == ("erreur", "✖ Modifie x.md", "String not found\n/a/x.md")


def test_evenement_inconnu(labo, cfg):
    assert evenements_depuis_hook(_payload(labo, "PreCompact"), cfg) == []


def _lancer_main(monkeypatch, entree: str) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO(entree))
    return main()


def test_main_ecrit_le_journal(labo, cfg, monkeypatch, capsys):
    code = _lancer_main(monkeypatch, json.dumps(_payload(labo, "UserPromptSubmit", prompt="bonjour")))
    assert code == 0
    assert capsys.readouterr().out == ""
    lignes = fichier_du_jour(date.today().isoformat(), cfg).read_text(encoding="utf-8").splitlines()
    assert [json.loads(l)["type"] for l in lignes] == ["statut", "message"]


def test_main_entree_vide(labo, monkeypatch, capsys):
    assert _lancer_main(monkeypatch, "") == 0
    assert capsys.readouterr().out == ""


def test_main_json_invalide(labo, cfg, monkeypatch, capsys):
    assert _lancer_main(monkeypatch, "{pas du json") == 0
    assert capsys.readouterr().out == ""
    assert not (cfg.dossier / "journal").exists()


def test_main_exception_journalisee(labo, cfg, monkeypatch, capsys):
    def explose(*_args, **_kwargs):
        raise OSError("disque plein")

    monkeypatch.setattr(hook_claude, "ecrire", explose)
    assert _lancer_main(monkeypatch, json.dumps(_payload(labo, "Stop"))) == 0
    assert capsys.readouterr().out == ""
    assert "disque plein" in (cfg.dossier / "hook-erreurs.log").read_text(encoding="utf-8")


def test_main_rapide(labo, monkeypatch):
    entree = json.dumps(_outil(labo, "Bash", {"command": "ls", "description": "Liste"}))
    debut = time.perf_counter()
    for _ in range(50):
        assert _lancer_main(monkeypatch, entree) == 0
    assert time.perf_counter() - debut < 2
