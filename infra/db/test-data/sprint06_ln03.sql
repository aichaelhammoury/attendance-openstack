-- Sprint 06 · données du test commun T28 + T27 sur le cluster (séance LN03, photo LN03/IMG_9560.png)
--
-- PAS une migration : à lancer UNE fois, à la main, sur la base du cluster (voir docs/sprint06-test-ln03.md).
-- Relançable sans doublon (ON CONFLICT DO NOTHING). Fausses identités : 13 étudiants « LN03-01 » à « LN03-13 »,
-- que la personne C associe aux 13 dossiers de références de son manifeste (consentements + photos, puis T18).
-- Les UUID sont fixes : ils sont connus avant le lancement et listés dans docs/sprint06-test-ln03.md.
-- Compatible avec le schéma actuel du cluster (V1…V6) et avec V4 (#48) et V7 (#52).

BEGIN;

INSERT INTO students.modules (id, code, title, semester)
VALUES ('89f14e4a-84f9-563c-acb8-043489b17bba', 'LN03-TEST', 'Test commun reconnaissance (Sprint 06)', 'S5')
ON CONFLICT DO NOTHING;

INSERT INTO students.students (id, cne, first_name, last_name, email) VALUES
  ('7f3c4481-6009-5dab-be21-1fc20bc84b93', 'LN03000001', 'Etudiant01', 'LN03', 'ln03-01@exemple.test'),
  ('c7743351-5ac0-560e-9268-83646a291ce4', 'LN03000002', 'Etudiant02', 'LN03', 'ln03-02@exemple.test'),
  ('1bf1410b-52e3-587e-8daa-2074ecc72184', 'LN03000003', 'Etudiant03', 'LN03', 'ln03-03@exemple.test'),
  ('0fc21906-bcbc-52c9-8ce5-1e820d939753', 'LN03000004', 'Etudiant04', 'LN03', 'ln03-04@exemple.test'),
  ('61666f98-9afb-5c1a-a16a-182224f89e07', 'LN03000005', 'Etudiant05', 'LN03', 'ln03-05@exemple.test'),
  ('2d0dfbc0-4edc-5bf4-be7c-94bc4a5056e4', 'LN03000006', 'Etudiant06', 'LN03', 'ln03-06@exemple.test'),
  ('5d19a7b6-ca19-5025-b607-e1acc6ed230d', 'LN03000007', 'Etudiant07', 'LN03', 'ln03-07@exemple.test'),
  ('b4adaa73-21bc-5a7a-8e3d-cb3318d5506e', 'LN03000008', 'Etudiant08', 'LN03', 'ln03-08@exemple.test'),
  ('204c5d17-e35f-5bee-9e40-877390d3e8f8', 'LN03000009', 'Etudiant09', 'LN03', 'ln03-09@exemple.test'),
  ('a345715d-73ed-5aeb-81c5-7df703be3891', 'LN03000010', 'Etudiant10', 'LN03', 'ln03-10@exemple.test'),
  ('5119d6b8-d8c5-5e47-b1da-a787911d00d0', 'LN03000011', 'Etudiant11', 'LN03', 'ln03-11@exemple.test'),
  ('d05146c7-d436-5316-b2bd-56b8c2ad5826', 'LN03000012', 'Etudiant12', 'LN03', 'ln03-12@exemple.test'),
  ('38606b54-d96b-5d16-97d6-f28e7a7e044e', 'LN03000013', 'Etudiant13', 'LN03', 'ln03-13@exemple.test')
ON CONFLICT DO NOTHING;

INSERT INTO students.enrollments (student_id, module_id, academic_year)
SELECT s.id, '89f14e4a-84f9-563c-acb8-043489b17bba', '2026-2027' FROM students.students s WHERE s.cne LIKE 'LN03%'
ON CONFLICT DO NOTHING;

INSERT INTO students.official_lists (module_id, student_id, academic_year, source)
SELECT '89f14e4a-84f9-563c-acb8-043489b17bba', s.id, '2026-2027', 'ln03-test.sql' FROM students.students s WHERE s.cne LIKE 'LN03%'
ON CONFLICT DO NOTHING;

INSERT INTO attendance.sessions (id, module_id, teacher_id, teacher_email, session_date, start_time, end_time, room)
VALUES ('3ad55924-340a-52dd-afe8-b454f399952a', '89f14e4a-84f9-563c-acb8-043489b17bba', 'admin-demo', 'admin-demo@exemple.test', '2026-12-21', '08:30', '10:30', 'LN03')
ON CONFLICT DO NOTHING;

INSERT INTO attendance.session_roster (session_id, student_id, cne, first_name, last_name, on_official_list)
SELECT '3ad55924-340a-52dd-afe8-b454f399952a', s.id, s.cne, s.first_name, s.last_name, true FROM students.students s WHERE s.cne LIKE 'LN03%'
ON CONFLICT DO NOTHING;

-- La photo, comme si le storage-worker l'avait rangée dans Swift : T27 n'enregistre un résultat
-- faces.recognized que pour une photo connue. photo_id choisi par la personne C ; D le passe à t28_session.py
-- (--photo-id), et C range LN03/IMG_9560.png dans Swift sous ce nom d'objet (<session_id>/<photo_id>.png).
INSERT INTO attendance.class_photos (id, session_id, status, swift_container, swift_object, content_type,
                                     size_bytes, checksum, uploaded_by)
VALUES ('61da171d-f6fb-4b3a-a724-0dd89049c75c', '3ad55924-340a-52dd-afe8-b454f399952a', 'STORED', 'class-photos', '3ad55924-340a-52dd-afe8-b454f399952a/61da171d-f6fb-4b3a-a724-0dd89049c75c.png', 'image/png',
        1, repeat('0', 64), 'sprint06-test')  -- taille et empreinte indicatives : non utilisées par T27
ON CONFLICT DO NOTHING;

COMMIT;

-- Vérification : 13 | 13 | 1 | 1
SELECT (SELECT count(*) FROM students.students WHERE cne LIKE 'LN03%')                   AS etudiants,
       (SELECT count(*) FROM attendance.session_roster WHERE session_id = '3ad55924-340a-52dd-afe8-b454f399952a')   AS roster,
       (SELECT count(*) FROM attendance.sessions WHERE id = '3ad55924-340a-52dd-afe8-b454f399952a')                 AS seance,
       (SELECT count(*) FROM attendance.class_photos WHERE id = '61da171d-f6fb-4b3a-a724-0dd89049c75c')               AS photo;
