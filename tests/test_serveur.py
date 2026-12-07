import json
import threading
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import pytest

from moniteur.config import Config
from moniteur.journal import ecrire, nouvel_evenement
from moniteur.serveur import creer_serveur


@pytest.fixture
def cfg(tmp_path):
    return Config(
        dossier=tmp_path / ".labo-ia",
        hub=tmp_path / "hub",
        racines=(tmp_path / "hub",),
        projet_courant="veille-ia",
        port=8765,
    )


@pytest.fixture
def serveur(cfg):
    instance = creer_serveur(cfg, port=0)
    fil = threading.Thread(target=instance.serve_forever)
    fil.start()
    try:
        yield instance
    finally:
        instance.shutdown()
        fil.join(timeout=5)
        instance.server_close()


def _url(serveur, chemin: str) -> str:
    return f"http://127.0.0.1:{serveur.server_address[1]}{chemin}"


@contextmanager
def _reponse(serveur, chemin: str, *, methode: str = "GET"):
    requete = Request(_url(serveur, chemin), method=methode)
    try:
        with urlopen(requete, timeout=5) as reponse:
            yield reponse
    except HTTPError as erreur:
        with erreur:
            yield erreur


def _json(serveur, chemin: str, *, methode: str = "GET") -> tuple[int, dict, object]:
    with _reponse(serveur, chemin, methode=methode) as reponse:
        corps = json.loads(reponse.read().decode("utf-8"))
        return reponse.status, corps, reponse.headers


def test_page(serveur):
    with _reponse(serveur, "/") as reponse:
        corps = reponse.read().decode("utf-8")
        assert reponse.status == 200
        assert reponse.headers.get_content_type() == "text/html"
        assert "Moniteur des agents" in corps


def test_evenements_sans_curseur(serveur, cfg):
    ecrire(nouvel_evenement("claude", "action", "premier"), cfg)
    ecrire(nouvel_evenement("codex", "action", "deuxième"), cfg)

    statut, corps, entetes = _json(serveur, "/api/evenements")

    assert statut == 200
    assert [evt["resume"] for evt in corps["evenements"]] == ["premier", "deuxième"]
    assert corps["curseur"]
    assert "agents" in corps
    assert "actions_du_jour" in corps
    assert entetes["Cache-Control"] == "no-store"


def test_evenements_avec_curseur(serveur, cfg):
    ecrire(nouvel_evenement("claude", "action", "ancien"), cfg)
    _, premier, _ = _json(serveur, "/api/evenements")
    ecrire(nouvel_evenement("codex", "action", "nouveau"), cfg)

    _, second, _ = _json(
        serveur,
        f"/api/evenements?apres={quote(premier['curseur'], safe='')}",
    )

    assert [evt["resume"] for evt in second["evenements"]] == ["nouveau"]


def test_curseur_invalide(serveur):
    curseur = quote("n'importe quoi", safe="")
    statut, corps, _ = _json(
        serveur,
        f"/api/evenements?apres={curseur}",
    )
    assert statut == 400
    assert corps == {"erreur": "curseur invalide"}


def test_avancees(serveur):
    statut, corps, _ = _json(serveur, "/api/avancees")
    assert statut == 200
    assert "commits" in corps
    assert "projet" in corps


@pytest.mark.parametrize("chemin", ["/../etc/passwd", "/web/index.html", "/moniteur/config.py"])
def test_chemin_inconnu(serveur, chemin):
    statut, corps, _ = _json(serveur, chemin)
    assert statut == 404
    assert corps == {"erreur": "introuvable"}


@pytest.mark.parametrize("chemin", ["/", "/api/evenements"])
def test_post_refuse(serveur, chemin):
    statut, _, _ = _json(serveur, chemin, methode="POST")
    assert statut == 405


def test_lie_a_localhost(serveur):
    assert serveur.server_address[0] == "127.0.0.1"
