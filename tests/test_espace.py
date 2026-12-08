from conftest import git

from moniteur.espace import (
    copier_equipe,
    finaliser,
    lire_a_transmettre,
    main_intact,
    nettoyer,
    preparer_espace,
)


def test_clone_sans_remote(depot, cfg_labo):
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    assert espace.dossier == cfg_labo.dossier / "clones" / "mon-projet-x"
    assert git(espace.dossier, "remote") == ""
    assert git(espace.dossier, "branch", "--show-current") == "ia/codex/x"
    assert espace.branche == "ia/codex/x"
    assert espace.base_main == git(depot, "rev-parse", "main")
    assert git(espace.dossier, "config", "commit.gpgsign") == "false"


def test_slug_deja_pris(depot, cfg_labo):
    premier = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    second = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    assert premier.branche == "ia/codex/x"
    assert second.branche == "ia/codex/x-2"
    assert second.dossier.name == "mon-projet-x-2"


def test_slug_pris_par_une_branche_du_depot(depot, cfg_labo):
    git(depot, "branch", "ia/codex/x")
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    assert espace.branche == "ia/codex/x-2"


def test_depuis_branche(depot, cfg_labo):
    git(depot, "switch", "-q", "-c", "ia/codex/x")
    (depot / "code.py").write_text("print('codex')\n", encoding="utf-8")
    git(depot, "add", "code.py")
    git(depot, "commit", "-q", "-m", "travail de codex")
    git(depot, "switch", "-q", "main")
    espace = preparer_espace("relecture", "antigravity", "relire-x", cfg_labo, depot, depuis="ia/codex/x")
    assert (espace.dossier / "code.py").is_file()
    assert espace.branche == "ia/antigravity/relire-x"


def test_finaliser_rapatrie(depot, cfg_labo):
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    (espace.dossier / "nouveau.py").write_text("x = 1\n", encoding="utf-8")
    stat = finaliser(espace)
    assert "nouveau.py" in stat
    assert git(depot, "rev-parse", "--verify", "ia/codex/x")
    assert git(depot, "show", "ia/codex/x:nouveau.py") == "x = 1"
    assert git(depot, "rev-parse", "main") == espace.base_main
    assert main_intact(espace)


def test_finaliser_diff_depuis_le_point_de_depart(depot, cfg_labo):
    git(depot, "switch", "-q", "-c", "construction")
    (depot / "deja_fait.py").write_text("x = 0\n", encoding="utf-8")
    git(depot, "add", "deja_fait.py")
    git(depot, "commit", "-q", "-m", "travail existant sur construction")
    git(depot, "switch", "-q", "main")
    espace = preparer_espace("developpement", "codex", "y", cfg_labo, depot, depuis="construction")
    (espace.dossier / "nouveau.py").write_text("y = 1\n", encoding="utf-8")
    stat = finaliser(espace)
    assert "nouveau.py" in stat
    assert "deja_fait.py" not in stat
    assert main_intact(espace)


def test_finaliser_utilise_le_message_de_l_agent(depot, cfg_labo):
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    (espace.dossier / "nouveau.py").write_text("x = 1\n", encoding="utf-8")
    (espace.dossier / ".equipe").mkdir()
    (espace.dossier / ".equipe" / "message-commit.txt").write_text("\nAvancées : commits\n\ndétail\n", encoding="utf-8")
    (espace.dossier / ".git" / "info" / "exclude").write_text(".equipe/\n", encoding="utf-8")
    finaliser(espace)
    assert git(depot, "log", "-1", "--format=%s", "ia/codex/x") == "Avancées : commits"


def test_finaliser_garde_le_travail_commite_par_l_agent(depot, cfg_labo):
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    (espace.dossier / "a.py").write_text("a = 1\n", encoding="utf-8")
    git(espace.dossier, "add", "a.py")
    git(espace.dossier, "commit", "-q", "-m", "commit de l'agent")
    finaliser(espace)
    assert git(depot, "show", "ia/codex/x:a.py") == "a = 1"


def test_finaliser_n_execute_pas_les_hooks_de_l_agent(depot, cfg_labo, tmp_path):
    temoin = tmp_path / "pirate-hook"
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    for nom in ("pre-commit", "post-commit", "commit-msg", "post-checkout"):
        hook = espace.dossier / ".git" / "hooks" / nom
        hook.write_text(f"#!/bin/sh\ntouch {temoin}\n", encoding="utf-8")
        hook.chmod(0o755)
    (espace.dossier / "nouveau.py").write_text("x = 1\n", encoding="utf-8")
    finaliser(espace)
    assert not temoin.exists()
    assert git(depot, "show", "ia/codex/x:nouveau.py") == "x = 1"


def test_finaliser_ignore_la_config_git_de_l_agent(depot, cfg_labo, tmp_path):
    temoin = tmp_path / "pirate-config"
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    git(espace.dossier, "config", "core.fsmonitor", f"touch {temoin}; true")
    git(espace.dossier, "config", "filter.pirate.clean", f"touch {temoin}; cat")
    (espace.dossier / ".gitattributes").write_text("*.py filter=pirate\n", encoding="utf-8")
    (espace.dossier / "nouveau.py").write_text("x = 1\n", encoding="utf-8")
    finaliser(espace)
    assert not temoin.exists()


def test_finaliser_ne_suit_pas_les_liens(depot, cfg_labo, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("cle privee\n", encoding="utf-8")
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    (espace.dossier / "vol.txt").symlink_to(secret)
    (espace.dossier / "normal.txt").write_text("ok\n", encoding="utf-8")
    finaliser(espace)
    fichiers = git(depot, "ls-tree", "-r", "--name-only", "ia/codex/x").splitlines()
    assert "normal.txt" in fichiers and "vol.txt" not in fichiers


def test_finaliser_propage_les_suppressions(depot, cfg_labo):
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    (espace.dossier / "README.md").unlink()
    (espace.dossier / "autre.txt").write_text("y\n", encoding="utf-8")
    finaliser(espace)
    fichiers = git(depot, "ls-tree", "-r", "--name-only", "ia/codex/x").splitlines()
    assert "README.md" not in fichiers and "autre.txt" in fichiers


def test_fichiers_de_transmission_lus_prudemment(cfg_labo, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("cle privee\n", encoding="utf-8")
    espace = preparer_espace("recherche", "antigravity", "r", cfg_labo)
    (espace.dossier / ".equipe").mkdir()
    (espace.dossier / ".equipe" / "a-transmettre.md").symlink_to(secret)
    assert lire_a_transmettre(espace) is None
    (espace.dossier / ".equipe" / "a-transmettre.md").unlink()
    (espace.dossier / ".equipe" / "a-transmettre.md").write_text("x" * 200_000, encoding="utf-8")
    assert lire_a_transmettre(espace) is None
    nettoyer(espace)


def test_main_modifie_detecte(depot, cfg_labo):
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    (depot / "intrus.txt").write_text("!\n", encoding="utf-8")
    git(depot, "add", "intrus.txt")
    git(depot, "commit", "-q", "-m", "modification de main")
    assert not main_intact(espace)


def test_relecture_ne_rapatrie_rien(depot, cfg_labo):
    espace = preparer_espace("relecture", "antigravity", "r", cfg_labo, depot)
    (espace.dossier / "note.txt").write_text("avis\n", encoding="utf-8")
    assert finaliser(espace) == ""
    assert "ia/antigravity/r" not in git(depot, "branch", "--list")


def test_equipe_exclue(depot, cfg_labo, tmp_path):
    chantier = tmp_path / "hub" / "delegations" / "c"
    chantier.mkdir(parents=True)
    (chantier / "notes-equipe.md").write_text("# notes\n", encoding="utf-8")
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    copier_equipe(espace, chantier)
    assert (espace.dossier / ".equipe" / "notes-equipe.md").read_text(encoding="utf-8") == "# notes\n"
    assert git(espace.dossier, "status", "--porcelain") == ""


def test_equipe_chantier_absent(depot, cfg_labo, tmp_path):
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    copier_equipe(espace, tmp_path / "inexistant")
    assert (espace.dossier / ".equipe").is_dir()


def test_a_transmettre(cfg_labo):
    espace = preparer_espace("recherche", "antigravity", "r", cfg_labo)
    assert lire_a_transmettre(espace) is None
    (espace.dossier / ".equipe").mkdir(exist_ok=True)
    (espace.dossier / ".equipe" / "a-transmettre.md").write_text("Le flux est /rss.xml\n", encoding="utf-8")
    assert lire_a_transmettre(espace) == "Le flux est /rss.xml\n"
    nettoyer(espace)


def test_recherche_dossier_vide(cfg_labo):
    espace = preparer_espace("recherche", "antigravity", "r", cfg_labo)
    assert espace.dossier.is_dir() and list(espace.dossier.iterdir()) == []
    assert (espace.branche, espace.depot, espace.base_main) == (None, None, None)
    assert finaliser(espace) == ""
    assert main_intact(espace)
    nettoyer(espace)
    assert not espace.dossier.exists()


def test_mode_inconnu(cfg_labo, depot):
    import pytest

    with pytest.raises(ValueError):
        preparer_espace("sieste", "codex", "x", cfg_labo, depot)
    with pytest.raises(ValueError):
        preparer_espace("developpement", "codex", "x", cfg_labo, None)


def test_equipe_ne_suit_pas_les_liens(depot, cfg_labo, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("cle privee\n", encoding="utf-8")
    chantier = tmp_path / "hub" / "delegations" / "c"
    (chantier / "sous").mkdir(parents=True)
    (chantier / "notes-equipe.md").write_text("notes\n", encoding="utf-8")
    (chantier / "lien.txt").symlink_to(secret)
    (chantier / "sous" / "lien-dossier").symlink_to(tmp_path)
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    copier_equipe(espace, chantier)
    equipe = espace.dossier / ".equipe"
    assert (equipe / "notes-equipe.md").is_file()
    assert not (equipe / "lien.txt").exists() and not (equipe / "lien.txt").is_symlink()
    assert not (equipe / "sous" / "lien-dossier").exists()


def test_finaliser_reprend_l_identite_du_depot(depot, cfg_labo):
    git(depot, "config", "user.email", "anonyme@users.noreply.github.com")
    git(depot, "config", "user.name", "Identite Depot")
    espace = preparer_espace("developpement", "codex", "x", cfg_labo, depot)
    (espace.dossier / "nouveau.py").write_text("x = 1\n", encoding="utf-8")
    finaliser(espace)
    assert git(depot, "log", "-1", "--format=%ae|%an|%ce", "ia/codex/x") == (
        "anonyme@users.noreply.github.com|Identite Depot|anonyme@users.noreply.github.com")
