# labo-moniteur

Moniteur et chef d'orchestre d'une petite équipe d'agents IA : **Claude** (architecte), **Codex** (développeur)
et **Antigravity** (chercheur et relecteur).

- **Délégation hiérarchique** : Claude confie une tâche à Codex ou Antigravity avec `ia-delegue`. L'agent travaille
  dans un clone isolé sans remote, sous liste blanche de commandes, puis Claude relit et fusionne.
- **Collaboration** : les agents d'un même chantier partagent un dossier commun (consignes, rapports,
  `notes-equipe.md`) et peuvent partir de la branche d'un autre (`--depuis`).
- **Suivi en direct** : chaque action de chaque agent arrive dans un journal local et s'affiche sur une page au style
  Windows 2000, en lecture seule, sur `http://127.0.0.1:8765`.

Python ≥ 3.11, bibliothèque standard uniquement. macOS.

## Architecture

```
Claude Code ──hooks──▶ moniteur.hook_claude ─┐
                                              ├─▶ ~/.labo-ia/journal/AAAA-MM-JJ.jsonl ◀── serveur 127.0.0.1:8765 ◀── page (toutes les 2 s)
ia-delegue codex|antigravity ─flux JSON──────┘                                               │
                                                                                              └── avancées : git log + fiches du hub
```

| Module | Rôle |
| --- | --- |
| `moniteur/journal.py` | journal JSONL quotidien : écriture sous verrou, lecture incrémentale par curseur, état des agents |
| `moniteur/masquage.py` | masquage des secrets avant toute écriture |
| `moniteur/hook_claude.py` | hook Claude Code → événements (ne bloque jamais la session) |
| `moniteur/traducteurs.py` | flux `codex exec --json` et `agy --output-format stream-json` → événements |
| `moniteur/espace.py` | clone isolé sans remote, branche `ia/<agent>/<slug>`, rapatriement, contrôle de `main` |
| `moniteur/agents.py` | binaires, environnement sans SSH, liste blanche/refus d'Antigravity, préambule des consignes |
| `moniteur/delegue.py` | `ia-delegue` : orchestration, relais entre agents, rapports |
| `moniteur/avancees.py` | derniers commits et progression du projet en cours |
| `moniteur/serveur.py`, `web/index.html` | serveur local en lecture seule et page de suivi |
| `skills/equipe-ia/` | skill Claude Code : quand et comment déléguer |

## Installation

```bash
uv venv .venv && uv pip install --python .venv/bin/python pytest   # tests (dev)
ln -s "$PWD/bin/ia-delegue" "$PWD/bin/labo-moniteur" ~/.local/bin/
labo-moniteur installer        # démarrage automatique (launchd), page sur http://127.0.0.1:8765
ln -s "$PWD/skills/equipe-ia" ~/.claude/skills/equipe-ia
```

Configuration : `~/.labo-ia/config.toml` (`hub`, `racines` journalisées, `projet_courant`, `port`).
Hooks Claude Code : `PostToolUse`, `PostToolUseFailure`, `SubagentStop` (asynchrones), `UserPromptSubmit`, `Stop`,
`SessionEnd` → `python3 -m moniteur.hook_claude`.

## Déléguer

```bash
ia-delegue codex --chantier moniteur --titre avancees --consigne consigne.md \
  --repo ~/Desktop/labo-moniteur --depuis construction --effort medium
ia-delegue antigravity --chantier moniteur --titre "relecture avancees" --consigne relecture.md \
  --repo ~/Desktop/labo-moniteur --lecture --depuis ia/codex/avancees
ia-delegue antigravity --chantier veille --titre "flux rss" --consigne q.md --recherche --effort low
```

## Sécurité

- Les agents travaillent dans un clone **sans remote** : pas de push possible, `main` jamais touché (vérifié après
  chaque délégation).
- Environnement sans agent SSH (`GIT_SSH_COMMAND=false`). Codex : bac à sable sans réseau. Antigravity : liste
  blanche de commandes et liste de refus (`git push`, `ssh`, `curl`, `sudo`…), jamais de permission globale.
- Secrets masqués avant écriture (clés API, jetons, clés privées, tout ce qui touche un `.env`).
- Serveur lié à `127.0.0.1`, lecture seule, chemins stricts, aucune ressource externe dans la page.

## Tests

```bash
.venv/bin/python -m pytest -q
```

Construit avec la méthode qu'il outille : les modules de délégation par Claude, les avancées, le serveur et la page
par Codex, relus par Antigravity, puis vérifiés et fusionnés par Claude.
