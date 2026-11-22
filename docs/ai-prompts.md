# Prompts IA utilises (deploiement, Terraform, Swift)

## Sprint 02 — T10 · Réseau Neutron (E)

Outil : Claude Code (Claude Opus 5.5), du 21 au 22/11/2026.

Demandes (extraits) :

> nous sommes dans le sprint 2 alors je suis la personne E [...] je voudrais réaliser ma tâche dans sprint 2

> alors faire tout ce qui reste et tout ce qui est nécessaire svp mais il faut dire ce qui reste et ce qui n'est pas fait

Réponse :

- `infra/network/setup.sh` : création relançable du réseau `private-net` (10.0.0.0/24), du routeur `attendance-router`, du security group `attendance-sg` (22, 443, 6443) et de la VM CirrOS de test avec IP flottante. Option `--delete-vm` pour l'étape 16.
- `docs/reseau-openstack.md` : schéma, justification des ports, vérifications, emplacements des captures.

Exécution sur le DevStack de l'équipe : _(à compléter par E après le test)_

