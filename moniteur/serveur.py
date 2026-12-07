"""Serveur HTTP local et API en lecture seule du moniteur."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from moniteur.avancees import avancees
from moniteur.config import Config, charger_config
from moniteur.journal import actions_du_jour, etat_agents, lire_depuis


_PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"


class _Gestionnaire(BaseHTTPRequestHandler):
    """Gestionnaire dont la configuration est fixée par `creer_serveur`."""

    cfg: Config

    def do_GET(self) -> None:
        cible = urlsplit(self.path)
        if cible.path == "/":
            self._envoyer_page()
            return
        if cible.path == "/api/evenements":
            parametres = parse_qs(cible.query, keep_blank_values=True)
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
        if cible.path == "/api/avancees":
            self._envoyer_json(200, avancees(self.cfg))
            return
        self._envoyer_json(404, {"erreur": "introuvable"})

    def do_POST(self) -> None:
        self._methode_refusee()

    def do_PUT(self) -> None:
        self._methode_refusee()

    def do_DELETE(self) -> None:
        self._methode_refusee()

    def do_PATCH(self) -> None:
        self._methode_refusee()

    def do_HEAD(self) -> None:
        self._methode_refusee()

    def do_OPTIONS(self) -> None:
        self._methode_refusee()

    def do_TRACE(self) -> None:
        self._methode_refusee()

    def do_CONNECT(self) -> None:
        self._methode_refusee()

    def _methode_refusee(self) -> None:
        self._envoyer_json(405, {"erreur": "méthode non autorisée"})

    def _envoyer_page(self) -> None:
        contenu = _PAGE.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(contenu)))
        self.end_headers()
        self.wfile.write(contenu)

    def _envoyer_json(self, statut: int, contenu: object) -> None:
        corps = json.dumps(contenu, ensure_ascii=False).encode("utf-8")
        self.send_response(statut)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if urlsplit(self.path).path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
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
    arguments = analyseur.parse_args(argv)

    cfg = charger_config()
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
