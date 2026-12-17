import json
import threading
from contextlib import contextmanager
from http.client import HTTPConnection
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import pytest

import moniteur.serveur as module_serveur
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
    fil = threading.Thread(target=instance.serve_forever, daemon=True)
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


def _requete_brute(serveur, methode: str, chemin: str):
    connexion = HTTPConnection("127.0.0.1", serveur.server_address[1], timeout=5)
    connexion.request(methode, chemin)
    reponse = connexion.getresponse()
    corps = reponse.read()
    entetes = reponse.headers
    statut = reponse.status
    connexion.close()
    return statut, corps, entetes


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


def test_apres_vide_400(serveur):
    statut, corps, _ = _json(serveur, "/api/evenements?apres=")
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


@pytest.mark.parametrize(
    "chemin",
    [
        "//foo/",
        "//foo/api/evenements",
        "http://example.com/",
        "/%2e%2e/etc/passwd",
        "//[::1/",
    ],
)
def test_chemins_malformes_404(serveur, chemin):
    statut, corps_brut, _ = _requete_brute(serveur, "GET", chemin)
    assert statut == 404
    assert json.loads(corps_brut) == {"erreur": "introuvable"}

    statut_page, _, _ = _requete_brute(serveur, "GET", "/")
    assert statut_page == 200


def test_triple_slash_ramene_a_la_page(serveur):
    # http.server (Python >= 3.12) réécrit tout chemin commençant par « // » en « / » avant notre code :
    # « /// » sert donc la page d'accueil, ce qui est inoffensif.
    statut, _, _ = _requete_brute(serveur, "GET", "///")
    assert statut == 200


@pytest.mark.parametrize("chemin", ["/", "/api/evenements"])
def test_post_refuse(serveur, chemin):
    statut, _, _ = _json(serveur, chemin, methode="POST")
    assert statut == 405


@pytest.mark.parametrize(
    ("methode", "chemin"),
    [
        ("PROPFIND", "/"),
        ("FOO", "/api/evenements"),
        ("DELETE", "/inconnu"),
    ],
)
def test_methodes_inconnues_405(serveur, methode, chemin):
    statut, corps_brut, entetes = _requete_brute(serveur, methode, chemin)
    assert statut == 405
    assert json.loads(corps_brut) == {"erreur": "méthode non autorisée"}
    assert entetes["Allow"] == "GET"


def test_head_sans_corps(serveur):
    statut, corps, entetes = _requete_brute(serveur, "HEAD", "/api/evenements")
    assert statut == 405
    assert corps == b""
    assert entetes["Allow"] == "GET"


def test_erreur_interne_500(serveur, monkeypatch):
    def lever(_cfg):
        raise RuntimeError("erreur simulée")

    monkeypatch.setattr(module_serveur, "avancees", lever)

    statut, corps, entetes = _json(serveur, "/api/avancees")
    assert statut == 500
    assert corps == {"erreur": "erreur interne"}
    assert entetes["Cache-Control"] == "no-store"


def test_entetes_json(serveur, cfg):
    ecrire(nouvel_evenement("codex", "action", "Écrit é"), cfg)

    statut, corps, entetes = _requete_brute(serveur, "GET", "/api/evenements")
    assert statut == 200
    assert entetes["Content-Type"] == "application/json; charset=utf-8"
    assert "Écrit é".encode("utf-8") in corps
    assert b"\\u00e9" not in corps

    _, _, entetes_avancees = _requete_brute(serveur, "GET", "/api/avancees")
    assert entetes_avancees["Cache-Control"] == "no-store"

    statut_erreur, _, entetes_erreur = _requete_brute(
        serveur,
        "GET",
        "/api/evenements?apres=curseur-invalide",
    )
    assert statut_erreur == 400
    assert entetes_erreur["Cache-Control"] == "no-store"


def test_lie_a_localhost(serveur):
    assert serveur.server_address[0] == "127.0.0.1"


def test_tableau_html(serveur, monkeypatch):
    monkeypatch.setattr(module_serveur, "_tableau_html", lambda: "<!DOCTYPE html><html><body>Labo IA</body></html>")
    statut, corps, entetes = _requete_brute(serveur, "GET", "/tableau")
    assert statut == 200
    assert entetes["Content-Type"] == "text/html; charset=utf-8"
    assert entetes["Cache-Control"] == "no-store"
    assert "Labo IA" in corps.decode("utf-8")


def test_tableau_indisponible(serveur, monkeypatch):
    def echec():
        raise ImportError("hub_mcp introuvable")
    monkeypatch.setattr(module_serveur, "_tableau_html", echec)
    statut, corps, entetes = _requete_brute(serveur, "GET", "/tableau")
    assert statut == 503
    assert entetes["Content-Type"] == "text/html; charset=utf-8"
    assert "Tableau indisponible" in corps.decode("utf-8")
    assert "hub_mcp introuvable" in corps.decode("utf-8")


def test_tableau_pdf(serveur, monkeypatch):
    monkeypatch.setattr(module_serveur, "_tableau_pdf", lambda: b"%PDF-1.7 faux")
    statut, corps, entetes = _requete_brute(serveur, "GET", "/tableau.pdf")
    assert statut == 200
    assert entetes["Content-Type"] == "application/pdf"
    assert entetes["Content-Disposition"].startswith('attachment; filename="tableau-labo-')
    assert corps == b"%PDF-1.7 faux"


def test_tableau_pdf_indisponible(serveur, monkeypatch):
    def echec():
        raise RuntimeError("Chrome introuvable")
    monkeypatch.setattr(module_serveur, "_tableau_pdf", echec)
    statut, corps, _ = _requete_brute(serveur, "GET", "/tableau.pdf")
    assert statut == 503
    assert "Chrome introuvable" in corps.decode("utf-8")


def test_usage_stagiaires(serveur, monkeypatch):
    attendu = {"codex": {"releve": "x", "fenetres": []}, "antigravity": None}
    monkeypatch.setattr(module_serveur, "usage_stagiaires", lambda: attendu)

    statut, corps, entetes = _json(serveur, "/api/usage")

    assert statut == 200
    assert corps == attendu
    assert entetes["Cache-Control"] == "no-store"


def test_usage_stagiaires_erreur(serveur, monkeypatch):
    def lever():
        raise RuntimeError("panne")

    monkeypatch.setattr(module_serveur, "usage_stagiaires", lever)

    statut, corps, _ = _json(serveur, "/api/usage")
    assert statut == 500
    assert corps == {"erreur": "erreur interne"}


def test_missions(serveur, monkeypatch):
    attendu = {"en_cours": [{"titre": "lot A"}], "terminees": []}
    monkeypatch.setattr(module_serveur, "missions", lambda cfg: attendu)

    statut, corps, _ = _json(serveur, "/api/missions")

    assert statut == 200
    assert corps == attendu


def test_sante_vps(serveur, monkeypatch):
    attendu = {"joignable": True, "etat": "vert", "alertes": []}
    monkeypatch.setattr(module_serveur, "releve_vps", lambda: attendu)
    statut, corps, entetes = _json(serveur, "/api/vps")
    assert statut == 200 and corps == attendu
    assert entetes["Cache-Control"] == "no-store"
