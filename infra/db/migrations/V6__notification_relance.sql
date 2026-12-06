-- V6 : relance des e-mails en échec (T29, notification-service, rôle D)
-- Numérotation : V4 = T22 (#48), V5 = rôle face_recognition (#50), V6 = T29 (#44), V7 = T27 (#52).
--
-- POST /notifications/{id}/retry (T04) doit pouvoir renvoyer un e-mail échoué : il faut donc garder
-- l'adresse complète et les paramètres du modèle tant que l'envoi n'a pas réussi.
-- Dès que l'e-mail part (status = SENT), les deux colonnes sont vidées : l'historique ne garde
-- alors que l'adresse masquée (recipient_masked), comme le prévoit le contrat T04.
-- La contrainte ci-dessous empêche de garder une adresse complète sur un envoi réussi.

ALTER TABLE notification.notifications
  ADD COLUMN recipient varchar(100),
  ADD COLUMN params    jsonb;

ALTER TABLE notification.notifications
  ADD CONSTRAINT notifications_sent_sans_donnees
  CHECK (status <> 'SENT' OR (recipient IS NULL AND params IS NULL));

COMMENT ON COLUMN notification.notifications.recipient IS
  'Adresse complète, gardée seulement tant que status <> SENT (relance), puis NULL';
COMMENT ON COLUMN notification.notifications.params IS
  'Paramètres du modèle, gardés seulement tant que status <> SENT (relance), puis NULL';
