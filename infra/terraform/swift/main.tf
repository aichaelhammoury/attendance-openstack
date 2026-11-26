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
  container_read  = openstack_identity_role_v3.swift_service.name
  container_write = openstack_identity_role_v3.swift_service.name

  metadata = {
    "retention-policy" = "keep-until-student-leaves"
  }
}

resource "openstack_objectstorage_container_v1" "class_photos" {
  name            = "class-photos"
  container_read  = openstack_identity_role_v3.swift_service.name
  container_write = openstack_identity_role_v3.swift_service.name

  metadata = {
    "retention-days" = "30"
  }
}