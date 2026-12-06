-- V7 : résultats de la reconnaissance faciale par photo (T27, attendance-service, rôle B)
--
-- attendance-service consomme faces.recognized (un message par photo, y compris les échecs) et garde :
--   - sur la photo : son état final (RECOGNIZED ou FAILED), le nombre de visages détectés et inconnus ;
--   - une ligne par étudiant reconnu sur la photo, avec son score de similarité.
-- GET /sessions/{id}/recognized en déduit, par étudiant, le meilleur score sur toutes les photos.
-- La comparaison avec la liste officielle (P/A) viendra avec T32 et écrira dans attendance.attendance.
-- Numéro V7 : V4 = T22 (#48), V5 = rôle face_recognition (#50), V6 = notification (#44).

ALTER TABLE attendance.class_photos
  ADD COLUMN unknown_faces int CHECK (unknown_faces >= 0),
  ADD COLUMN error_code    varchar(30),
  ADD COLUMN recognized_at timestamptz;

CREATE TABLE attendance.recognized_faces (
  photo_id    uuid NOT NULL REFERENCES attendance.class_photos (id) ON DELETE CASCADE,
  session_id  uuid NOT NULL REFERENCES attendance.sessions (id) ON DELETE CASCADE,
  student_id  uuid NOT NULL,  -- pas de clé étrangère : l'effacement RGPD (T42) anonymise sans casser l'historique
  score       numeric(4,3) NOT NULL CHECK (score BETWEEN -1 AND 1),
  PRIMARY KEY (photo_id, student_id)
);

CREATE INDEX ON attendance.recognized_faces (session_id);
