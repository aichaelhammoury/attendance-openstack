#!/usr/bin/env bash
# T07 – IAM Keystone : projet attendance, rôles, utilisateurs, attributions
# Lancer depuis WSL : bash infra/keystone/t07-keystone.sh
# Les mots de passe sont écrits HORS du dépôt Git (~/attendance-secrets/).
set -euo pipefail

# Repartir d'un environnement propre, puis s'authentifier en admin
for v in $(compgen -e | grep '^OS_' || true); do unset "$v"; done
export OS_CLOUD=devstack-admin

PROJECT=attendance
DOMAIN=Default
SECRETS="$HOME/attendance-secrets/keystone-passwords.txt"
mkdir -p "$(dirname "$SECRETS")"
touch "$SECRETS" && chmod 600 "$SECRETS"

echo "== 1. Projet =="
openstack project create --or-show --domain "$DOMAIN" \
  --description "Gestion d'absence par reconnaissance faciale" "$PROJECT"

echo "== 2. Rôles =="
# admin, member et reader existent déjà ; swift-service vient de T11.
openstack role create --or-show teacher

echo "== 3. Utilisateurs =="
create_user () {   # create_user <nom> <description>
  local name="$1" desc="$2" pw
  if openstack user show --domain "$DOMAIN" "$name" >/dev/null 2>&1; then
    echo "déjà présent : $name"
  else
    pw=$(openssl rand -base64 18)
    openstack user create --domain "$DOMAIN" --project "$PROJECT" \
      --password "$pw" --description "$desc" "$name" >/dev/null
    echo "$name:$pw" >> "$SECRETS"
    echo "créé : $name"
  fi
}
create_user user-a       "Personne A - infrastructure cloud"
create_user user-b       "Personne B - backend, données, IAM"
create_user user-c       "Personne C - IA / reconnaissance faciale"
create_user user-d       "Personne D - événements Kafka et frontend"
create_user user-e       "Personne E - DevOps / CI-CD"
create_user teacher-demo "Enseignant de test pour la démo"
create_user svc-cicd     "Service : pipeline CI/CD (déploiement)"
# svc-storage et svc-recognition existent déjà (Terraform T11) : pas de recréation.

echo "== 4. Attributions (moindre privilège) =="
grant () {   # grant <utilisateur> <rôle>
  openstack role add --project "$PROJECT" --project-domain "$DOMAIN" \
    --user "$1" --user-domain "$DOMAIN" "$2"
}
grant user-a          member
grant user-b          reader
grant user-c          reader
grant user-d          reader
grant user-e          member
grant teacher-demo    teacher
grant svc-storage     swift-service
grant svc-recognition swift-service
grant svc-cicd        member

echo "== 5. Vérification =="
openstack role assignment list --project "$PROJECT" --names