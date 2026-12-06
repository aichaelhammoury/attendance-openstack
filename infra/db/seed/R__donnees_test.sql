-- Données de test (T12, Sprint 03) : uniquement pour l'environnement local.
-- Fausses personnes, aucune donnée réelle (RGPD).
-- Relançable sans doublons grâce à ON CONFLICT DO NOTHING.

-- 1 module
INSERT INTO students.modules (code, title, semester)
VALUES ('CLOUD-S5', 'Architecture des services cloud', 'S5')
ON CONFLICT (code) DO NOTHING;

-- 30 faux étudiants : CNE TEST000001 à TEST000030
-- 10 prénoms x 6 noms : chaque couple prénom/nom est unique sur 30 lignes
INSERT INTO students.students (cne, first_name, last_name, email)
SELECT
  'TEST' || lpad(i::text, 6, '0'),
  (ARRAY['Amine','Sara','Youssef','Imane','Omar','Salma','Hamza','Nour','Mehdi','Aya'])[(i - 1) % 10 + 1],
  (ARRAY['Alaoui','Bennani','Chraibi','Idrissi','Tazi','Fassi'])[(i - 1) % 6 + 1],
  'etudiant' || lpad(i::text, 2, '0') || '@exemple.test'
FROM generate_series(1, 30) AS i
ON CONFLICT (cne) DO NOTHING;

-- Inscriptions : les 30 étudiants de test au module, année 2026-2027
INSERT INTO students.enrollments (student_id, module_id, academic_year)
SELECT s.id, m.id, '2026-2027'
FROM students.students s
CROSS JOIN students.modules m
WHERE s.cne LIKE 'TEST%' AND m.code = 'CLOUD-S5'
ON CONFLICT (student_id, module_id, academic_year) DO NOTHING;

-- Liste officielle de l'administration : les inscrits du module
INSERT INTO students.official_lists (module_id, student_id, academic_year, source)
SELECT e.module_id, e.student_id, e.academic_year, 'liste-officielle-test.csv'
FROM students.enrollments e
JOIN students.modules m ON m.id = e.module_id
WHERE m.code = 'CLOUD-S5' AND e.academic_year = '2026-2027'
ON CONFLICT (module_id, student_id, academic_year) DO NOTHING;

