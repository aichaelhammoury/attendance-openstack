# Modèles de service : IaaS, PaaS, SaaS (T10, Sprint 02)

*Brouillon à relire par l'équipe. Il servira de base à la section « IaaS/PaaS/SaaS » du rapport (T50).*

Les trois modèles se distinguent par **ce que gère le fournisseur** et **ce que gère l'utilisateur**. Dans le projet, l'équipe joue successivement les deux rôles. Elle est cliente d'OpenStack (IaaS). Elle fournit elle-même la couche plateforme (PaaS). Enfin, elle livre une application aux enseignants (SaaS).

## Tableau

| Couche | Dans le projet | Services / outils | Qui fournit | Qui utilise |
| --- | --- | --- | --- | --- |
| **IaaS** | Machines virtuelles, réseau, stockage objet, images, orchestration, identité | Nova (VM), Neutron (réseau privé, routeur, security groups, IP flottantes), Swift (photos), Glance (image Ubuntu), Heat (stack de VM), Keystone (identités) | OpenStack (DevStack sur l'hôte de A) | L'équipe |
| **PaaS** | Plateforme d'exécution et services de données gérés par l'équipe | Kubernetes (k3s), PostgreSQL + pgvector, Kafka (Strimzi), ingress/TLS, CI/CD, Prometheus/Grafana | L'équipe (A, B, D, E) | Les développeurs des 5 microservices |
| **SaaS** | L'application de gestion des présences | UI web/mobile, services auth, étudiants, reconnaissance, présences et notification | L'équipe | Enseignants et administration |

## Qui gère quoi

| Élément | IaaS (OpenStack) | PaaS (équipe) | SaaS (enseignant) |
| --- | :---: | :---: | :---: |
| Matériel, hyperviseur, réseau physique | Fournisseur | Fournisseur | Fournisseur |
| VM, réseau virtuel, stockage | **Utilisateur** | Fournisseur | Fournisseur |
| Système d'exploitation des VM, Kubernetes | **Utilisateur** | Fournisseur | Fournisseur |
| Bases de données, Kafka, déploiement | **Utilisateur** | Fournisseur | Fournisseur |
| Code des microservices | **Utilisateur** | **Utilisateur** | Fournisseur |
| Données (photos, présences) | **Utilisateur** | **Utilisateur** | **Utilisateur** |

## Exemples concrets

- **IaaS** : E crée le réseau `private-net`, le routeur et le security group, puis démarre une VM (T10). A décrit les 3 VM du cluster dans un template Heat (T15). Terraform crée les conteneurs Swift (T11). L'équipe choisit les flavors, les images et les règles réseau. OpenStack gère la virtualisation.
- **PaaS** : un développeur pousse son code. La CI construit l'image (T20). Kubernetes la déploie, la redémarre en cas de panne et la réplique selon la charge (T38). Le développeur ne gère pas de VM. PostgreSQL et Kafka lui sont fournis sous forme de services prêts à l'emploi.
- **SaaS** : l'enseignant ouvre l'application dans son navigateur, se connecte, prend une photo de la classe et récupère la liste P/A. Il ne sait pas que Kafka, Swift ou Kubernetes existent.

## Remarques pour le rapport

- Le **PaaS est « fait maison »** : aucun fournisseur ne gère Kubernetes, PostgreSQL ni Kafka pour nous. Sur un cloud public, ces briques seraient des services managés (Magnum ou Trove sur OpenStack, ou leurs équivalents chez AWS, GCP et Azure). Ce point est à justifier dans la section coûts (T46).
- **Swift** est classé en IaaS, en tant que stockage brut fourni par OpenStack. Certains le classent en PaaS, car c'est un service de stockage accessible par API, sans disque à gérer. À trancher en équipe.
- En local (`docker-compose.dev.yml`), les mêmes briques PaaS tournent dans Docker, sans couche IaaS.
