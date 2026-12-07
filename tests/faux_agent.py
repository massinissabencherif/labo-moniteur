#!/usr/bin/env python3
"""Faux agent pour les tests de ia-delegue.

FAUX_AGENT_FORMAT = codex | agy   : flux rejoué (fixtures réelles)
FAUX_AGENT_MODE   = ok | echec | dort
Écrit bonjour.txt et .equipe/a-transmettre.md dans le dossier courant.
"""

import os
import sys
import time
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def main() -> int:
    mode = os.environ.get("FAUX_AGENT_MODE", "ok")
    format_ = os.environ.get("FAUX_AGENT_FORMAT", "codex")
    if mode == "dort":
        time.sleep(3600)
    Path("bonjour.txt").write_text("bonjour\n", encoding="utf-8")
    Path(".equipe").mkdir(exist_ok=True)
    Path(".equipe/a-transmettre.md").write_text("Le fichier bonjour.txt est prêt.\n", encoding="utf-8")
    fixture = FIXTURES / ("codex.jsonl" if format_ == "codex" else "agy.jsonl")
    for ligne in fixture.read_text(encoding="utf-8").splitlines():
        print(ligne, flush=True)
    if mode == "echec":
        print("erreur simulée", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
