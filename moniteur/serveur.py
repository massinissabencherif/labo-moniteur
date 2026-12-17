"""Serveur HTTP local et API en lecture seule du moniteur."""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import tempfile
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from moniteur.avancees import avancees
from moniteur.config import Config, charger_config
from moniteur.journal import actions_du_jour, etat_agents, lire_depuis
from moniteur.missions import missions
from moniteur.sante_vps import releve_vps
from moniteur.usage import usage_stagiaires


_PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"
# Le tableau de bord est généré par hub-mcp (bibliothèque standard uniquement), importé à la demande.
_HUB_MCP = Path(os.environ.get("LABO_HUB_MCP", Path.home() / "Desktop" / "hub-mcp"))


def _module_hub_mcp():
    if str(_HUB_MCP) not in sys.path:
        sys.path.insert(0, str(_HUB_MCP))
    from hub_mcp import config as config_hub
    from hub_mcp import tableau

    return config_hub, tableau


def _tableau_html() -> str:
    config_hub, tableau = _module_hub_mcp()
    return tableau.rendre_html(tableau.donnees_tableau(config_hub.charger_config()))


def _tableau_pdf() -> bytes:
    _, tableau = _module_hub_mcp()
    html = _tableau_html()
    with tempfile.TemporaryDirectory(prefix="tableau-") as dossier:
        sortie = tableau.exporter_pdf(html, Path(dossier) / "tableau.pdf")
        return Path(sortie).read_bytes()


def _page_indisponible(raison: str) -> bytes:
    texte = html.escape(raison)
    return (
        "<!DOCTYPE html><html lang=\"fr\"><meta charset=\"utf-8\"><title>Tableau indisponible</title>"
        "<body style=\"font:14px/20px -apple-system,system-ui,sans-serif;margin:48px;color:#1e1d1a\">"
        f"<h1 style=\"font-size:20px;font-weight:600\">Tableau indisponible</h1><p>{texte}</p></body></html>"
    ).encode("utf-8")


class _Gestionnaire(BaseHTTPRequestHandler):
    """Gestionnaire dont la configuration est fixée par `creer_serveur`."""

    cfg: Config

    def do_GET(self) -> None:
        try:
            self._traiter_get()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            try:
                self._envoyer_json(
                    500,
                    {"erreur": "erreur interne"},
                    sans_cache=True,
                )
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:
                # La connexion peut déjà être inutilisable après l'erreur initiale.
                pass

    def _traiter_get(self) -> None:
        chemin, _, requete = self.path.partition("?")
        if chemin == "/":
            self._envoyer_page()
            return
        if chemin == "/api/evenements":
            parametres = parse_qs(requete, keep_blank_values=True)
            apres = parametres.get("apres", [None])[0]
            try:
                evenements, curseur = lire_depuis(apres, self.cfg)
            except ValueError:
                self._envoyer_json(400, {"erreur": "curseur invalide"})
                return
            self._envoyer_json(
                200,
                {
                    "evenements": evenements,
                    "curseur": curseur,
                    "agents": etat_agents(self.cfg),
                    "actions_du_jour": actions_du_jour(self.cfg),
                },
            )
            return
        if chemin == "/api/avancees":
            self._envoyer_json(200, avancees(self.cfg))
            return
        if chemin == "/api/missions":
            self._envoyer_json(200, missions(self.cfg))
            return
        if chemin == "/api/vps":
            self._envoyer_json(200, releve_vps())
            return
        if chemin == "/api/usage":
            self._envoyer_json(200, usage_stagiaires())
            return
        if chemin == "/tableau":
            try:
                corps, statut = _tableau_html().encode("utf-8"), 200
            except Exception as exc:  # noqa: BLE001 — page d'erreur lisible plutôt qu'un 500 opaque
                corps, statut = _page_indisponible(f"{type(exc).__name__} : {exc}"), 503
            self._envoyer_octets(statut, corps, "text/html; charset=utf-8")
            return
        if chemin == "/tableau.pdf":
            try:
                corps = _tableau_pdf()
            except Exception as exc:  # noqa: BLE001
                self._envoyer_octets(503, _page_indisponible(f"{type(exc).__name__} : {exc}"),
                                     "text/html; charset=utf-8")
                return
            nom = f"tableau-labo-{date.today().isoformat()}.pdf"
            self._envoyer_octets(200, corps, "application/pdf",
                                 {"Content-Disposition": f'attachment; filename="{nom}"'})
            return
        self._envoyer_json(404, {"erreur": "introuvable"})

    def __getattr__(self, nom: str):
        if nom.startswith("do_"):
            return self._methode_refusee
        raise AttributeError(nom)

    def _methode_refusee(self) -> None:
        try:
            self._envoyer_json(
                405,
                {"erreur": "méthode non autorisée"},
                autoriser_get=True,
            )
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _envoyer_page(self) -> None:
        contenu = _PAGE.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(contenu)))
        self.end_headers()
        self.wfile.write(contenu)

    def _envoyer_octets(self, statut: int, corps: bytes, type_contenu: str, entetes: dict | None = None) -> None:
        self.send_response(statut)
        self.send_header("Content-Type", type_contenu)
        self.send_header("Cache-Control", "no-store")
        for cle, valeur in (entetes or {}).items():
            self.send_header(cle, valeur)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corps)

    def _envoyer_json(
        self,
        statut: int,
        contenu: object,
        *,
        sans_cache: bool = False,
        autoriser_get: bool = False,
    ) -> None:
        corps = json.dumps(contenu, ensure_ascii=False).encode("utf-8")
        self.send_response(statut)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        chemin = self.path.partition("?")[0]
        if sans_cache or chemin.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        if autoriser_get:
            self.send_header("Allow", "GET")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corps)

    def log_message(self, format: str, *args: object) -> None:
        """Désactive la journalisation standard des requêtes sur stderr."""


def creer_serveur(cfg: Config, port: int | None = None) -> ThreadingHTTPServer:
    """Crée le serveur local sur le port demandé, sans le démarrer."""

    class Gestionnaire(_Gestionnaire):
        pass

    Gestionnaire.cfg = cfg
    port_effectif = cfg.port if port is None else port
    return ThreadingHTTPServer(("127.0.0.1", port_effectif), Gestionnaire)


def main(argv: list[str] | None = None) -> int:
    """Démarre le serveur jusqu'à son interruption par Ctrl+C."""
    analyseur = argparse.ArgumentParser(description="Serveur local du moniteur")
    sous_commandes = analyseur.add_subparsers(dest="commande", required=True)
    servir = sous_commandes.add_parser("serve", help="démarrer le moniteur")
    servir.add_argument("--port", type=int, default=None)
    sous_commandes.add_parser("installer", help="démarrage automatique à l'ouverture de session (launchd)")
    sous_commandes.add_parser("desinstaller", help="retirer le démarrage automatique")
    arguments = analyseur.parse_args(argv)

    cfg = charger_config()
    if arguments.commande == "installer":
        from moniteur.launchd import installer

        print(f"Démarrage automatique installé : {installer(cfg.dossier)}")
        print(f"Moniteur : http://127.0.0.1:{cfg.port}")
        return 0
    if arguments.commande == "desinstaller":
        from moniteur.launchd import desinstaller

        desinstaller()
        print("Démarrage automatique retiré.")
        return 0
    serveur = creer_serveur(cfg, port=arguments.port)
    port_effectif = serveur.server_address[1]
    print(f"Moniteur : http://127.0.0.1:{port_effectif}", flush=True)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        serveur.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
