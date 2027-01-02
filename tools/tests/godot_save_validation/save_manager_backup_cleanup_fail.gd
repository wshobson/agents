extends "res://save_manager_fixed.gd"

# Make removal fail deterministically; do not depend on host file permissions.
func _remove_backup() -> Error:
    if not FileAccess.file_exists(BACKUP_SAVE_PATH):
        return OK
    return ERR_CANT_OPEN
