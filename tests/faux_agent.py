#!/usr/bin/env python3
"""Faux agent pour les tests de ia-delegue.

LABO_IA_AGENT_FAUX_FORMAT = codex | agy | agy-refus | muet : flux rejoué (fixtures réelles) ; muet = rien
LABO_IA_AGENT_FAUX_MODE   = ok | echec | dort | rien (rend compte sans rien modifier)
Écrit bonjour.txt et .equipe/a-transmettre.md dans le dossier courant.
"""

import os
import sys
import time
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def main() -> int:
    mode = os.environ.get("LABO_IA_AGENT_FAUX_MODE", "ok")
    if os.environ.get("LABO_IA_AGENT_FAUX_TRACE"):
        Path(os.environ["LABO_IA_AGENT_FAUX_TRACE"]).write_text(sys.argv[-1], encoding="utf-8")
    format_ = os.environ.get("LABO_IA_AGENT_FAUX_FORMAT", "codex")
    if mode == "dort":
        time.sleep(3600)
    if mode != "rien":
        Path("bonjour.txt").write_text("bonjour\n", encoding="utf-8")
    Path(".equipe").mkdir(exist_ok=True)
    Path(".equipe/a-transmettre.md").write_text("Le fichier bonjour.txt est prêt.\n", encoding="utf-8")
    if format_ != "muet":
        fixture = FIXTURES / f"{format_}.jsonl"
        for ligne in fixture.read_text(encoding="utf-8").splitlines():
            print(ligne, flush=True)
    if mode == "echec":
        print("erreur simulée", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
