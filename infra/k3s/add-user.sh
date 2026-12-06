#!/usr/bin/env bash
# T16 — Donne accès au cluster k3s à un membre, sans faire circuler de secret.
# Le membre génère sa clé privée chez lui et n'envoie que sa CSR (publique) :
#   openssl ecparam -name prime256v1 -genkey -noout -out user-e.key
#   openssl req -new -key user-e.key -subj "/CN=user-e/O=attendance-devops" -out user-e.csr
# Utilisation (KUBECONFIG admin) :
#   bash infra/k3s/add-user.sh <user> <fichier.csr> [clusterrole=cluster-admin] [jours=90]
# Résultat : ~/attendance-secrets/kubeconfigs/kubeconfig-<user>.yaml (aucun secret dedans : la
#   clé est référencée par « client-key: <user>.key », à placer dans le même dossier chez le membre).
# Retirer l'accès : kubectl delete clusterrolebinding t16-<user>   (le certificat expire de lui-même)
# Variables : API_SERVER (https://100.121.161.27:6443, IP Tailscale de l'hôte DevStack)
set -euo pipefail

USER_NAME="${1:?usage : add-user.sh <user> <fichier.csr> [clusterrole] [jours]}"
CSR_FILE="${2:?fichier CSR manquant}"
ROLE="${3:-cluster-admin}"
DAYS="${4:-90}"
API_SERVER="${API_SERVER:-https://100.121.161.27:6443}"
OUT_DIR="$HOME/attendance-secrets/kubeconfigs"
OUT="$OUT_DIR/kubeconfig-$USER_NAME.yaml"

log() { echo "==> $*"; }
die() { echo "ERREUR : $*" >&2; exit 1; }

[ -f "$CSR_FILE" ] || die "$CSR_FILE introuvable"
SUBJECT=$(openssl req -in "$CSR_FILE" -noout -subject -nameopt RFC2253) || die "CSR illisible"
openssl req -in "$CSR_FILE" -noout -verify 2>/dev/null || die "signature de la CSR invalide"
log "Sujet : $SUBJECT"
echo "$SUBJECT" | grep -q "CN=$USER_NAME\(,\|$\)" || die "le CN de la CSR doit être $USER_NAME"
echo "$SUBJECT" | grep -qi "O=system:masters" && die "groupe system:masters refusé (super-admin irrévocable)"

log "Envoi de la CSR au cluster (expiration : $DAYS jours)"
kubectl delete csr "$USER_NAME" --ignore-not-found > /dev/null
cat <<YAML | kubectl apply -f - > /dev/null
apiVersion: certificates.k8s.io/v1
kind: CertificateSigningRequest
metadata: {name: $USER_NAME}
spec:
  request: $(base64 -w0 < "$CSR_FILE")
  signerName: kubernetes.io/kube-apiserver-client
  expirationSeconds: $((DAYS * 86400))
  usages: [client auth]
YAML
kubectl certificate approve "$USER_NAME" > /dev/null

CERT=""
for _ in $(seq 1 30); do
  CERT=$(kubectl get csr "$USER_NAME" -o jsonpath='{.status.certificate}')
  [ -n "$CERT" ] && break; sleep 1
done
[ -n "$CERT" ] || die "le cluster n'a pas signé la CSR"
echo "$CERT" | base64 -d | openssl x509 -noout -subject -enddate

log "Droits : clusterrole $ROLE pour $USER_NAME"
kubectl create clusterrolebinding "t16-$USER_NAME" --clusterrole="$ROLE" --user="$USER_NAME" \
  --dry-run=client -o yaml | kubectl apply -f - > /dev/null

CA=$(kubectl config view --raw --minify -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')
mkdir -p "$OUT_DIR"
cat > "$OUT" <<YAML
apiVersion: v1
kind: Config
clusters:
  - name: attendance-k3s
    cluster:
      server: $API_SERVER
      tls-server-name: kubernetes   # nom présent dans le certificat k3s : TLS vérifié via Tailscale
      certificate-authority-data: $CA
users:
  - name: $USER_NAME
    user:
      client-certificate-data: $CERT
      client-key: $USER_NAME.key    # clé privée du membre, dans le même dossier que ce fichier
contexts:
  - name: attendance-k3s
    context: {cluster: attendance-k3s, user: $USER_NAME}
current-context: attendance-k3s
YAML
log "Kubeconfig prêt (sans secret) : $OUT"
