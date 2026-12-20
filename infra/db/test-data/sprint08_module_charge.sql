-- Sprint 08 · module de test dédié aux tests de charge (rafale T39 de D, k6 T40 de E)
--
-- PAS une migration : à lancer à la main sur la base du cluster, avec attendance_app, APRÈS sprint06_ln04.sql.
-- Relançable sans doublon. Ne touche ni à LN04-TEST ni à ses séances : la démo reste propre.
-- Enseignant et année : ceux de LN04-TEST (teacher-demo). Le script s'arrête sans rien écrire s'ils sont vides.
-- Étudiants : les 27 de LN04, déjà connus de la reconnaissance (embeddings T18), donc rien à réimporter.

BEGIN;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM students.modules
                 WHERE code = 'LN04-TEST' AND teacher_id IS NOT NULL AND academic_year IS NOT NULL) THEN
    RAISE EXCEPTION 'LN04-TEST absent, ou sans teacher_id / academic_year : voir docs/t35-integration.md §6';
  END IF;
END
$$;

INSERT INTO students.modules (id, code, title, semester, teacher_id, academic_year)
SELECT 'ac1f08c3-70a0-52a2-9890-129fc1b59a4f', 'T39-TEST', 'Tests de charge (T39, T40)', 'S5', m.teacher_id, m.academic_year
FROM students.modules m WHERE m.code = 'LN04-TEST'
ON CONFLICT (id) DO UPDATE SET teacher_id = EXCLUDED.teacher_id, academic_year = EXCLUDED.academic_year;

INSERT INTO students.enrollments (student_id, module_id, academic_year)
SELECT s.id, m.id, m.academic_year
FROM students.students s CROSS JOIN students.modules m
WHERE s.cne LIKE 'LN04%' AND m.code = 'T39-TEST'
ON CONFLICT DO NOTHING;

INSERT INTO students.official_lists (module_id, student_id, academic_year, source)
SELECT m.id, s.id, m.academic_year, 'sprint08_module_charge.sql'
FROM students.students s CROSS JOIN students.modules m
WHERE s.cne LIKE 'LN04%' AND m.code = 'T39-TEST'
ON CONFLICT DO NOTHING;

COMMIT;

-- Vérification : t | 27 | 27
SELECT m.teacher_id = l.teacher_id AS meme_enseignant,
       (SELECT count(*) FROM students.enrollments e
         WHERE e.module_id = m.id AND e.academic_year = m.academic_year)    AS inscrits,
       (SELECT count(*) FROM students.official_lists o
         WHERE o.module_id = m.id AND o.academic_year = m.academic_year)    AS liste_officielle
FROM students.modules m JOIN students.modules l ON l.code = 'LN04-TEST'
WHERE m.code = 'T39-TEST';
