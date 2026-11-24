#!/usr/bin/env bash
# T07 – IAM Keystone : projet attendance, rôles, utilisateurs, attributions
# Lancer depuis WSL : bash infra/keystone/t07-keystone.sh
# Prérequis : cloud « devstack-admin » dans clouds.yaml ; T11 lancé (svc-storage, svc-recognition).
# Les mots de passe sont écrits HORS du dépôt Git (~/attendance-secrets/, droits 600)
# et ne passent jamais dans une ligne de commande (sinon visibles avec `ps`).
# Relançable sans risque (idempotent).
set -euo pipefail

# Repartir d'un environnement propre, puis s'authentifier en admin
for v in $(compgen -e | grep '^OS_' || true); do unset "$v"; done
export OS_CLOUD=devstack-admin

PROJECT=attendance
DOMAIN=Default
SECRETS_DIR="$HOME/attendance-secrets"
SECRETS="$SECRETS_DIR/keystone-passwords.txt"

echo "== 0. Vérifications =="
if ! openstack token issue >/dev/null 2>&1; then
  echo "Erreur : connexion impossible avec le cloud '$OS_CLOUD' (vérifier clouds.yaml)." >&2
  exit 1
fi
for svc in svc-storage svc-recognition; do
  if ! openstack user show --domain "$DOMAIN" "$svc" >/dev/null 2>&1; then
    echo "Erreur : $svc n'existe pas. Lancer d'abord T11 (infra/terraform/swift)." >&2
    exit 1
  fi
done
# Python de l'openstackclient (il contient openstacksdk) : sert à créer les utilisateurs
# en passant le mot de passe par variable d'environnement, pas par la ligne de commande.
if [ -n "${OSC_PYTHON:-}" ]; then
  read -r -a OSC_PY <<< "$OSC_PYTHON"
else
  read -r -a OSC_PY <<< "$(head -n1 "$(command -v openstack)" | sed 's/^#![[:space:]]*//')"
fi
if ! "${OSC_PY[@]}" -c 'import openstack' >/dev/null 2>&1; then
  echo "Erreur : openstacksdk introuvable pour '${OSC_PY[*]}' (définir OSC_PYTHON)." >&2
  exit 1
fi
umask 077
mkdir -p "$SECRETS_DIR" && chmod 700 "$SECRETS_DIR"
touch "$SECRETS" && chmod 600 "$SECRETS"
echo "connecté en admin, secrets dans $SECRETS"

echo "== 1. Projet =="
openstack project create --or-show --domain "$DOMAIN" \
  --description "Gestion d'absence par reconnaissance faciale" "$PROJECT" >/dev/null
echo "projet : $PROJECT"

echo "== 2. Rôles =="
# admin, member et reader existent déjà dans Keystone.
# swift-writer / swift-reader : rôles SANS droit OpenStack, utilisés seulement dans les ACL Swift (T11).
for role in teacher swift-writer swift-reader; do
  openstack role create --or-show "$role" >/dev/null
  echo "rôle : $role"
done

echo "== 3. Utilisateurs =="
create_user () {   # create_user <nom> <description>
  local name="$1" desc="$2" pw
  if openstack user show --domain "$DOMAIN" "$name" >/dev/null 2>&1; then
    echo "déjà présent : $name"
    grep -q "^$name:" "$SECRETS" || echo "  attention : mot de passe de $name absent de $SECRETS"
    return 0
  fi
  pw=$(openssl rand -base64 18)
  NEW_NAME="$name" NEW_DESC="$desc" NEW_PW="$pw" NEW_PROJECT="$PROJECT" NEW_DOMAIN="$DOMAIN" \
    "${OSC_PY[@]}" - <<'PY'
import os
import openstack

conn = openstack.connect(cloud=os.environ["OS_CLOUD"])
domain = conn.identity.find_domain(os.environ["NEW_DOMAIN"], ignore_missing=False)
project = conn.identity.find_project(os.environ["NEW_PROJECT"], domain_id=domain.id,
                                     ignore_missing=False)
conn.identity.create_user(name=os.environ["NEW_NAME"], password=os.environ["NEW_PW"],
                          description=os.environ["NEW_DESC"], domain_id=domain.id,
                          default_project_id=project.id)
PY
  echo "$name:$pw" >> "$SECRETS"
  echo "créé : $name"
}
create_user user-a       "Personne A - infrastructure cloud"
create_user user-b       "Personne B - backend, données, IAM"
create_user user-c       "Personne C - IA / reconnaissance faciale"
create_user user-d       "Personne D - événements Kafka et frontend"
create_user user-e       "Personne E - DevOps / CI-CD"
create_user teacher-demo "Enseignant de test pour la démo"
create_user svc-cicd     "Service : pipeline CI/CD (déploiement)"
# svc-storage et svc-recognition sont créés par Terraform (T11) : pas de recréation ici.

echo "== 4. Attributions (moindre privilège) =="
grant () {   # grant <utilisateur> <rôle>
  openstack role add --project "$PROJECT" --project-domain "$DOMAIN" \
    --user "$1" --user-domain "$DOMAIN" "$2"
  echo "$2 -> $1"
}
revoke () {  # revoke <utilisateur> <rôle>   (sans erreur si absent)
  openstack role remove --project "$PROJECT" --project-domain "$DOMAIN" \
    --user "$1" --user-domain "$DOMAIN" "$2" >/dev/null 2>&1 || true
}
grant user-a          member
grant user-b          reader
grant user-c          reader
grant user-d          reader
grant user-e          member
grant teacher-demo    teacher
grant svc-storage     swift-writer    # dépose les photos
grant svc-recognition swift-reader    # lit seulement les photos
grant svc-cicd        member
# Ancienne version : un seul rôle swift-service pour les deux services (recognition pouvait écrire).
revoke svc-storage     swift-service
revoke svc-recognition swift-service

echo "== 5. Vérification =="
openstack role assignment list --project "$PROJECT" --names
