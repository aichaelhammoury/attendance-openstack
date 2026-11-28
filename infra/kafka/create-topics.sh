#!/bin/sh
# Crée les 7 topics définis en T09 (docs/kafka-topics.md).
# Lancé automatiquement par le service kafka-init de docker-compose.dev.yml.
# Relançable sans risque grâce à --if-not-exists.
set -e

BOOTSTRAP="${BOOTSTRAP:-localhost:9092}"
KT=/opt/kafka/bin/kafka-topics.sh

create() {
  topic="$1"; partitions="$2"; shift 2
  "$KT" --bootstrap-server "$BOOTSTRAP" --create --if-not-exists \
    --topic "$topic" --partitions "$partitions" --replication-factor 1 "$@"
}

# Image brute : 10 Mo max, rétention 1 h (donnée biométrique)
create photo.uploaded 3 --config max.message.bytes=10485760 --config retention.ms=3600000
# 6 partitions : jusqu'à 5 pods de reconnaissance (T38)
create photo.stored 6
for t in faces.recognized attendance.generated notification.send reference.photo.uploaded biometrics.erased; do
  create "$t" 3
done

echo "Topics présents :"
"$KT" --bootstrap-server "$BOOTSTRAP" --list
