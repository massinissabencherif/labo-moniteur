import json
import time
from datetime import date
from pathlib import Path

import pytest
from conftest import git

from moniteur.delegue import Resultat, analyser_delai, deleguer, main
from moniteur.journal import fichier_du_jour

FAUX = Path(__file__).parent / "faux_agent.py"


@pytest.fixture(autouse=True)
def faux_agents(monkeypatch):
    FAUX.chmod(0o755)
    monkeypatch.setenv("LABO_IA_CODEX", str(FAUX))
    monkeypatch.setenv("LABO_IA_AGY", str(FAUX))
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_MODE", "ok")
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_FORMAT", "codex")


@pytest.fixture
def consigne(tmp_path):
    fichier = tmp_path / "consigne.md"
    fichier.write_text("Écris bonjour.txt.\n", encoding="utf-8")
    return fichier


def _journal(cfg):
    chemin = fichier_du_jour(date.today().isoformat(), cfg)
    return [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines()] if chemin.exists() else []


def _deleguer(cfg, consigne, depot=None, agent="codex", titre="essai", **options):
    defauts = {"lecture": False, "recherche": False, "depuis": None, "effort": "low", "delai_s": 60}
    return deleguer(agent, "test", titre, consigne, depot=depot, cfg=cfg, **{**defauts, **options})


def test_developpement_bout_en_bout(depot, cfg_labo, consigne):
    resultat = _deleguer(cfg_labo, consigne, depot)
    assert isinstance(resultat, Resultat) and resultat.ok
    assert resultat.branche == "ia/codex/essai"
    assert git(depot, "show", "ia/codex/essai:bonjour.txt") == "bonjour"
    dossier = resultat.rapport.parent
    assert dossier.parent == cfg_labo.hub / "delegations" / "test"
    assert dossier.name.endswith("-codex-essai")
    rapport = resultat.rapport.read_text(encoding="utf-8")
    assert "bonjour.txt" in rapport and "succès" in rapport
    assert "La commande `ls` affiche le fichier `a.txt`." in rapport
    assert (dossier / "consigne.md").read_text(encoding="utf-8") == "Écris bonjour.txt.\n"
    notes = (cfg_labo.hub / "delegations" / "test" / "notes-equipe.md").read_text(encoding="utf-8")
    assert "— Codex (essai)" in notes and "Le fichier bonjour.txt est prêt." in notes
    journal = _journal(cfg_labo)
    assert journal[0]["type"] == "delegation" and journal[0]["resume"] == "Claude → Codex : essai"
    assert (journal[1]["type"], journal[1]["statut"]) == ("statut", "actif")
    assert any(e["type"] == "action" and e["resume"] == "Lance ls" for e in journal)
    assert (journal[-1]["type"], journal[-1]["statut"]) == ("statut", "inactif")
    assert all(e["agent"] == "codex" for e in journal)
    assert not (cfg_labo.dossier / "clones" / "mon-projet-essai").exists()


def test_relais_depuis_autre_agent(depot, cfg_labo, consigne, monkeypatch):
    assert _deleguer(cfg_labo, consigne, depot).ok
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_FORMAT", "agy")
    resultat = _deleguer(cfg_labo, consigne, depot, agent="antigravity", titre="relecture-essai",
                         lecture=True, depuis="ia/codex/essai")
    assert resultat.ok and resultat.branche is None
    relais = [e for e in _journal(cfg_labo) if e["agent"] == "antigravity" and e["type"] == "delegation"]
    assert relais[0]["resume"] == "Codex → Antigravity : relecture-essai"
    assert "ia/antigravity/relecture-essai" not in git(depot, "branch", "--list")
    assert "Le répertoire courant contient" in resultat.rapport.read_text(encoding="utf-8")


def test_recherche(cfg_labo, consigne, monkeypatch):
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_FORMAT", "agy")
    resultat = _deleguer(cfg_labo, consigne, agent="antigravity", titre="flux rss", recherche=True)
    assert resultat.ok and resultat.branche is None
    assert resultat.rapport.parent.name.endswith("-antigravity-flux-rss")


def test_echec_agent(depot, cfg_labo, consigne, monkeypatch):
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_MODE", "echec")
    resultat = _deleguer(cfg_labo, consigne, depot)
    assert not resultat.ok and resultat.branche is None
    rapport = resultat.rapport.read_text(encoding="utf-8")
    assert "échec" in rapport and "erreur simulée" in rapport
    clone = cfg_labo.dossier / "clones" / "mon-projet-essai"
    assert clone.is_dir() and str(clone) in rapport
    assert (_journal(cfg_labo)[-1]["type"], _journal(cfg_labo)[-1]["statut"]) == ("statut", "inactif")
    assert "ia/codex/essai" not in git(depot, "branch", "--list")


def test_delai_depasse(depot, cfg_labo, consigne, monkeypatch):
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_MODE", "dort")
    base = git(depot, "rev-parse", "main")
    debut = time.monotonic()
    resultat = _deleguer(cfg_labo, consigne, depot, delai_s=2)
    assert time.monotonic() - debut < 10
    assert not resultat.ok
    assert "délai" in resultat.rapport.read_text(encoding="utf-8")
    assert (_journal(cfg_labo)[-1]["type"], _journal(cfg_labo)[-1]["statut"]) == ("statut", "inactif")
    assert (cfg_labo.dossier / "clones" / "mon-projet-essai").is_dir()
    assert git(depot, "rev-parse", "main") == base


def test_erreur_interne_pendant_la_delegation(depot, cfg_labo, consigne, monkeypatch):
    import moniteur.delegue as delegue

    def traduction_cassee(self, ligne):
        raise RuntimeError("flux inattendu")

    monkeypatch.setattr(delegue.TraducteurCodex, "traduire", traduction_cassee)
    resultat = _deleguer(cfg_labo, consigne, depot)
    assert not resultat.ok and resultat.branche is None
    rapport = resultat.rapport.read_text(encoding="utf-8")
    assert "erreur interne" in rapport and "flux inattendu" in rapport
    journal = _journal(cfg_labo)
    assert (journal[-1]["type"], journal[-1]["statut"]) == ("statut", "inactif")
    assert not list((cfg_labo.dossier / "tmp").glob("*"))


def test_journal_indisponible_ne_bloque_pas(depot, cfg_labo, consigne, monkeypatch):
    import moniteur.delegue as delegue

    def ecrire_impossible(evt, cfg):
        raise OSError("disque plein")

    monkeypatch.setattr(delegue, "ecrire", ecrire_impossible)
    resultat = _deleguer(cfg_labo, consigne, depot)
    assert resultat.rapport.is_file()


def test_main_modifie_pendant_la_delegation(depot, cfg_labo, consigne, monkeypatch):
    import moniteur.delegue as delegue

    original = delegue.finaliser

    def finaliser_et_modifier_main(espace):
        (depot / "intrus.txt").write_text("!\n", encoding="utf-8")
        git(depot, "add", "intrus.txt")
        git(depot, "commit", "-q", "-m", "intrus")
        return original(espace)

    monkeypatch.setattr(delegue, "finaliser", finaliser_et_modifier_main)
    resultat = _deleguer(cfg_labo, consigne, depot)
    assert not resultat.ok
    assert any(e["type"] == "erreur" and "main a été modifié" in e["resume"] for e in _journal(cfg_labo))


def test_rapport_masque(depot, cfg_labo, tmp_path):
    consigne = tmp_path / "secrete.md"
    consigne.write_text("Utilise la clé sk-abcdefghijklmnopqrstuvwx\n", encoding="utf-8")
    resultat = _deleguer(cfg_labo, consigne, depot)
    for fichier in ("consigne.md", "rapport.md"):
        assert "sk-abcdefghijklmnopqrstuvwx" not in (resultat.rapport.parent / fichier).read_text(encoding="utf-8")


def test_deux_delegations_meme_minute(depot, cfg_labo, consigne):
    premiere = _deleguer(cfg_labo, consigne, depot)
    seconde = _deleguer(cfg_labo, consigne, depot)
    assert premiere.rapport.parent != seconde.rapport.parent
    assert seconde.branche == "ia/codex/essai-2"


@pytest.mark.parametrize("chantier", ["../../../.ssh", "a/b", "", ".cache", "Moniteur!"])
def test_chantier_invalide_refuse(depot, cfg_labo, consigne, chantier):
    with pytest.raises(SystemExit) as erreur:
        deleguer("codex", chantier, "t", consigne, depot=depot, lecture=False, recherche=False, depuis=None,
                 effort="low", delai_s=60, cfg=cfg_labo)
    assert erreur.value.code == 2
    assert not (cfg_labo.hub / "delegations").exists()


def test_consigne_masquee_pour_l_agent(depot, cfg_labo, tmp_path, monkeypatch):
    trace = tmp_path / "prompt-recu.txt"
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_TRACE", str(trace))
    consigne = tmp_path / "secrete.md"
    consigne.write_text("Utilise token=abc123secret pour le test\n", encoding="utf-8")
    _deleguer(cfg_labo, consigne, depot)
    recu = trace.read_text(encoding="utf-8")
    assert "abc123secret" not in recu and "‹masqué›" in recu


@pytest.mark.parametrize(
    "arguments",
    [
        ["codex", "--chantier", "c", "--titre", "t", "--consigne", "c.md"],
        ["codex", "--chantier", "c", "--titre", "t", "--consigne", "c.md", "--repo", ".", "--recherche"],
        ["codex", "--chantier", "c", "--titre", "t", "--consigne", "c.md", "--recherche", "--lecture"],
        ["gemini", "--chantier", "c", "--titre", "t", "--consigne", "c.md", "--recherche"],
    ],
)
def test_modes_exclusifs(arguments):
    with pytest.raises(SystemExit) as erreur:
        main(arguments)
    assert erreur.value.code == 2


def test_main_bout_en_bout(depot, cfg_labo, consigne, monkeypatch, capsys):
    monkeypatch.setenv("LABO_IA_DIR", str(cfg_labo.dossier))
    cfg_labo.dossier.mkdir(parents=True, exist_ok=True)
    (cfg_labo.dossier / "config.toml").write_text(f'hub = "{cfg_labo.hub}"\n', encoding="utf-8")
    code = main(["codex", "--chantier", "test", "--titre", "cli", "--consigne", str(consigne), "--repo", str(depot),
                 "--effort", "low", "--delai", "1m"])
    assert code == 0
    assert "rapport.md" in capsys.readouterr().out


@pytest.mark.parametrize("texte,secondes", [("30m", 1800), ("90s", 90), ("1h", 3600)])
def test_analyser_delai(texte, secondes):
    assert analyser_delai(texte) == secondes


def test_analyser_delai_invalide():
    with pytest.raises(ValueError):
        analyser_delai("demain")


def test_commande_refusee_par_antigravity_est_un_echec(depot, cfg_labo, consigne, monkeypatch):
    """Antigravity annule sa session sur une commande refusée mais sort avec le code 0 (constaté le 2026-12-17)."""
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_FORMAT", "agy-refus")
    resultat = _deleguer(cfg_labo, consigne, depot, agent="antigravity")
    assert not resultat.ok and resultat.branche is None
    rapport = resultat.rapport.read_text(encoding="utf-8")
    assert "échec : commande refusée (hors liste blanche) : ls && mkdir sousdossier" in rapport
    assert "ia/antigravity/essai" not in git(depot, "branch", "--list")
    assert (cfg_labo.dossier / "clones" / "mon-projet-essai").is_dir()
    assert any(e["type"] == "erreur" and "refusé" in e["resume"] for e in _journal(cfg_labo))


@pytest.mark.parametrize("agent", ["codex", "antigravity"])
def test_delegation_sans_compte_rendu_est_un_echec(depot, cfg_labo, consigne, monkeypatch, agent):
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_FORMAT", "muet")
    resultat = _deleguer(cfg_labo, consigne, depot, agent=agent)
    assert not resultat.ok and resultat.branche is None
    assert "échec : l'agent n'a rendu aucun compte rendu" in resultat.rapport.read_text(encoding="utf-8")


def test_developpement_sans_changement_ne_laisse_pas_de_branche(depot, cfg_labo, consigne, monkeypatch):
    """L'agent rend compte sans rien modifier (ex. il refuse lui-même une commande) : rien à relire."""
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_MODE", "rien")
    resultat = _deleguer(cfg_labo, consigne, depot)
    assert resultat.ok and resultat.branche is None
    assert "ia/codex/essai" not in git(depot, "branch", "--list")
    assert "| Branche | — (aucun changement) |" in resultat.rapport.read_text(encoding="utf-8")


def test_resultat_json_lisible_par_une_machine(depot, cfg_labo, consigne):
    """L'Atelier lit resultat.json plutôt que le rapport Markdown."""
    resultat = _deleguer(cfg_labo, consigne, depot)
    donnees = json.loads((resultat.rapport.parent / "resultat.json").read_text(encoding="utf-8"))
    assert donnees["ok"] is True and donnees["raison"] is None
    assert donnees["branche"] == "ia/codex/essai" and donnees["agent"] == "codex" and donnees["mode"] == "developpement"
    assert isinstance(donnees["duree_s"], int) and isinstance(donnees["jetons"], int)
    assert donnees["rapport"] == "rapport.md"


def test_resultat_json_en_echec(depot, cfg_labo, consigne, monkeypatch):
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_MODE", "echec")
    resultat = _deleguer(cfg_labo, consigne, depot)
    donnees = json.loads((resultat.rapport.parent / "resultat.json").read_text(encoding="utf-8"))
    assert donnees["ok"] is False and "code 1" in donnees["raison"] and donnees["branche"] is None


def test_arret_par_sigterm_produit_un_rapport_et_ferme_la_session(depot, cfg_labo, consigne, monkeypatch, tmp_path):
    """Une délégation arrêtée (SIGTERM) écrit un rapport d'échec et marque la session inactive dans le journal."""
    import os, signal, subprocess, sys
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_MODE", "dort")
    script = tmp_path / "lancer.py"
    script.write_text(
        "from pathlib import Path\nfrom moniteur.delegue import deleguer\nfrom moniteur.config import Config\n"
        f"cfg = Config(dossier=Path({str(cfg_labo.dossier)!r}), hub=Path({str(cfg_labo.hub)!r}),"
        f" racines=tuple(Path(r) for r in {[str(r) for r in cfg_labo.racines]!r}), projet_courant='veille-ia', port=8765)\n"
        f"deleguer('codex', 'test', 'arret', Path({str(consigne)!r}), depot=Path({str(depot)!r}), lecture=False,"
        " recherche=False, depuis=None, effort='low', delai_s=600, cfg=cfg)\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    proc = subprocess.Popen([sys.executable, str(script)], env=env)
    dossier = cfg_labo.hub / "delegations" / "test"
    for _ in range(100):
        time.sleep(0.1)
        if any(e.get("statut") == "actif" for e in _journal(cfg_labo)):
            break
    proc.send_signal(signal.SIGTERM)
    proc.wait(timeout=20)
    rapport = next(dossier.glob("*-codex-arret/rapport.md")).read_text(encoding="utf-8")
    assert "échec : arrêtée" in rapport
    assert _journal(cfg_labo)[-1]["statut"] == "inactif"


def test_modele_refuse_pour_codex_et_valide_pour_agy():
    with pytest.raises(SystemExit):
        main(["codex", "--chantier", "x", "--titre", "t", "--consigne", "c.md", "--recherche", "--modele", "claude-opus-5-5-high"])
    with pytest.raises(SystemExit):
        main(["antigravity", "--chantier", "x", "--titre", "t", "--consigne", "c.md", "--recherche", "--modele", "rm -rf"])


def test_agent_muet_arrete_sans_attendre_le_delai(depot, cfg_labo, consigne, monkeypatch):
    """Un agent qui n'écrit plus rien pendant `silence_s` est arrêté (cas réel : Mac en veille, session figée)."""
    monkeypatch.setenv("LABO_IA_AGENT_FAUX_MODE", "dort")
    debut = time.monotonic()
    resultat = _deleguer(cfg_labo, consigne, depot, delai_s=600, silence_s=2)
    assert time.monotonic() - debut < 15
    assert not resultat.ok
    assert "sans nouvelles" in resultat.rapport.read_text(encoding="utf-8")
    assert _journal(cfg_labo)[-1]["statut"] == "inactif"


def test_silence_invalide_refuse():
    with pytest.raises(SystemExit):
        main(["codex", "--chantier", "x", "--titre", "t", "--consigne", "c.md", "--recherche", "--silence", "0s"])
