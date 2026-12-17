import re
from pathlib import Path


PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"


def lire_page() -> str:
    return PAGE.read_text(encoding="utf-8")


def test_identifiants():
    page = lire_page()
    for identifiant in ("agents", "projet", "avancees", "usage", "missions", "vps", "journal", "etat"):
        assert f'id="{identifiant}"' in page


def test_titre():
    page = lire_page()
    assert "<title>Labo IA — Moniteur des agents</title>" in page


def test_aucune_ressource_externe():
    page = lire_page()
    assert "http://" not in page
    assert "https://" not in page


def test_pas_d_insertion_html():
    page = lire_page()
    for mecanisme in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert mecanisme not in page


def test_api_et_intervalles():
    page = lire_page()
    for valeur in ("/api/evenements", "apres=", "/api/avancees", "/api/usage", "/api/missions", "/api/vps", "2000", "60000", "500"):
        assert valeur in page


def test_fond_bureau():
    page = lire_page()
    corps = re.search(r"body\s*\{(?P<css>[^}]*)\}", page, re.DOTALL)
    assert corps is not None
    assert "#3a6ea5" in corps.group("css")


def test_numerotation_complete():
    page = lire_page()
    for numero in ("①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧"):
        assert numero in page


def test_types_en_liste_blanche():
    page = lire_page()
    liste = re.search(
        r"const\s+typesEvenements\s*=\s*\[(?P<types>.*?)]\s*;",
        page,
        re.DOTALL,
    )
    assert liste is not None
    for type_evenement in (
        "statut",
        "action",
        "lecture",
        "message",
        "erreur",
        "delegation",
    ):
        assert f'"{type_evenement}"' in liste.group("types")


def test_emetteur_livre_nomme():
    page = lire_page()
    assert re.search(r'livre:\s*"📒 Livre"', page)
    assert 'enclume: "⚒️ Enclume"' in page


def test_colonne_gauche_defile_sans_deborder():
    page = lire_page()
    bloc = re.search(r"\.colonne-gauche\s*\{(?P<css>[^}]*)\}", page)
    assert bloc is not None
    assert "overflow-y: auto" in bloc.group("css")
    ligne = re.search(r"\.usage-ligne\s*\{(?P<css>[^}]*)\}", page)
    assert "white-space: nowrap" in page[ligne.start():ligne.end() + 400]
