-- Sprint 08 · noms fictifs pour les 27 étudiants de test LN04 (démo et captures plus lisibles)
--
-- PAS une migration : à lancer à la main, APRÈS infra/db/test-data/sprint06_ln04.sql, avec un rôle qui peut
-- modifier students.students et attendance.session_roster (attendance_app). Relançable sans effet de bord.
-- Les noms sont INVENTÉS : on ne reprend pas les vrais noms du dataset Facer (données personnelles).
-- Le genre suit les visages du dataset (000316 = LN04000016 et 000324 = LN04000024 sont des femmes).
-- Les CNE, UUID et e-mails en exemple.test (non délivrables) ne changent pas de rôle : seuls les noms changent.

BEGIN;

UPDATE students.students s
SET first_name = v.first_name, last_name = v.last_name, email = v.email
FROM (VALUES
  ('LN04000001', 'Youssef', 'Bennani', 'youssef.bennani@exemple.test'),
  ('LN04000002', 'Amine', 'El Idrissi', 'amine.elidrissi@exemple.test'),
  ('LN04000003', 'Omar', 'Tazi', 'omar.tazi@exemple.test'),
  ('LN04000004', 'Mehdi', 'Alaoui', 'mehdi.alaoui@exemple.test'),
  ('LN04000005', 'Hamza', 'Berrada', 'hamza.berrada@exemple.test'),
  ('LN04000006', 'Karim', 'Chraibi', 'karim.chraibi@exemple.test'),
  ('LN04000007', 'Anas', 'Fassi', 'anas.fassi@exemple.test'),
  ('LN04000008', 'Ilyas', 'Benjelloun', 'ilyas.benjelloun@exemple.test'),
  ('LN04000009', 'Reda', 'Lahlou', 'reda.lahlou@exemple.test'),
  ('LN04000010', 'Ayoub', 'Naciri', 'ayoub.naciri@exemple.test'),
  ('LN04000011', 'Zakaria', 'Sqalli', 'zakaria.sqalli@exemple.test'),
  ('LN04000012', 'Othmane', 'Kettani', 'othmane.kettani@exemple.test'),
  ('LN04000013', 'Adam', 'Bouzid', 'adam.bouzid@exemple.test'),
  ('LN04000014', 'Soufiane', 'Amrani', 'soufiane.amrani@exemple.test'),
  ('LN04000015', 'Nabil', 'Haddad', 'nabil.haddad@exemple.test'),
  ('LN04000016', 'Imane', 'Bensaid', 'imane.bensaid@exemple.test'),
  ('LN04000017', 'Hicham', 'Rami', 'hicham.rami@exemple.test'),
  ('LN04000018', 'Badr', 'Ouazzani', 'badr.ouazzani@exemple.test'),
  ('LN04000019', 'Ismail', 'Bekkali', 'ismail.bekkali@exemple.test'),
  ('LN04000020', 'Walid', 'Mansouri', 'walid.mansouri@exemple.test'),
  ('LN04000021', 'Tarik', 'Belhaj', 'tarik.belhaj@exemple.test'),
  ('LN04000022', 'Saad', 'Lamrani', 'saad.lamrani@exemple.test'),
  ('LN04000023', 'Khalil', 'Ennaji', 'khalil.ennaji@exemple.test'),
  ('LN04000024', 'Kawtar', 'Ziani', 'kawtar.ziani@exemple.test'),
  ('LN04000025', 'Yassine', 'Sebti', 'yassine.sebti@exemple.test'),
  ('LN04000026', 'Rayan', 'Cherkaoui', 'rayan.cherkaoui@exemple.test'),
  ('LN04000027', 'Marouane', 'Filali', 'marouane.filali@exemple.test')
) AS v (cne, first_name, last_name, email)
WHERE s.cne = v.cne;

-- La liste de chaque séance est une copie faite à sa création : on met aussi à jour les séances LN04 existantes.
UPDATE attendance.session_roster r
SET first_name = s.first_name, last_name = s.last_name
FROM students.students s
WHERE r.student_id = s.id AND s.cne LIKE 'LN04%'
  AND (r.first_name, r.last_name) IS DISTINCT FROM (s.first_name, s.last_name);

COMMIT;

-- Vérification : 27 étudiants renommés, 0 ligne de séance avec un ancien nom
SELECT (SELECT count(*) FROM students.students WHERE cne LIKE 'LN04%' AND first_name NOT LIKE 'Etudiant%') AS renommes,
       (SELECT count(*) FROM attendance.session_roster WHERE cne LIKE 'LN04%' AND first_name LIKE 'Etudiant%') AS anciens_noms;
