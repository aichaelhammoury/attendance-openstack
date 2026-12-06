#!/usr/bin/env bash
# T30 — Crée (ou met à jour) les Secrets du namespace attendance pour Argo CD, à partir des fichiers
# locaux k8s/apps/overlays/devstack/secrets/*.env (ignorés par Git, modèles *.example).
# À lancer une fois par A ou E depuis une machine qui a le kubeconfig admin. Relançable sans risque.
set -euo pipefail
cd "$(dirname "$0")/../../k8s/apps/overlays/devstack/secrets"
NS=attendance
kubectl get namespace "$NS" >/dev/null 2>&1 || kubectl create namespace "$NS"

apply_env() {  # nom-du-secret fichier.env
  if [[ ! -f "$2" ]]; then echo "absent : $2 (copier $2.example et le remplir)"; return 1; fi
  kubectl -n "$NS" create secret generic "$1" --from-env-file="$2" --dry-run=client -o yaml | kubectl apply -f -
}

missing=0
apply_env postgres-secrets                 postgres.env                 || missing=1
apply_env auth-service-secrets             auth-service.env             || missing=1
apply_env student-service-secrets          student-service.env          || missing=1
apply_env attendance-service-secrets       attendance-service.env       || missing=1
apply_env storage-worker-secrets           storage-worker.env           || missing=1
apply_env face-recognition-service-secrets face-recognition-service.env || missing=1
apply_env reference-janitor-secrets        reference-janitor.env        || missing=1   # T31
if [[ -f jwt-private.pem ]]; then
  kubectl -n "$NS" create secret generic auth-service-jwt --from-file=jwt-private.pem \
    --dry-run=client -o yaml | kubectl apply -f -
else
  echo "absent : jwt-private.pem"; missing=1
fi
# Images GHCR privées : GHCR_USER et GHCR_TOKEN (jeton GitHub « read:packages » seulement)
if [[ -n "${GHCR_TOKEN:-}" ]]; then
  kubectl -n "$NS" create secret docker-registry ghcr-pull --docker-server=ghcr.io     --docker-username="${GHCR_USER:?GHCR_USER manquant}" --docker-password="$GHCR_TOKEN"     --dry-run=client -o yaml | kubectl apply -f -
else
  echo "GHCR_TOKEN non défini : Secret ghcr-pull non créé (nécessaire si les paquets GHCR sont privés)"
fi
kubectl -n "$NS" get secrets
exit $missing
