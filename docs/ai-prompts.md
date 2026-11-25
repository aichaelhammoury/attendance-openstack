# Prompts IA utilises (deploiement, Terraform, Swift)

## Sprint 02 — T10 · Réseau Neutron (E)

Outil : Claude Code (Claude Opus 5.5), du 21 au 22/11/2026.

Demandes (extraits) :

> nous sommes dans le sprint 2 alors je suis la personne E [...] je voudrais réaliser ma tâche dans sprint 2

> alors faire tout ce qui reste et tout ce qui est nécessaire svp mais il faut dire ce qui reste et ce qui n'est pas fait

Réponse :

- `infra/network/setup.sh` : création relançable du réseau `private-net` (10.0.0.0/24), du routeur `attendance-router`, du security group `attendance-sg` (22, 443, 6443) et de la VM CirrOS de test avec IP flottante. Option `--delete-vm` pour l'étape 16.
- `docs/reseau-openstack.md` : schéma, justification des ports, vérifications, emplacements des captures.

Exécution sur le DevStack de l'équipe (25/11/2026) : script lancé par E depuis son PC via Tailscale, avec `user-e`. L'IA a aidé à diagnostiquer que le catalogue annonçait l'adresse interne de WSL2 (172.20.208.98) et à configurer `clouds.yaml` avec des `*_endpoint_override` vers l'adresse Tailscale. Tout a été créé du premier coup ; SSH + `ping 8.8.8.8` validés depuis l'hôte DevStack (0 % de perte). Correction ajoutée ensuite : `--delete-vm` vérifie la connexion avant de conclure que la VM n'existe pas.

