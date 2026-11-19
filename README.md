\# Gestion d'absence par reconnaissance faciale sur OpenStack



Projet cloud : DevStack, Kubernetes, Kafka, PostgreSQL, Swift.



\## Structure du dépôt



| Dossier | Contenu |

|---|---|

| `services/` | Les 5 microservices |

| `infra/terraform/` | Terraform (Swift) |

| `infra/heat/` | Modèles Heat (VM) |

| `k8s/` | Manifestes Kubernetes |

| `docs/` | Documentation et prompts IA |



\## Règles de travail



\- Pas de push direct sur `main` : chacun travaille sur une branche (`feature/nom-de-la-tache`) et ouvre une pull request relue par un coéquipier.

\- Aucun secret ni photo dans Git (le `.gitignore` aide, mais restez vigilants).

\- Chaque prompt IA est noté dans `docs/ai-prompts.md`.

\- Une tâche est « Done » quand : code fusionné via PR relue, tests verts, note dans `docs/`, statut mis à jour dans le tableau.



\## Équipe



A (cloud), B (backend), C (IA), D (interface), E (DevOps)

