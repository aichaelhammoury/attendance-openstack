-- V2 : identité de l'utilisateur gardée avec chaque refresh token (T17, Sprint 04)
--
-- Au /refresh, l'utilisateur ne redonne pas son mot de passe : auth-service ne peut donc pas
-- redemander ses rôles à Keystone (il faudrait un compte de service aux droits élevés,
-- contraire au moindre privilège de T07). On garde le nom, l'e-mail et les rôles notés au
-- login. Ils restent valables au plus 8 h (durée d'un refresh token) ou jusqu'au logout.
--
-- Règle Flyway (T12) : V1 n'est jamais modifiée, chaque changement est une nouvelle version.

ALTER TABLE auth.refresh_tokens
  ADD COLUMN username  varchar(255) NOT NULL DEFAULT '',
  ADD COLUMN email     varchar(255),
  ADD COLUMN roles     text[] NOT NULL DEFAULT '{}';

-- Seuls les rôles de l'application (contrat T04) sont permis
ALTER TABLE auth.refresh_tokens
  ADD CONSTRAINT chk_refresh_tokens_roles CHECK (roles <@ ARRAY['teacher', 'admin', 'service']::text[]);

COMMENT ON COLUMN auth.refresh_tokens.roles IS 'Rôles de l''application notés au login (teacher, admin, service)';
