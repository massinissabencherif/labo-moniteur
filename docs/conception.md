# Conception — labo-moniteur (moniteur des agents + délégation)

Statut : **validé par Massi le 2026-12-07** (avec l'ajout « collaboration entre IA »). Relu par Antigravity (rôle constructeur) : ses 7 questions ont reçu
une réponse dans ce document. Les décisions techniques prises par Claude sont marquées *(choix de Claude)*.

## Intention

Massi travaille avec trois IA : Claude (Claude Code, architecte principal), Codex (OpenAI) et Antigravity (Google).
Il veut :

1. **Une vraie hiérarchie** : Claude pilote et délègue à Codex et Antigravity pour aller plus loin
   et économiser les tokens Claude ; Claude garde la décision, la relecture et l'intégration.
2. **Une page pour suivre le travail** : en direct pendant qu'une IA bosse, et « au repos » pour voir
   les dernières avancées.

C'est aussi une pièce de portfolio : un système de monitoring de ses propres agents IA, développé en
parallèle des projets. C'est la première brique du tableau de bord prévu en phase 3 (hub MCP « marionnettiste »).

## Objectifs

- Chaque action de Claude, Codex ou Antigravity apparaît sur la page en moins de ~3 s, en une phrase en français.
- La page montre qui est actif, ce qu'il fait, l'avancement du projet en cours et les dernières avancées.
- Claude délègue une tâche à Codex ou Antigravity avec une seule commande, qui impose les règles de la hiérarchie
  et laisse une trace (consigne + rapport).
- Aucun coût en tokens pour alimenter le journal (pas d'appel à une IA pour résumer).

## Non-objectifs (pour cette version)

- Accès hors du Mac (téléphone, VPS) : prévu plus tard, le format doit le permettre.
- Agir depuis la page (arrêter un agent, envoyer une consigne) : lecture seule.
- Authentification, multi-utilisateurs, recherche dans l'historique, statistiques.

## Anti-objectifs (échec même si « ça marche »)

- Un secret (mot de passe, clé API, token) écrit en clair dans le journal ou affiché.
- Une session Claude ralentie, bloquée ou cassée par le hook.
- Le journal qui capture les sessions hors labo (cours, perso).
- La page accessible depuis le réseau.
- Un agent délégué qui pousse sur GitHub, touche au VPS ou travaille directement sur `main`.

## Contraintes

- macOS (Apple Silicon), local uniquement, serveur sur `127.0.0.1`.
- Python 3 de la bibliothèque standard uniquement à l'exécution (pas de dépendances). `pytest` en dev via `uv`.
- Page : un seul fichier HTML, CSS et JS intégrés, aucune ressource externe (pas de CDN, pas de police web).
- Langue : français (interface, résumés, code commenté en français).
- Style validé : logiciel Windows 2000 (maquette « contenu-v1 »).
- Dépôt séparé `~/Desktop/labo-moniteur`, référencé depuis le hub.

## Approches envisagées

| | Approche | Verdict |
| --- | --- | --- |
| **A** | Journal JSONL + mini-serveur Python ; la page relit les nouvelles lignes toutes les 2 s | **Retenue** (choix de Claude, Massi a délégué la technique) : la plus simple et robuste, rien à installer |
| B | Même journal, le serveur pousse chaque ligne (Server-Sent Events) | Écartée : plus de code pour un gain invisible à 2 s près |
| C | SQLite + API | Écartée pour l'instant : à envisager lors du passage sur le VPS |

Emplacement : dépôt séparé plutôt que dans le hub (décidé avec Massi) — le hub est privé et ne contient pas de code ;
un dépôt séparé pourra être public comme vitrine.

## Vue d'ensemble

```
Claude Code ──hooks──▶ moniteur.hook_claude ─┐
                                              ├─▶ ~/.labo-ia/journal/AAAA-MM-JJ.jsonl ◀── serveur (127.0.0.1:8765) ◀── page (toutes les 2 s)
ia-delegue codex|antigravity ─flux JSON──────┘                                               │
                                                                                              └── avancées : git log + fiches du hub
```

## Ce qui est décidé

### 1. Journal

- Un fichier par jour : `~/.labo-ia/journal/AAAA-MM-JJ.jsonl`, hors de tout dépôt, jamais versionné.
- Une ligne JSON par événement :

```json
{"v":1,"ts":"2026-12-07T20:31:07+01:00","agent":"claude","session":"…","projet":"hub",
 "type":"action","resume":"Active le pare-feu UFW","detail":"sudo ufw --force enable","statut":null}
```

  - `agent` : `claude` | `codex` | `antigravity`
  - `type` : `statut` (changement d'état d'un agent) | `action` (commande, modification) | `lecture` (lecture,
    recherche de fichiers) | `message` (texte de l'agent) | `erreur` | `delegation` (début/fin d'une délégation)
  - `statut` (uniquement si `type = statut`) : `actif` | `attente` | `inactif`
  - `projet` : nom du dossier racine du labo concerné (`hub`, `veille-ia`, `labo-moniteur`…)
  - `detail` : commande, chemin ou extrait, **masqué** puis tronqué à 2 000 caractères.
- Écritures concurrentes (hooks en parallèle + délégations) : ajout en fin de fichier sous verrou (`fcntl.flock`),
  jamais de lignes entremêlées.
- **Masquage des secrets** avant écriture : clés type `sk-…`, `ghp_…`, `github_pat_…`, `AKIA…`, `Bearer …`,
  `password=` / `token=` / `api_key=` et équivalents, blocs `-----BEGIN … PRIVATE KEY-----`, contenu de fichiers `.env`.
  Remplacés par `‹masqué›`. *(Choix de Claude :)* filtre purement textuel, sans lire les fichiers `.env` ;
  en plus, si la commande ou le chemin d'un événement mentionne un fichier `.env*`, tout le `detail` est remplacé
  par `‹masqué : .env›`. Pas de règle générique `CLE=VALEUR` (elle masquerait `PORT=8765 …`).
  Le même masquage s'applique à `consigne.md`, `rapport.md` et `notes-equipe.md` des délégations, versionnés dans le hub.

### 2. Configuration

`~/.labo-ia/config.toml` (lu avec `tomllib`) :

```toml
hub = "~/Desktop/hub"
racines = ["~/Desktop/hub", "~/Desktop/veille-ia", "~/Desktop/labo-moniteur"]  # seules sessions journalisées
projet_courant = "veille-ia"   # fiche hub/projets/<projet>.md pour la barre de progression
port = 8765
```

### 3. Capture des actions de Claude (hooks Claude Code)

- Hooks déclarés dans les réglages **utilisateur** de Claude Code (`~/.claude/settings.json`), pour couvrir tous
  les dépôts du labo ; le filtre `racines` exclut les autres sessions (le script sort immédiatement si le `cwd`
  n'est pas sous une racine).
- Un seul script `moniteur.hook_claude` lit le JSON du hook sur l'entrée standard et écrit au plus un événement.
- Règles :
  - début de demande (`UserPromptSubmit`) → `statut: actif` + `message` « Nouvelle demande » (200 premiers caractères en détail, masqués) ;
  - fin de tour (`Stop`) → `statut: attente` ; fin de session → `statut: inactif` ;
  - après chaque outil (`PostToolUse`) → `action` ou `lecture` :
    - Bash : `resume` = le champ `description` de l'outil (déjà en français), `detail` = la commande ;
    - Edit / Write : « Modifie `<fichier>` » / « Écrit `<fichier>` » ;
    - Read / Grep / Glob : type `lecture` ;
    - outil en échec → type `erreur` ;
  - sous-agents (`SubagentStop`) → `message` « Sous-agent terminé ».
- **Le hook ne doit jamais gêner Claude** : il sort toujours avec le code 0, ne produit rien sur la sortie standard,
  avale toute exception (trace dans `~/.labo-ia/hook-erreurs.log`) et reste sous ~100 ms.

### 4. Délégation : `ia-delegue` (la hiérarchie)

Commande unique utilisée par Claude :

```
ia-delegue codex|antigravity --chantier <nom> --titre <slug> --consigne <fichier.md>
           [--repo <chemin> [--lecture] [--depuis <branche>]] [--recherche]
           [--effort low|medium|high|xhigh] [--delai 30m]
```

- **Rôles** : Codex = développeur (écrit le code et les tests) ; Antigravity = chercheur et relecteur
  (recherche web, second avis sur le code). Claude = architecte : consignes, relecture, décisions, intégration,
  commits sur `main`, seul à toucher au VPS et à GitHub.
- **Trois modes** (exactement un, sinon erreur) :

  | Mode | Options | Espace de travail | Retour |
  | --- | --- | --- | --- |
  | Développement | `--repo` | clone isolé, branche `ia/<agent>/<slug>` | la branche est rapatriée dans le vrai dépôt |
  | Relecture | `--repo --lecture` | clone isolé, lecture seule | rapport uniquement, aucune branche |
  | Recherche | `--recherche` | dossier vide temporaire | rapport uniquement |

  Codex est accepté dans les trois modes mais n'a jamais le réseau ; la recherche web est le rôle d'Antigravity.
- **Isolation par clone local sans remote** *(choix de Claude, suite à la relecture)* : plutôt qu'un `git worktree`
  (qui partage le `.git` du vrai dépôt, donc `main`, et que le bac à sable de Codex peut empêcher d'écrire),
  `ia-delegue` fait `git clone --no-local <repo> ~/.labo-ia/clones/<repo>-<slug>`, **supprime le remote `origin`**
  et crée la branche `ia/<agent>/<slug>`. L'agent ne peut ni pousser (pas de remote) ni toucher au vrai `main`.
  - L'agent commite sur sa branche dans le clone ; à la fin, `ia-delegue` commite ce qui reste
    (« ia-delegue : modifications non commitées »), puis `git fetch <clone> ia/<agent>/<slug>` depuis le vrai dépôt.
  - Le clone est supprimé après rapatriement ; il est conservé en cas d'échec (chemin indiqué dans le rapport).
  - `--titre` déjà utilisé → suffixe `-2`, `-3`… Les branches `ia/*` sont supprimées par Claude après fusion.
- **Règles injectées** en tête de chaque consigne (préambule fixe) : ne pas pousser, ne pas toucher à `main`,
  ne pas accéder au VPS ni à SSH, ne pas lire `.env`, ne pas installer de logiciel global, terminer par un compte rendu
  (ce qui est fait, ce qui reste, points d'attention).
- **Garde-fous techniques** *(choix de Claude)* :
  - Environnement des agents nettoyé : sans `SSH_AUTH_SOCK`, avec `GIT_SSH_COMMAND=false` et `GIT_TERMINAL_PROMPT=0`.
  - Codex : `codex exec --json -C <clone>`, `-s workspace-write` (développement) ou `-s read-only` (relecture,
    recherche). Le réseau est coupé dans ces deux modes : ni push, ni SSH.
  - Antigravity : `agy -p --output-format stream-json --sandbox` lancé dans le clone, `--mode accept-edits`
    (développement) ; en relecture et recherche, mode par défaut borné par les permissions (*écart constaté à la
    construction : `--mode plan` n'exécute aucune commande et rend seulement un plan*). **Constat du 2026-12-07** : en mode non interactif,
    tout outil non autorisé est refusé d'office (par exemple une commande shell). `ia-delegue` passe donc une
    **liste blanche** via `--settings '{"permissions":{"allow":[…]}}'` : lecture/écriture de fichiers dans le clone,
    et commandes `git` (sauf `push`/`remote`), `python`, `pytest`, `uv run`, `ls`, `cat`, `rg`. `ssh`, `scp`, `curl`
    vers le VPS et `git push` n'y figurent jamais. Jamais `--dangerously-skip-permissions`.
  - `--effort` est transmis tel quel aux deux : `-c model_reasoning_effort=<niveau>` pour Codex, `--effort <niveau>`
    pour `agy`, qui accepte les mêmes niveaux.
  - Après exécution : le vrai `main` n'a pas bougé (comparaison du commit avant/après).
- **Binaires** : Codex est résolu à chaque appel comme la version la plus récente de
  `~/.vscode/extensions/openai.chatgpt-*-darwin-arm64/bin/macos-aarch64/codex` (le chemin change à chaque mise à jour
  de l'extension) ; Antigravity : `~/.gemini/bin/agy`.
- **Traduction en direct** des flux vers le journal (formats observés le 2026-12-07) :
  - Codex : `item.started`/`item.completed` de type `command_execution` → `action` (commande, code de sortie ≠ 0 → `erreur`) ;
    `file_change` → `action` « Modifie … » ; `agent_message` → `message` ; `turn.completed` → fin + jetons utilisés.
  - Antigravity : `step_update` avec `step_type = tool` et `state = DONE` → `action` (`tool_info.parameters`) ;
    `agent_response` : texte reconstitué à partir des `text_delta`, un seul `message` quand `state = DONE` ;
    `result` → fin.
  - Début et fin de délégation → `delegation` + `statut` actif/inactif de l'agent.
- **Collaboration entre IA** (exigence de Massi : l'isolation ne doit pas empêcher les IA de travailler ensemble
  et de se transmettre les informations) :
  - **Dossier de chantier** : `hub/delegations/<chantier>/`, partagé par toutes les délégations d'un même chantier
    (ex. `veille-etape1`). Il contient un sous-dossier par délégation (`AAAA-MM-JJ-HHMM-<agent>-<slug>/consigne.md`
    et `rapport.md`) et `notes-equipe.md`, le fil de ce que chacun doit savoir.
  - **Avant** chaque délégation, `ia-delegue` copie le dossier de chantier dans l'espace de travail de l'agent sous
    `.equipe/` (exclu de git via `.git/info/exclude`). Le préambule demande de le lire en premier.
  - **Après**, `ia-delegue` récupère `.equipe/a-transmettre.md` s'il a été écrit par l'agent et l'ajoute à
    `notes-equipe.md` (daté, signé de l'agent, masqué).
  - **Partir du travail d'un autre** : `--depuis <branche>` crée la branche de l'agent à partir d'une branche
    existante (ex. `ia/codex/collecteur-rss`), en développement comme en relecture.
  - **Relais par Claude uniquement** : les agents ne s'appellent jamais entre eux. C'est Claude qui enchaîne les
    délégations (ex. recherche Antigravity → code Codex → relecture Antigravity → correction Codex → fusion par Claude).
    Ce choix garde le contrôle des quotas et évite les boucles.
  - Chaque relais apparaît dans le journal (type `delegation`, ex. « Codex → Antigravity : relecture de collecteur-rss »).
- **Trace** : le dossier de chantier est versionné dans le hub. Le rapport contient le dernier message de l'agent,
  `git diff --stat`, la durée et les jetons utilisés.
- **Sortie** : chemin du rapport et code de retour (0 succès, ≠ 0 échec ou délai dépassé). Claude relit le diff de la
  branche avant toute fusion, qu'il fait lui-même.

### 5. Serveur

- `labo-moniteur serve` : `http.server` de la bibliothèque standard, lié à `127.0.0.1:<port>`.
- `GET /` → la page.
- `GET /api/evenements?apres=<curseur>` → nouveaux événements depuis le curseur (au premier appel : les 200 derniers,
  en remontant sur les jours précédents si besoin) + nouveau curseur.
- `GET /api/avancees` → derniers commits (sujet, date, dépôt) du hub et des dépôts des `racines` (10 au total),
  progression du projet courant = cases cochées / total dans la section « Étapes » de `hub/projets/<projet>.md`,
  avec l'intitulé de la prochaine étape.
  - Format existant (ex. `veille-ia.md`) : titre `## Étapes`, puis une liste numérotée plate
    `1. [ ] Texte` / `1. [x] Texte`, sans sous-niveaux. La section s'arrête au titre `##` suivant.
    Seules les lignes de premier niveau comptent ; la prochaine étape est la première `[ ]`.
    `projets/moniteur.md` suivra ce format.
- Démarrage manuel ; un agent `launchd` optionnel (`labo-moniteur installer`) le lance à l'ouverture de session.

### 6. Page (style Windows 2000, lecture seule)

Fidèle à la maquette validée : `hub/conception/maquettes/contenu-v1.html`. C'est un fragment HTML/CSS statique
(à ouvrir dans un navigateur) dont il faut reprendre la disposition et les styles : deux colonnes (42 % à gauche
avec ①②③ empilés, journal ④ à droite), barre de menus, barre d'état. Le volet de détail du journal s'ajoute sous
la liste, dans le cadre ④. `style-retro.html` montre les trois styles proposés (B retenu).

- Fond bleu `#3a6ea5`, fenêtre `#d4d0c8` en relief, barre de titre dégradée `#0a246a → #a6caf0`,
  « Labo IA — Moniteur des agents », boutons de fenêtre décoratifs, barre de menus décorative, police Tahoma/Verdana.
- ① **Agents** : icône, nom, état (actif / en attente / inactif depuis HH:MM), action en cours et durée.
  Un agent « actif » sans événement depuis 10 min s'affiche « actif ? » (session probablement coupée).
- ② **Projet en cours** : barre de progression à blocs + « n / N étapes » + prochaine étape.
- ③ **Dernières avancées** : derniers commits (✔ date, sujet, dépôt).
- ④ **Journal en direct** : le plus récent en haut, heure + [agent] + résumé ; filtres Tous / Claude / Codex /
  Antigravity ; lectures en gris ; erreurs en rouge ; un clic sur une ligne la sélectionne (surbrillance bleue) et
  affiche le détail dessous. 500 lignes affichées au maximum.
- ⑤ **Barre d'état** : nombre d'agents actifs, nombre d'actions du jour, heure de dernière mise à jour ;
  « Serveur injoignable » si la page perd le serveur.
- Rafraîchissement : événements toutes les 2 s, avancées toutes les 60 s.

### 7. Dépôt `labo-moniteur`

```
labo-moniteur/
  README.md                 présentation (vitrine) + installation
  moniteur/                 journal.py, masquage.py, config.py, hook_claude.py, traducteurs.py, delegue.py, serveur.py, avancees.py
  web/index.html
  bin/ia-delegue, bin/labo-moniteur
  tests/                    + fixtures : flux réels Codex et Antigravity capturés le 2026-12-07
  docs/conception.md        copie de ce document
```

- Tests `pytest` : masquage, filtre des racines, traduction hook → événement, traduction des flux Codex et
  Antigravity (fixtures), API du serveur, calcul de progression. Vérification manuelle de la page.

### 8. Intégration au hub

- `projets/moniteur.md` (fiche projet), ligne dans `ROADMAP.md` (brique de la phase 3, réalisée en avance),
  entrées dans `decisions.md`.
- `CLAUDE.md` : section « Équipe IA » (rôles, règle « déléguer via `ia-delegue` », Claude seul sur VPS et GitHub).

## Laissé au constructeur

- Noms exacts des événements de hooks et champs de leur JSON (à vérifier dans la documentation Claude Code),
  dont la détection d'un outil en échec.
- Syntaxe exacte des règles de la liste blanche d'Antigravity (format `command(<cible>)` annoncé par ses messages
  d'erreur), à valider par un essai réel.
- Détails visuels de la page au-delà de la maquette, libellés exacts des résumés.
- Choix du port si 8765 est pris, format exact du curseur.
