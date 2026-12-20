#!/usr/bin/env bash
# T37 — Restaure une sauvegarde Swift dans une base VIDE du cluster (refus si elle contient des tables).
#   bash infra/db/ha/t37-restore.sh                                      # dernière sauvegarde -> postgres-ha
#   bash infra/db/ha/t37-restore.sh attendance-20261220T023000Z.dump     # une sauvegarde précise
#   bash infra/db/ha/t37-restore.sh latest autre-service                 # une autre base cible
set -euo pipefail
NS="${NS:-attendance}"; OBJECT="${1:-latest}"; TARGET="${2:-postgres-ha-rw}"
JOB="postgres-restore-$(date -u +%Y%m%d%H%M%S)"
# Même image du storage-worker que le CronJob : c'est la version déployée par Argo CD
IMAGE=$(kubectl -n "$NS" get cronjob postgres-backup \
  -o jsonpath='{.spec.jobTemplate.spec.template.spec.containers[0].image}')
echo "Restauration de « $OBJECT » dans $TARGET (Job $JOB)"
kubectl apply -f - <<YAML
apiVersion: batch/v1
kind: Job
metadata: {name: $JOB, namespace: $NS, labels: {app.kubernetes.io/name: postgres-restore}}
spec:
  backoffLimit: 0
  activeDeadlineSeconds: 1800
  ttlSecondsAfterFinished: 86400
  template:
    metadata: {labels: {app.kubernetes.io/name: postgres-restore}}
    spec:
      restartPolicy: Never
      automountServiceAccountToken: false
      imagePullSecrets: [{name: ghcr-pull}]
      securityContext:
        {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, fsGroup: 10001, seccompProfile: {type: RuntimeDefault}}
      initContainers:
        - name: download
          image: $IMAGE
          command: ["python", "-m", "app.db_backup", "download", "$OBJECT", "/backup/attendance.dump"]
          env:
            - {name: OS_AUTH_URL, valueFrom: {secretKeyRef: {name: reference-janitor-secrets, key: OS_AUTH_URL}}}
            - {name: OS_PASSWORD, valueFrom: {secretKeyRef: {name: reference-janitor-secrets, key: OS_PASSWORD}}}
          volumeMounts: [{name: backup, mountPath: /backup}]
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}}
          resources: {requests: {cpu: 50m, memory: 64Mi}, limits: {cpu: 500m, memory: 256Mi}}
      containers:
        - name: restore
          image: pgvector/pgvector:0.8.7-pg17
          command: ["bash", "/scripts/restore.sh"]
          envFrom: [{secretRef: {name: postgres-secrets}}]
          env:
            - {name: PGHOST, value: "$TARGET"}
            - {name: PGDATABASE, value: attendance}
            - {name: PGUSER, value: attendance}
            - {name: PGPASSWORD, valueFrom: {secretKeyRef: {name: postgres-secrets, key: POSTGRES_PASSWORD}}}
          volumeMounts:
            - {name: backup, mountPath: /backup, readOnly: true}
            - {name: scripts, mountPath: /scripts, readOnly: true}
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}}
          resources: {requests: {cpu: 50m, memory: 64Mi}, limits: {cpu: 500m, memory: 256Mi}}
      volumes:
        - {name: backup, emptyDir: {sizeLimit: 1Gi}}
        - {name: scripts, configMap: {name: postgres-backup-scripts}}
YAML
for _ in $(seq 1 360); do
  state=$(kubectl -n "$NS" get job "$JOB" -o jsonpath='{.status.succeeded}/{.status.failed}')
  case "$state" in 1/*) result=0; break ;; */[1-9]*) result=1; break ;; esac
  sleep 5
done
kubectl -n "$NS" logs "job/$JOB" --all-containers || true
exit "${result:-1}"
