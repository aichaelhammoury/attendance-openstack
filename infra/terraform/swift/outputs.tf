output "containers" {
  value = [
    openstack_objectstorage_container_v1.reference_photos.name,
    openstack_objectstorage_container_v1.class_photos.name,
    openstack_objectstorage_container_v1.db_backups.name,
  ]
}