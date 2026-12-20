variable "svc_password" {
  type      = string
  sensitive = true
}

data "openstack_identity_project_v3" "admin" {
  name = "admin"
}

# ---------- Rôle et utilisateurs de service ----------
resource "openstack_identity_role_v3" "swift_service" {
  name = "swift-service"
}

locals {
  service_users = toset(["svc-storage", "svc-recognition"])
}

# T31 — ACL par compte (et non plus par rôle) : « <id projet>:<id utilisateur> » dans X-Container-Read/Write.
# svc-recognition lit seulement ; svc-storage est le seul à écrire et supprimer.
# Aucun utilisateur humain (enseignant, admin de l'application, membres) n'a d'accès Swift direct.
locals {
  svc_acl     = { for name, u in openstack_identity_user_v3.svc : name => "${data.openstack_identity_project_v3.admin.id}:${u.id}" }
  swift_read  = join(",", [local.svc_acl["svc-storage"], local.svc_acl["svc-recognition"]])
  swift_write = local.svc_acl["svc-storage"]
}

resource "openstack_identity_user_v3" "svc" {
  for_each           = local.service_users
  name               = each.key
  default_project_id = data.openstack_identity_project_v3.admin.id
  password           = var.svc_password
}

resource "openstack_identity_role_assignment_v3" "svc" {
  for_each   = local.service_users
  user_id    = openstack_identity_user_v3.svc[each.key].id
  project_id = data.openstack_identity_project_v3.admin.id
  role_id    = openstack_identity_role_v3.swift_service.id
}

# ---------- Conteneurs Swift ----------
resource "openstack_objectstorage_container_v1" "reference_photos" {
  name            = "reference-photos"
  container_read  = local.swift_read  # T31 : svc-storage + svc-recognition
  container_write = local.swift_write # T31 : svc-storage seulement

  metadata = {
    "retention-policy" = "keep-until-student-leaves"
  }
}

resource "openstack_objectstorage_container_v1" "class_photos" {
  name            = "class-photos"
  container_read  = local.swift_read  # T31 : svc-storage + svc-recognition
  container_write = local.swift_write # T31 : svc-storage seulement

  metadata = {
    "retention-days" = "30"
  }
}

# T37 — Sauvegardes quotidiennes de PostgreSQL. Seul svc-storage y accède : une sauvegarde contient les
# noms et les embeddings. Chaque objet expire seul (X-Delete-After posé par le CronJob postgres-backup).
resource "openstack_objectstorage_container_v1" "db_backups" {
  name            = "db-backups"
  container_read  = local.svc_acl["svc-storage"]
  container_write = local.swift_write

  metadata = {
    "retention-days" = "14"
  }
}
