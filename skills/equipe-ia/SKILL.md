---
name: equipe-ia
description: Use when a task in the Labo IA (hub, veille-ia, labo-moniteur, app-langues…) could be handed to Codex or Antigravity, when writing a delegation brief for another AI, when chaining AIs (research → code → review → fix), or when an ia-delegue run finishes or fails. À utiliser pour déléguer, répartir le travail entre IA, économiser les tokens de Claude, relire et intégrer le travail d'un agent.
---

# Équipe IA du labo

## Vue d'ensemble

Claude est l'architecte : il découpe, écrit les consignes, relit, décide, intègre et commite. Codex et Antigravity
exécutent, chacun dans un espace isolé (clone sans remote ou dossier vide), sur **leurs** quotas, via `ia-delegue`.
Chaque délégation laisse une trace dans `hub/delegations/<chantier>/` et apparaît en direct dans le journal du moniteur.

Tant que `ia-delegue` n'est pas installé dans le PATH :
`PYTHONPATH=~/Desktop/labo-moniteur python3 -m moniteur.delegue …`

## Qui fait quoi

| À Codex (développeur) | À Antigravity (chercheur, relecteur) | Jamais délégué (Claude seul) |
| --- | --- | --- |
| Code cadré : signatures connues, tests nommés | Recherche web, sources, URL, comparatifs | VPS, SSH, pare-feu, serveurs |
| Corrections suite à une relecture | Second avis sur une branche (`--lecture`) | Secrets, `.env`, clés |
| Tests, refactorisations bornées | Relecture d'un document de conception | `git push`, GitHub, fusion dans les branches de travail |
| | | Décisions d'architecture, échanges avec Massi |

Déléguer quand la tâche tient dans une consigne écrite et se vérifie par des tests ou des sources. Garder la main
quand il faut décider, ou quand expliquer prendrait plus longtemps que faire.

## Commandes

```bash
# Développement : branche ia/codex/<slug> rapatriée dans le dépôt
ia-delegue codex --chantier moniteur --titre "avancees" --consigne c.md \
  --repo ~/Desktop/labo-moniteur --depuis construction --effort medium --delai 30m

# Relecture d'une branche, en lecture seule (rapport uniquement)
ia-delegue antigravity --chantier moniteur --titre "relecture avancees" --consigne r.md \
  --repo ~/Desktop/labo-moniteur --lecture --depuis ia/codex/avancees --effort medium

# Recherche web, sans dépôt
ia-delegue antigravity --chantier veille-etape1 --titre "flux rss openai" --consigne q.md --recherche --effort low
```

Conventions :
- **`--chantier`** = le sujet partagé par toutes les délégations liées (`moniteur`, `veille-etape1`), jamais le nom
  d'un dépôt par défaut. Toutes les IA d'un chantier lisent les mêmes `notes-equipe.md`.
- **`--depuis`** dès que le travail ne part pas de `main` : la branche de travail (`construction`) pour du neuf,
  la branche d'un agent (`ia/codex/<slug>`) pour une relecture ou une correction.
- **`--effort`** : `low` recherche simple, `medium` code cadré, `high` code délicat, `xhigh` rarement.
- Un même titre réutilisé donne `-2`, `-3` : c'est normal pour une correction.

## Gabarit de consigne

Le préambule (interdits, `.equipe/`, compte rendu) est ajouté automatiquement : ne pas le répéter. La consigne
contient ces sections, dans cet ordre :

1. **Objectif** : une phrase.
2. **Contexte** : dépôt, branche de départ, fichiers existants à lire avant d'écrire. Un fichier de référence hors
   du dépôt (maquette, fiche du hub) n'est **pas lisible** par l'agent : le copier d'abord dans
   `hub/delegations/<chantier>/`, il arrive dans `.equipe/` et la consigne le cite par ce chemin.
3. **Livrables** : fichiers à créer ou modifier, et rien d'autre.
4. **Interfaces** : signatures exactes (noms, paramètres, types de retour), formats de données, valeurs imposées.
5. **Tests** : noms des tests et assertions attendues, cas limites inclus.
6. **Commande de test** : la commande exacte, utilisable sans réseau (voir Contraintes).
7. **Fini quand** : critères vérifiables (tests verts, commande, sortie attendue).
8. **Commit** : message exact. Le bac à sable de Codex interdit d'écrire dans `.git` : il dépose ce message dans
   `.equipe/message-commit.txt` (le préambule le lui dit) et `ia-delegue` commite pour lui.
9. **Compte rendu** : ce qu'on attend en retour (fichiers, résultat des tests, questions ouvertes).

Pour une relecture, remplacer 3 à 8 par : **Points à vérifier** (liste) et **Format de l'avis** (bloquant /
important / mineur, avec fichier et ligne).

## Contraintes des agents

| | Codex | Antigravity |
| --- | --- | --- |
| Réseau | aucun | recherche web via ses outils ; `curl`/`wget` refusés |
| Écriture | uniquement dans son clone | son clone (développement) ou `.equipe/` (relecture, recherche) |
| Commandes | toutes, dans le bac à sable | liste blanche (`moniteur/agents.py`, recopiée dans son préambule) : `git` (sans push/remote), `python`, `pytest`, `uv run`, `ls`, `cat`, `rg`, `grep`… ; en développement aussi `mkdir`, `cp`, `mv`, `find`, `sed`. **Toute autre commande annule sa session entière** |
| Installer un paquet | impossible | refusé |
| Ouvrir un port (même `127.0.0.1`) | impossible : tests HTTP/serveur en échec `PermissionError` | à vérifier |

Ce qui protège vraiment (mesuré) : le bac à sable de chaque agent bloque la lecture hors de son espace et le
réseau ; la liste blanche d'Antigravity n'est qu'une couche en plus (`python3` passe quand même). Les agents ne
reçoivent qu'un **environnement minimal** (PATH, HOME, langue…) : une variable à leur transmettre volontairement
doit commencer par `LABO_IA_AGENT_`. Après leur passage, `ia-delegue` traite leur espace comme hostile : aucune
commande git n'y est lancée, seuls les fichiers ordinaires sont recopiés dans une copie de confiance (pas les
liens, ni `.git`). Les commits intermédiaires de l'agent sont donc regroupés en un seul.

Commande de test à donner : `<dépôt>/.venv/bin/python -m pytest -q` (chemin absolu ; le `.venv` du dépôt d'origine
contient les dépendances de dev). Ne jamais donner `uv run --with …` ni `pip install` : sans réseau, ça échoue.
Tests qui ouvrent un port (serveur, client HTTP) : Codex les écrit mais ne peut pas les lancer ; Claude les lance
sur la branche avant la relecture et indique le résultat dans la consigne de relecture.

## Après une délégation

1. Lire `rapport.md` (chemin affiché par `ia-delegue`) et `notes-equipe.md` du chantier.
2. **Succès en développement** :
   - `git log --oneline <branche de départ>..ia/<agent>/<slug>` puis `git diff <branche de départ>...ia/<agent>/<slug>` ;
   - relecture par Antigravity si le code compte (`--lecture --depuis ia/<agent>/<slug>`) ;
   - corrections éventuelles par Codex (`--depuis ia/<agent>/<slug>`, nouvelle branche `-2`) ;
   - fusion par Claude : `git switch <branche de travail> && git merge --no-ff ia/<agent>/<slug>`, suite de tests
     complète, puis `git branch -d ia/<agent>/<slug>` (et les `-2`…).
   Si le rapport indique « Branche : — (aucun changement) », l'agent n'a rien modifié : lire son compte rendu.
3. **Échec** : le rapport donne la raison, les erreurs de l'agent et l'espace conservé
   (`~/.labo-ia/clones/…`). Corriger la consigne et relancer, ou reprendre la main ; supprimer l'espace ensuite.
4. Commiter la trace dans le hub (`hub/delegations/`) avec le reste de la session.

Quotas : `~/.gemini/bin/agy usage` pour Antigravity ; les jetons de chaque délégation sont dans le rapport.
Antigravity a deux quotas séparés : Gemini (par défaut) et « Claude and GPT ». Gemini épuisé →
`ia-delegue antigravity … --modele claude-opus-5-5-high` (liste : `~/.gemini/bin/agy models`) plutôt que d'attendre
ou de charger Codex. Attention : ce quota Claude est **petit** (« 5-hour third-party usage limit », épuisé en ~7 min
de développement le 2026-12-20, malgré « 100 % » affiché) : à réserver aux recherches et relectures courtes.

## Erreurs fréquentes

| Erreur | Conséquence | À faire |
| --- | --- | --- |
| `--chantier` = nom du dépôt | les notes d'équipe se dispersent | nom du sujet (`moniteur`) |
| Oublier `--depuis` alors que le travail est sur `construction` | l'agent part de `main`, sans le code récent | `--depuis construction` |
| Citer une maquette ou une fiche par son chemin dans le hub | l'agent ne peut pas la lire et travaille à l'aveugle | la copier dans `hub/delegations/<chantier>/` |
| Commande de test qui télécharge (`uv run --with`) | échec de Codex, sans réseau | `<dépôt>/.venv/bin/python -m pytest -q` |
| Demander à Antigravity de vérifier une URL avec `curl` | refusé par la liste de refus | demander une vérification par recherche web et des sources |
| Consigne qui exige d'Antigravity une commande hors liste (`chmod`, `npm`, `rm`…) | il refuse et le dit, ou sa session est annulée : « échec : commande refusée (hors liste blanche) : … » | passer par ses outils de fichiers ou `python3`, ou confier la tâche à Codex |
| Lancer `agy --mode plan` à la main | il n'exécute rien, il rend un plan | passer par `ia-delegue` |
| Fusionner sans relancer toute la suite | régressions invisibles | suite complète après chaque fusion |
| S'étonner du commit « ia-delegue : modifications non commitées » | l'agent n'a pas laissé de message | normal si `.equipe/message-commit.txt` manque ; renommer à la fusion si besoin |
| Commiter soi-même sur `main` du dépôt pendant une délégation de développement | faux « échec : main a été modifié » (le travail est quand même rapatrié) | commiter sur `main` après la délégation, ou l'ignorer en connaissance de cause |
| Répéter les interdits dans la consigne | consigne plus longue, rien de plus | ils sont dans le préambule |
