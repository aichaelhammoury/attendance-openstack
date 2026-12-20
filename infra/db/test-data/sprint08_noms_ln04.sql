-- Sprint 08 · noms fictifs européens pour les 27 étudiants de test LN04 (démo et captures plus lisibles)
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
  ('LN04000001', 'Lucas', 'Martin', 'lucas.martin@exemple.test'),
  ('LN04000002', 'Thomas', 'Bernard', 'thomas.bernard@exemple.test'),
  ('LN04000003', 'Pedro', 'Almeida', 'pedro.almeida@exemple.test'),
  ('LN04000004', 'Nicolas', 'Dubois', 'nicolas.dubois@exemple.test'),
  ('LN04000005', 'Marco', 'Rossi', 'marco.rossi@exemple.test'),
  ('LN04000006', 'Julien', 'Lefèvre', 'julien.lefevre@exemple.test'),
  ('LN04000007', 'Daniel', 'Schmidt', 'daniel.schmidt@exemple.test'),
  ('LN04000008', 'Antoine', 'Moreau', 'antoine.moreau@exemple.test'),
  ('LN04000009', 'Miguel', 'Fernández', 'miguel.fernandez@exemple.test'),
  ('LN04000010', 'Hugo', 'Laurent', 'hugo.laurent@exemple.test'),
  ('LN04000011', 'Luca', 'Bianchi', 'luca.bianchi@exemple.test'),
  ('LN04000012', 'Mathieu', 'Girard', 'mathieu.girard@exemple.test'),
  ('LN04000013', 'Rafael', 'Costa', 'rafael.costa@exemple.test'),
  ('LN04000014', 'Maxime', 'Fontaine', 'maxime.fontaine@exemple.test'),
  ('LN04000015', 'Tiago', 'Ferreira', 'tiago.ferreira@exemple.test'),
  ('LN04000016', 'Sophie', 'Lambert', 'sophie.lambert@exemple.test'),
  ('LN04000017', 'Alexandre', 'Rousseau', 'alexandre.rousseau@exemple.test'),
  ('LN04000018', 'Pablo', 'García', 'pablo.garcia@exemple.test'),
  ('LN04000019', 'Louis', 'Mercier', 'louis.mercier@exemple.test'),
  ('LN04000020', 'Jonas', 'Weber', 'jonas.weber@exemple.test'),
  ('LN04000021', 'Victor', 'Blanc', 'victor.blanc@exemple.test'),
  ('LN04000022', 'Matteo', 'Romano', 'matteo.romano@exemple.test'),
  ('LN04000023', 'Paul', 'Garnier', 'paul.garnier@exemple.test'),
  ('LN04000024', 'Clara', 'Moretti', 'clara.moretti@exemple.test'),
  ('LN04000025', 'Diego', 'Navarro', 'diego.navarro@exemple.test'),
  ('LN04000026', 'Simon', 'Chevalier', 'simon.chevalier@exemple.test'),
  ('LN04000027', 'Bruno', 'Carvalho', 'bruno.carvalho@exemple.test')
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
