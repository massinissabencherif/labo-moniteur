from pathlib import Path


PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"


def lire_page() -> str:
    return PAGE.read_text(encoding="utf-8")


def test_identifiants():
    page = lire_page()
    for identifiant in ("agents", "projet", "avancees", "journal", "etat"):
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
    for valeur in ("/api/evenements", "apres=", "/api/avancees", "2000", "60000", "500"):
        assert valeur in page
