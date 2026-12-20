#!/usr/bin/env bash
# T36 (Sprint 08, A) — Haute disponibilité des composants de k3s (namespace kube-system) :
#   - Traefik (Ingress, entrée HTTPS de toute l'application) : 2 pods (k8s/platform/traefik-ha.yaml) ;
#   - CoreDNS (résolution des noms postgres, kafka…) : 2 pods sur des nœuds différents.
# Sans cela, la panne du nœud qui porte l'un d'eux coupe TOUTE l'application.
#
# Hors Argo CD (qui ne gère que le namespace attendance) : à lancer par A avec le kubeconfig admin.
# CoreDNS est un « addon » de k3s : k3s le remet à 1 pod à chaque redémarrage de k8s-cp.
# -> relancer ce script après chaque redémarrage (relançable sans risque).
set -euo pipefail
cd "$(dirname "$0")/../.."
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/attendance-k3s.yaml}"
NS=kube-system

owner=$(kubectl -n $NS get helmchartconfig traefik -o jsonpath='{.metadata.labels.attendance/owner}' 2>/dev/null || true)
if kubectl -n $NS get helmchartconfig traefik >/dev/null 2>&1 && [ "$owner" != t36 ]; then
  echo "Une HelmChartConfig « traefik » existe déjà (pas créée par T36) : fusionner les valeurs à la main." >&2
  exit 1
fi

echo "== Traefik : 2 pods =="
kubectl apply -f k8s/platform/traefik-ha.yaml
for _ in $(seq 1 24); do   # k3s relance l'installation Helm : jusqu'à 2 min
  [ "$(kubectl -n $NS get deploy traefik -o jsonpath='{.spec.replicas}')" = 2 ] && break
  sleep 5
done
kubectl -n $NS rollout status deploy/traefik --timeout=180s

echo "== CoreDNS : 2 pods sur des nœuds différents =="
kubectl -n $NS patch deploy coredns --type strategic -p '{"spec":{"template":{"spec":{"affinity":{"podAntiAffinity":{
  "preferredDuringSchedulingIgnoredDuringExecution":[{"weight":100,"podAffinityTerm":{
  "topologyKey":"kubernetes.io/hostname","labelSelector":{"matchLabels":{"k8s-app":"kube-dns"}}}}]}}}}}}'
kubectl -n $NS scale deploy coredns --replicas=2
kubectl -n $NS rollout status deploy/coredns --timeout=180s

echo "== Placement =="
check() {  # check <nom> <sélecteur>
  kubectl -n $NS get pods -l "$2" -o custom-columns=POD:.metadata.name,NOEUD:.spec.nodeName --no-headers
  n=$(kubectl -n $NS get pods -l "$2" -o jsonpath='{range .items[*]}{.spec.nodeName}{"\n"}{end}' | sort -u | wc -l)
  if [ "$n" -ge 2 ]; then echo "OK   $1 sur $n nœuds"; else echo "ATTENTION : $1 sur un seul nœud"; fi
}
check traefik app.kubernetes.io/name=traefik
check coredns k8s-app=kube-dns
