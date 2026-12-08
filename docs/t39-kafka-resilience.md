# T39 · Résilience de Kafka (Sprint 08, D)

Objectifs du guide :
1. 3 brokers Strimzi, facteur de réplication 3, `min.insync.replicas` 2 (ou 1 broker documenté comme limite) ;
2. un groupe de consommateurs par service, livraison « au moins une fois » avec traitement idempotent ;
3. test de rafale : 200 photos d'un coup, aucune perdue, la file se vide.

Ce document traite le **point 2**. Les points 1 et 3 suivent dans d'autres PR.

## Point 2 : audit des consommateurs (08/12/2026)

Kafka livre « au moins une fois » : un message peut arriver deux fois. Ça arrive après un crash avant le commit de l'offset, ou pendant un rééquilibrage du groupe, quand des réplicas démarrent ou s'arrêtent (T36, T38). Deux cas à couvrir :
- **doublon successif** : le message est relu après coup ;
- **doublon simultané** : deux pods du même service traitent le même message au même moment.

| Consommateur | Topic lu | Groupe | Commit de l'offset | Doublon successif | Doublon simultané | Ce qu'il publie |
| --- | --- | --- | --- | --- | --- | --- |
| storage-worker (T21) | `photo.uploaded` | `storage-worker` | manuel, après traitement | `processed_events` ; chaque étape se rejoue sans effet : même objet Swift, upsert `class_photos`, `ON CONFLICT` | sans danger : toutes les étapes sont idempotentes | `photo.stored`, `event_id` = uuid5 de l'événement reçu |
| face-recognition (T28) | `photo.stored` | `face-recognition-service` | manuel, après publication | `faces.processed_events` | verrou `pg_advisory_xact_lock` sur l'`event_id`, dans la transaction | `faces.recognized`, `event_id` = uuid5 de l'événement reçu |
| reference-embedding-worker (T18) | `reference.photo.uploaded` | `reference-embedding-worker` | manuel, après traitement | embedding déjà présent pour ce portrait → ignoré | lignes `consents` et `reference_photos` verrouillées (`FOR UPDATE`) | rien |
| attendance-service (T27, T32) | `faces.recognized` | `attendance-service` | manuel, après traitement | `INSERT … ON CONFLICT DO NOTHING RETURNING` dans la même transaction | même mécanisme, atomique | `attendance.generated`, `event_id` = uuid5 de la séance |
| notification-service (T29) | `attendance.generated`, `notification.requested` | `notification-service` | manuel, après traitement | `processed_events` + notification `UNIQUE(source_event_id)` : un e-mail déjà parti n'est pas renvoyé | **corrigé dans cette PR** (voir ci-dessous) | rien (e-mail) |

**Conclusion :**
- un groupe par service : oui, 5 groupes distincts ;
- commit manuel de l'offset seulement après le traitement, partout ;
- tout ce qui est republié porte un `event_id` déterministe (uuid5) : un retraitement produit le même `event_id`, que le service suivant reconnaît comme doublon ;
- les doublons successifs sont déjà couverts par des tests dans chaque service.

### Le cas corrigé : deux e-mails pour le même message
Avec 2 réplicas de notification-service, deux pods pouvaient traiter le même `attendance.generated` en même temps :
- les deux trouvaient la notification `PENDING` ;
- les deux envoyaient l'e-mail.

Correction dans `app/notifier.py` et `app/repository.py` :
- avant de traiter un message, le pod prend un verrou PostgreSQL sur son `event_id` (`pg_try_advisory_lock`) ;
- si un autre pod l'a déjà, le message est relu plus tard (`TransientError`, offset non commité). Au nouvel essai, il est déjà traité, donc ignoré ;
- le verrou est lié à la connexion : PostgreSQL le libère tout seul si le pod meurt.

C'est le même principe que le verrou de face-recognition.

**Vérifié :**
- 2 nouveaux tests : un autre pod tient le message, donc aucun e-mail ; et le verrou est libéré même en cas d'erreur. 55 tests OK ;
- sur un vrai PostgreSQL, avec deux connexions jouant les deux pods :
  - le pod A obtient le message, le pod B non ;
  - le pod B l'obtient une fois que A a fini ;
  - le pod B l'obtient aussi quand A meurt en tenant le verrou.

### Limites assumées
- **SMTP** : si le pod meurt entre l'envoi de l'e-mail et l'écriture « SENT », l'e-mail repartira au redémarrage. Aucun serveur SMTP ne permet d'envoyer « exactement une fois ». On garde donc le doublon rare plutôt que la perte.
- **reference-embedding-worker** : pas de contrainte `UNIQUE (reference_photo_id, model_version)` sur `faces.embeddings`. Les verrous de ligne suffisent aujourd'hui ; une contrainte serait une protection de plus, à proposer à C.
- **storage-worker** : rejouer un message remet à zéro le `delete_at` de la photo (durée de conservation recalculée). L'effet est négligeable : quelques secondes de plus.
