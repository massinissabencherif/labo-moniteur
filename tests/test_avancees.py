from dataclasses import replace
from pathlib import Path

from moniteur.avancees import avancees, derniers_commits, progression

from conftest import git


FIXTURES = Path(__file__).parent / "fixtures"


def test_progression_fiche_reelle():
    resultat = progression(FIXTURES / "veille-ia.md")

    assert resultat == {
        "nom": "veille-ia",
        "faites": 0,
        "total": 6,
        "prochaine": "Collecte des 15 sources P1 + rapport OK / KO par source",
    }


def test_progression_etape_faite(tmp_path):
    fiche = tmp_path / "projet.md"
    fiche.write_text(
        "## Étapes\n\n1. [ ] a   \n2. [x] b\n3. [ ] c\n",
        encoding="utf-8",
    )

    assert progression(fiche) == {
        "nom": "projet",
        "faites": 1,
        "total": 3,
        "prochaine": "a",
    }


def test_progression_majuscule_et_tout_coche(tmp_path):
    fiche = tmp_path / "projet.md"
    fiche.write_text(
        "## Étapes\n\n1. [X] première\n2. [x] seconde\n",
        encoding="utf-8",
    )

    assert progression(fiche) == {
        "nom": "projet",
        "faites": 2,
        "total": 2,
        "prochaine": None,
    }


def test_progression_sous_niveau_ignore(tmp_path):
    fiche = tmp_path / "projet.md"
    fiche.write_text(
        "## Étapes\n\n1. [ ] étape\n   1. [ ] sous-étape\n",
        encoding="utf-8",
    )

    assert progression(fiche)["total"] == 1


def test_progression_section_suivante_ignoree(tmp_path):
    fiche = tmp_path / "projet.md"
    fiche.write_text(
        "## Étapes\n\n1. [ ] à faire\n\n## Journal\n\n1. [x] entrée\n",
        encoding="utf-8",
    )

    assert progression(fiche)["total"] == 1
    assert progression(fiche)["faites"] == 0


def test_progression_fiche_absente(tmp_path):
    assert progression(tmp_path / "absente.md") == {
        "nom": "absente",
        "faites": 0,
        "total": 0,
        "prochaine": None,
    }


def _creer_depot(chemin: Path) -> None:
    chemin.mkdir()
    git(chemin, "init", "-q", "-b", "main")


def _committer(chemin: Path, sujet: str, date: str, monkeypatch) -> None:
    fichier = chemin / "historique.txt"
    contenu = fichier.read_text(encoding="utf-8") if fichier.exists() else ""
    fichier.write_text(f"{contenu}{sujet}\n", encoding="utf-8")
    git(chemin, "add", "historique.txt")
    monkeypatch.setenv("GIT_AUTHOR_DATE", date)
    monkeypatch.setenv("GIT_COMMITTER_DATE", date)
    git(chemin, "commit", "-q", "-m", sujet)


def test_commits_ordre_global_et_limite(tmp_path, monkeypatch):
    premier = tmp_path / "premier"
    second = tmp_path / "second"
    _creer_depot(premier)
    _creer_depot(second)
    _committer(premier, "ancien", "2026-01-01T10:00:00+02:00", monkeypatch)
    _committer(second, "intermediaire", "2026-01-01T08:30:00+00:00", monkeypatch)
    _committer(premier, "recent", "2026-01-01T10:00:00+01:00", monkeypatch)

    resultat = derniers_commits([premier, second], n=2)

    assert [commit["sujet"] for commit in resultat] == ["recent", "intermediaire"]
    assert [commit["depot"] for commit in resultat] == ["premier", "second"]
    assert len(resultat) == 2


def test_commits_depots_invalides_ignores(tmp_path):
    non_git = tmp_path / "non-git"
    non_git.mkdir()
    sans_commit = tmp_path / "sans-commit"
    _creer_depot(sans_commit)

    assert derniers_commits(
        [tmp_path / "inexistant", non_git, sans_commit]
    ) == []


def test_commit_non_utf8(tmp_path):
    depot = tmp_path / "latin1"
    _creer_depot(depot)
    (depot / "historique.txt").write_text("contenu\n", encoding="utf-8")
    message = tmp_path / "message.txt"
    message.write_bytes(b"sujet non utf-8 : \xff\n")
    git(depot, "add", "historique.txt")
    git(
        depot,
        "-c",
        "i18n.commitEncoding=latin1",
        "commit",
        "-q",
        "-F",
        str(message),
    )
    git(depot, "config", "i18n.logOutputEncoding", "latin1")

    resultat = derniers_commits([depot])

    assert len(resultat) == 1
    assert resultat[0]["sujet"].startswith("sujet non utf-8")


def test_avancees_dedoublonne(cfg_labo, monkeypatch):
    _creer_depot(cfg_labo.hub)
    _committer(
        cfg_labo.hub,
        "commit unique",
        "2026-01-01T12:00:00+01:00",
        monkeypatch,
    )
    cfg = replace(
        cfg_labo,
        racines=(
            cfg_labo.hub,
            cfg_labo.hub.resolve(),
            cfg_labo.hub / ".." / cfg_labo.hub.name,
        ),
    )

    resultat = avancees(cfg)

    assert [commit["sujet"] for commit in resultat["commits"]] == ["commit unique"]
