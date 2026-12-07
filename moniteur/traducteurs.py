"""Traduction des flux JSON de Codex (`codex exec --json`) et d'Antigravity (`agy -p --output-format stream-json`)."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import PurePath

from moniteur.journal import nouvel_evenement

LIMITE_RESUME = 200
_CODE_SORTIE_AGY = re.compile(r"exited with code (-?\d+)")


@dataclass
class Contexte:
    agent: str
    session: str | None
    projet: str | None


def _evt(ctx: Contexte, type_: str, resume: str, detail: str | None = None) -> dict:
    return nouvel_evenement(ctx.agent, type_, resume, detail=detail, projet=ctx.projet, session=ctx.session)


def _resume_court(texte: str) -> str:
    texte = " ".join(texte.split())
    return texte if len(texte) <= LIMITE_RESUME else texte[: LIMITE_RESUME - 1] + "…"


def _commande_lisible(commande: str) -> str:
    """Retire l'enveloppe « /bin/zsh -lc '…' » ajoutée par Codex."""
    try:
        morceaux = shlex.split(commande)
    except ValueError:
        return commande
    if len(morceaux) == 3 and PurePath(morceaux[0]).name in ("zsh", "bash", "sh") and morceaux[1] in ("-lc", "-c"):
        return morceaux[2]
    return commande


def traduire_codex(ligne: dict, ctx: Contexte) -> list[dict]:
    """Événements du journal pour une ligne du flux Codex."""
    item = ligne.get("item")
    if not isinstance(item, dict):
        return []
    genre, type_item = ligne.get("type"), item.get("type")

    if type_item == "command_execution":
        commande = _commande_lisible(str(item.get("command", "")))
        if genre == "item.started":
            return [_evt(ctx, "action", _resume_court(f"Lance {commande}"), commande)]
        code = item.get("exit_code")
        if genre == "item.completed" and code not in (None, 0):
            sortie = str(item.get("aggregated_output") or "")
            return [_evt(ctx, "erreur", _resume_court(f"✖ Lance {commande} (code {code})"), f"{commande}\n{sortie}")]
        return []

    if genre != "item.completed":
        return []
    if type_item == "file_change":
        chemins = [str(c.get("path", "?")) for c in item.get("changes", []) if isinstance(c, dict)]
        noms = ", ".join(PurePath(c).name for c in chemins) or "?"
        return [_evt(ctx, "action", _resume_court(f"Modifie {noms}"), "\n".join(chemins))]
    if type_item == "agent_message":
        texte = str(item.get("text") or "").strip()
        return [_evt(ctx, "message", _resume_court(texte), texte)] if texte else []
    return []


class TraducteurCodex:
    """Traduit le flux Codex et retient le dernier message et les jetons consommés."""

    def __init__(self, ctx: Contexte) -> None:
        self.ctx = ctx
        self.dernier_message = ""
        self.jetons = 0

    def traduire(self, ligne: dict) -> list[dict]:
        if ligne.get("type") == "turn.completed":
            usage = ligne.get("usage") or {}
            self.jetons += int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
        item = ligne.get("item")
        if ligne.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
            texte = str(item.get("text") or "").strip()
            if texte:
                self.dernier_message = texte
        return traduire_codex(ligne, self.ctx)


class TraducteurAgy:
    """Traduit le flux Antigravity (texte reconstitué à partir des text_delta)."""

    def __init__(self, ctx: Contexte) -> None:
        self.ctx = ctx
        self.dernier_message = ""
        self.jetons = 0
        self._textes: dict[int, list[str]] = {}

    def _outil(self, etape: dict) -> list[dict]:
        info = etape.get("tool_info") or {}
        nom = etape.get("tool_name") or info.get("name") or "outil"
        parametres = info.get("parameters") or {}
        principal = parametres.get("CommandLine")
        if principal is None and parametres:
            principal = next(iter(parametres.values()))
        resume = f"{nom} : {principal}" if principal is not None else str(nom)
        detail = "\n".join(f"{cle} = {valeur}" for cle, valeur in parametres.items()) or None
        code = _CODE_SORTIE_AGY.search(str(info.get("output") or ""))
        if code and int(code.group(1)) != 0:
            return [_evt(self.ctx, "erreur", _resume_court(f"✖ {resume}"), f"{detail or ''}\n{info.get('output')}")]
        return [_evt(self.ctx, "action", _resume_court(resume), detail)]

    def traduire(self, ligne: dict) -> list[dict]:
        if ligne.get("event") == "result":
            resultat = ligne.get("result") or {}
            self.jetons = int((resultat.get("usage") or {}).get("total_tokens", 0))
            reponse = str(resultat.get("response") or "").strip()
            if reponse:
                self.dernier_message = reponse
            return []
        if ligne.get("event") != "step_update":
            return []
        etape = ligne.get("step_update") or {}
        genre, etat, index = etape.get("step_type"), etape.get("state"), etape.get("step_index")

        if genre == "tool" and etat == "DONE":
            return self._outil(etape)
        if genre == "agent_response":
            if etape.get("text_delta"):
                self._textes.setdefault(index, []).append(str(etape["text_delta"]))
            if etat == "DONE":
                texte = "".join(self._textes.pop(index, [])).strip()
                if texte:
                    self.dernier_message = texte
                    return [_evt(self.ctx, "message", _resume_court(texte), texte)]
        return []
