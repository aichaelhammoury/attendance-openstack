-- T37 — Nombre de lignes par table : à comparer entre l'ancienne base et la nouvelle (aucune donnée affichée).
SELECT schemaname || '.' || tablename AS table,
       (xpath('/row/n/text()', query_to_xml(
          format('SELECT count(*) AS n FROM %I.%I', schemaname, tablename), false, true, '')))[1]::text AS lignes
FROM pg_tables
WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
ORDER BY 1;
