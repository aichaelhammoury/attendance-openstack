-- Sprint 06 · données du test commun T28 + T27 sur le cluster (séance LN04, photo LN04/IMG_9719)
--
-- PAS une migration : à lancer UNE fois, à la main, sur la base du cluster (voir docs/sprint06-test-ln04.md).
-- Relançable sans doublon (ON CONFLICT DO NOTHING). Fausses identités : 27 étudiants « LN04-01 » à « LN04-27 »,
-- que la personne C associe aux 27 identités du dataset (consentements + photos de référence, puis T18).
-- Les UUID sont fixes : ils sont connus avant le lancement et listés dans docs/sprint06-test-ln04.md.
-- Compatible avec le schéma du cluster (V1…V7).

BEGIN;

INSERT INTO students.modules (id, code, title, semester)
VALUES ('89f14e4a-84f9-563c-acb8-043489b17bba', 'LN04-TEST', 'Test commun reconnaissance (Sprint 06)', 'S5')
ON CONFLICT DO NOTHING;

INSERT INTO students.students (id, cne, first_name, last_name, email) VALUES
  ('7f3c4481-6009-5dab-be21-1fc20bc84b93', 'LN04000001', 'Etudiant01', 'LN04', 'ln04-01@exemple.test'),
  ('c7743351-5ac0-560e-9268-83646a291ce4', 'LN04000002', 'Etudiant02', 'LN04', 'ln04-02@exemple.test'),
  ('1bf1410b-52e3-587e-8daa-2074ecc72184', 'LN04000003', 'Etudiant03', 'LN04', 'ln04-03@exemple.test'),
  ('0fc21906-bcbc-52c9-8ce5-1e820d939753', 'LN04000004', 'Etudiant04', 'LN04', 'ln04-04@exemple.test'),
  ('61666f98-9afb-5c1a-a16a-182224f89e07', 'LN04000005', 'Etudiant05', 'LN04', 'ln04-05@exemple.test'),
  ('2d0dfbc0-4edc-5bf4-be7c-94bc4a5056e4', 'LN04000006', 'Etudiant06', 'LN04', 'ln04-06@exemple.test'),
  ('5d19a7b6-ca19-5025-b607-e1acc6ed230d', 'LN04000007', 'Etudiant07', 'LN04', 'ln04-07@exemple.test'),
  ('b4adaa73-21bc-5a7a-8e3d-cb3318d5506e', 'LN04000008', 'Etudiant08', 'LN04', 'ln04-08@exemple.test'),
  ('204c5d17-e35f-5bee-9e40-877390d3e8f8', 'LN04000009', 'Etudiant09', 'LN04', 'ln04-09@exemple.test'),
  ('a345715d-73ed-5aeb-81c5-7df703be3891', 'LN04000010', 'Etudiant10', 'LN04', 'ln04-10@exemple.test'),
  ('5119d6b8-d8c5-5e47-b1da-a787911d00d0', 'LN04000011', 'Etudiant11', 'LN04', 'ln04-11@exemple.test'),
  ('d05146c7-d436-5316-b2bd-56b8c2ad5826', 'LN04000012', 'Etudiant12', 'LN04', 'ln04-12@exemple.test'),
  ('38606b54-d96b-5d16-97d6-f28e7a7e044e', 'LN04000013', 'Etudiant13', 'LN04', 'ln04-13@exemple.test'),
  ('36901776-eee1-5845-87df-69dac33d8470', 'LN04000014', 'Etudiant14', 'LN04', 'ln04-14@exemple.test'),
  ('3043c8e5-9727-572f-b734-06a55b9cf489', 'LN04000015', 'Etudiant15', 'LN04', 'ln04-15@exemple.test'),
  ('6bf9f1db-5893-5db2-b242-d81ae721fa98', 'LN04000016', 'Etudiant16', 'LN04', 'ln04-16@exemple.test'),
  ('ecfbe52f-b933-5fd9-bd16-d8b4979606e8', 'LN04000017', 'Etudiant17', 'LN04', 'ln04-17@exemple.test'),
  ('9648b7d9-16db-562e-b9cd-97f5f98b239f', 'LN04000018', 'Etudiant18', 'LN04', 'ln04-18@exemple.test'),
  ('acabb45f-bb00-5d9d-92ee-345e518077ee', 'LN04000019', 'Etudiant19', 'LN04', 'ln04-19@exemple.test'),
  ('6fa66b45-7aff-5977-bc58-571164223dff', 'LN04000020', 'Etudiant20', 'LN04', 'ln04-20@exemple.test'),
  ('571eeb50-9f36-59f3-b06c-beebbc20b1d9', 'LN04000021', 'Etudiant21', 'LN04', 'ln04-21@exemple.test'),
  ('1b756a0a-2d9d-599e-b20a-3936cea6c085', 'LN04000022', 'Etudiant22', 'LN04', 'ln04-22@exemple.test'),
  ('c81027bc-8882-5f9c-8c38-b7f839b4c215', 'LN04000023', 'Etudiant23', 'LN04', 'ln04-23@exemple.test'),
  ('491a2340-f168-50d4-8b48-f6c72718ffbc', 'LN04000024', 'Etudiant24', 'LN04', 'ln04-24@exemple.test'),
  ('acdf20d3-96e4-53f1-bbca-c3fd9ead6b16', 'LN04000025', 'Etudiant25', 'LN04', 'ln04-25@exemple.test'),
  ('a667f03f-79ae-558e-b10a-efed1bad23e6', 'LN04000026', 'Etudiant26', 'LN04', 'ln04-26@exemple.test'),
  ('ffca9007-66e6-524b-9adb-d1302534770e', 'LN04000027', 'Etudiant27', 'LN04', 'ln04-27@exemple.test')
ON CONFLICT DO NOTHING;

INSERT INTO students.enrollments (student_id, module_id, academic_year)
SELECT s.id, '89f14e4a-84f9-563c-acb8-043489b17bba', '2026-2027' FROM students.students s WHERE s.cne LIKE 'LN04%'
ON CONFLICT DO NOTHING;

INSERT INTO students.official_lists (module_id, student_id, academic_year, source)
SELECT '89f14e4a-84f9-563c-acb8-043489b17bba', s.id, '2026-2027', 'ln04-test.sql' FROM students.students s WHERE s.cne LIKE 'LN04%'
ON CONFLICT DO NOTHING;

INSERT INTO attendance.sessions (id, module_id, teacher_id, teacher_email, session_date, start_time, end_time, room)
VALUES ('3ad55924-340a-52dd-afe8-b454f399952a', '89f14e4a-84f9-563c-acb8-043489b17bba', 'admin-demo', 'admin-demo@exemple.test', '2026-12-21', '08:30', '10:30', 'LN04')
ON CONFLICT DO NOTHING;

INSERT INTO attendance.session_roster (session_id, student_id, cne, first_name, last_name, on_official_list)
SELECT '3ad55924-340a-52dd-afe8-b454f399952a', s.id, s.cne, s.first_name, s.last_name, true FROM students.students s WHERE s.cne LIKE 'LN04%'
ON CONFLICT DO NOTHING;

-- La photo, comme si le storage-worker l'avait rangée dans Swift : T27 n'enregistre un résultat
-- faces.recognized que pour une photo connue. photo_id choisi par la personne C ; D le passe à t28_session.py
-- (--photo-id), et C range LN04/IMG_9719 dans Swift sous ce nom d'objet (<session_id>/<photo_id>.png).
INSERT INTO attendance.class_photos (id, session_id, status, swift_container, swift_object, content_type,
                                     size_bytes, checksum, uploaded_by)
VALUES ('61da171d-f6fb-4b3a-a724-0dd89049c75c', '3ad55924-340a-52dd-afe8-b454f399952a', 'STORED', 'class-photos', '3ad55924-340a-52dd-afe8-b454f399952a/61da171d-f6fb-4b3a-a724-0dd89049c75c.png', 'image/png',
        1, repeat('0', 64), 'sprint06-test')  -- taille et empreinte indicatives : non utilisées par T27
ON CONFLICT DO NOTHING;

COMMIT;

-- Vérification : 27 | 27 | 1 | 1
SELECT (SELECT count(*) FROM students.students WHERE cne LIKE 'LN04%')                   AS etudiants,
       (SELECT count(*) FROM attendance.session_roster WHERE session_id = '3ad55924-340a-52dd-afe8-b454f399952a')   AS roster,
       (SELECT count(*) FROM attendance.sessions WHERE id = '3ad55924-340a-52dd-afe8-b454f399952a')                 AS seance,
       (SELECT count(*) FROM attendance.class_photos WHERE id = '61da171d-f6fb-4b3a-a724-0dd89049c75c')               AS photo;
