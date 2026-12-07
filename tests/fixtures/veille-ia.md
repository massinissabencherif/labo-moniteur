# Projet — Veille IA automatisée (phase 1)

## Objectif

Une veille sur l'écosystème IA (MCP, skills, plugins, agents, harnais, modèles, ServiceNow IA) qui tourne seule
chaque nuit sur le VPS et publie le digest du jour sur une page web. Premier projet du portfolio.

## Architecture

```
sources.yaml → collecteurs (rss | json_api | scrape) → SQLite (dédoublonnage par URL normalisée)
            → tri + résumé par l'IA → data/digest-AAAA-MM-JJ.json → page web
Exécution : conteneur Docker + tâche planifiée nocturne sur le VPS
```

Stack : Python 3.12, httpx, feedparser, selectolax, SQLite, Pydantic, Docker.
Contraintes : User-Agent explicite, timeouts, retries, robots.txt respecté ; une source en échec ne bloque pas les autres.

## Étapes

1. [ ] Collecte des 15 sources P1 + rapport OK / KO par source
2. [ ] Stockage SQLite, dédoublonnage, JSON du jour
3. [ ] Tri et résumé par l'IA (famille, score d'intérêt, résumé 2 lignes) — comparer petit modèle local vs API
4. [ ] Déploiement VPS : conteneur, tâche nocturne, logs, alerte en cas d'échec
5. [ ] Page web : digest du jour, filtres par famille, archive
6. [ ] Élargir aux sources P2

**Terminé quand** : digest en ligne chaque matin, sans intervention, 7 jours d'affilée.

## Sources P1

| # | Source | Accès attendu | Point d'entrée |
| --- | --- | --- | --- |
| 1 | Changelog Claude Code | RSS natif | https://code.claude.com/docs/en/changelog (flux annoncé /changelog/rss.xml ; alt. github.com/anthropics/claude-code/releases.atom) |
| 2 | Anthropic News | scraping (pas de RSS officiel) | https://www.anthropic.com/news |
| 3 | Anthropic Engineering | scraping | https://www.anthropic.com/engineering |
| 4 | Blog Claude | scraping | https://claude.com/blog |
| 5 | OpenAI News | RSS à trouver | https://openai.com/news |
| 6 | Now Assist Suite release notes | scraping (une page par release) | https://www.servicenow.com/docs/r/store-release-notes |
| 7 | Communauté ServiceNow, blog IA (Otto) | RSS du forum à trouver | https://www.servicenow.com/community/servicenow-otto-blog/bg-p/now-assist-blog |
| 8 | Registre MCP officiel | API paginée (ne garder que les nouveautés) | https://registry.modelcontextprotocol.io/v0/servers |
| 9 | skills.sh | scraping du classement | https://skills.sh |
| 10 | Claude Code Marketplaces | essayer /llms-full.txt | https://claudemarketplaces.com |
| 11 | GitHub Trending | scraping, filtrer IA | https://github.com/trending |
| 12 | Hacker News | API Algolia (mots-clés + score min.) | https://hn.algolia.com/api/v1/search_by_date |
| 13 | AINews (smol.ai) | RSS | https://news.smol.ai |
| 14 | Latent Space | RSS Substack /feed | https://www.latent.space |
| 15 | Simon Willison | Atom | https://simonwillison.net |

PulseMCP (P1) n'est accessible que par newsletter : hors collecte automatique pour l'instant.
Liste complète des 37 sources : `../sources/sources-veille.md`.

## Statut

Étape 1 pas commencée. Le dossier de code `../veille-ia` existe mais il est vide : pas de code, pas de dépôt git.

## Prochaine étape

Étape 1 : collecte des sources P1 avec rapport OK / KO.

## Blocages

Aucun.

## Journal

- 2026-11-25 : cartographie des 37 sources (17 P1).
- 2026-11-27 : brief de l'étape 1 rédigé pour Claude Code. Avancement réel à vérifier dans `../veille-ia`.
- 2026-12-07 : vérification. Le dossier de code est vide, donc l'étape 1 n'a pas démarré. Dossier renommé `veille_ia` → `veille-ia`.
