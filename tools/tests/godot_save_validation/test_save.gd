extends SceneTree

const FIXED := preload("res://save_manager_fixed.gd")
const RENAME_FAIL := preload("res://save_manager_windows_rename_fail.gd")
const PARTIAL_FAIL := preload("res://save_manager_partial_restore_fail.gd")
const CLEANUP_FAIL := preload("res://save_manager_backup_cleanup_fail.gd")
var assertions: int = 0
var failures: int = 0

func _initialize() -> void:
    call_deferred("_run_tests")

func _check(ok: bool, title: String) -> void:
    assertions += 1
    if ok:
        print("PASS: ", title)
    else:
        failures += 1
        printerr("FAIL: ", title)

func _clear() -> void:
    for path in [
        "user://savegame.save", "user://savegame.save.tmp",
        "user://savegame.save.bak", "user://savegame.save.recover"
    ]:
        if FileAccess.file_exists(path):
            DirAccess.remove_absolute(ProjectSettings.globalize_path(path))

func _write_json(payload: String) -> void:
    var f := FileAccess.open_encrypted_with_pass(
        "user://savegame.save", FileAccess.WRITE, "your_secret_key_here"
    )
    if f == null:
        printerr("Fixture setup error: ", error_string(FileAccess.get_open_error()))
        quit(2)
        return
    f.store_string(payload)
    f.close()

func _run_tests() -> void:
    _clear()
    var normal = FIXED.new()
    var broken_move = RENAME_FAIL.new()
    var broken_restore = PARTIAL_FAIL.new()
    var broken_cleanup = CLEANUP_FAIL.new()
    var load_calls: Array[int] = []
    var save_calls: Array[int] = []
    var errors: Array[String] = []
    normal.load_completed.connect(func() -> void: load_calls.append(1))
    normal.save_completed.connect(func() -> void: save_calls.append(1))
    normal.save_error.connect(func(msg: String) -> void: errors.append(msg))

    normal.save_game({"hp": 12})
    _check(save_calls.size() == 1, "initial save succeeds")
    _check(normal.load_game().get("hp") == 12, "encrypted round-trip succeeds")
    normal.save_game({"hp": 13})
    _check(normal.load_game().get("hp") == 13, "existing save can be replaced")
    _check(not FileAccess.file_exists("user://savegame.save.bak"), "successful save cleans backup")

    # Windows can delete the destination and then fail the rename.
    broken_move.save_game({"hp": 0})
    _check(normal.load_game().get("hp") == 13, "Windows rename failure preserves old data")

    # A failed restore may leave partial bytes at an existing SAVE_PATH.
    _clear()
    normal.save_game({"hp": 44})
    var old_hash: String = FileAccess.get_sha256("user://savegame.save")
    var no_success: Array[int] = []
    var partial_errors: Array[String] = []
    broken_restore.save_completed.connect(func() -> void: no_success.append(1))
    broken_restore.save_error.connect(func(msg: String) -> void: partial_errors.append(msg))
    broken_restore.save_game({"hp": 0})
    _check(partial_errors.size() == 1, "partial restoration failure emits an error")
    _check(no_success.is_empty(), "partial restoration failure cannot signal success")
    _check(FileAccess.file_exists("user://savegame.save"), "partial destination exists")
    _check(FileAccess.get_sha256("user://savegame.save.bak") == old_hash, "intact backup survives failed restoration")
    broken_restore.save_game({"hp": 1})
    _check(partial_errors.size() == 2, "later save refuses while backup recovery is blocked")
    _check(no_success.is_empty(), "blocked later save cannot signal success")
    _check(FileAccess.get_sha256("user://savegame.save.bak") == old_hash, "blocked later save does not overwrite backup")
    _check(normal.load_game().get("hp") == 44, "next load recovers despite partial destination")
    _check(not FileAccess.file_exists("user://savegame.save.bak"), "verified recovery clears backup")

    # Saving without an intermediate load must also recover the old save.
    _clear()
    normal.save_game({"hp": 55})
    old_hash = FileAccess.get_sha256("user://savegame.save")
    broken_restore.save_game({"hp": 0})
    _check(FileAccess.get_sha256("user://savegame.save.bak") == old_hash, "repeated failure keeps backup")
    normal.save_game({"hp": 66})
    _check(normal.load_game().get("hp") == 66, "new save follows successful recovery")
    _check(not FileAccess.file_exists("user://savegame.save.bak"), "new save removes old backup")

    # A stale backup must not override a valid primary after cleanup fails.
    _clear()
    normal.save_game({"hp": 76})
    var backup_copy: Error = DirAccess.copy_absolute(
        ProjectSettings.globalize_path("user://savegame.save"),
        ProjectSettings.globalize_path("user://savegame.save.bak")
    )
    _check(backup_copy == OK, "stale backup fixture created")
    _write_json('{"hp":77}')
    var live_hash: String = FileAccess.get_sha256("user://savegame.save")
    var backup_hash: String = FileAccess.get_sha256("user://savegame.save.bak")
    _check(live_hash != backup_hash, "backup contains older save")
    var cleanup_loads: Array[int] = []
    var cleanup_saves: Array[int] = []
    var cleanup_errors: Array[String] = []
    broken_cleanup.load_completed.connect(func() -> void: cleanup_loads.append(1))
    broken_cleanup.save_completed.connect(func() -> void: cleanup_saves.append(1))
    broken_cleanup.save_error.connect(func(msg: String) -> void: cleanup_errors.append(msg))
    _check(broken_cleanup.load_game().get("hp") == 77, "load valid primary after failed cleanup")
    _check(cleanup_loads.size() == 1, "valid primary emits load_completed")
    _check(cleanup_errors.is_empty(), "cleanup-only load failure is not load error")
    _check(FileAccess.get_sha256("user://savegame.save") == live_hash, "load retains valid primary")
    _check(FileAccess.get_sha256("user://savegame.save.bak") == backup_hash, "failed cleanup retains backup")
    broken_cleanup.save_game({"hp": 78})
    _check(cleanup_saves.is_empty(), "new save blocked until old backup cleanup succeeds")
    _check(cleanup_errors.size() == 1, "blocked save emits error")
    _check(FileAccess.get_sha256("user://savegame.save") == live_hash, "blocked save retains primary")
    _check(FileAccess.get_sha256("user://savegame.save.bak") == backup_hash, "blocked save retains backup")
    var errors_before_delete: int = cleanup_errors.size()
    broken_cleanup.delete_save()
    _check(cleanup_errors.size() == errors_before_delete + 1, "failed backup deletion emits error")
    _check(FileAccess.get_sha256("user://savegame.save") == live_hash, "failed backup deletion retains primary")
    _check(FileAccess.get_sha256("user://savegame.save.bak") == backup_hash, "failed backup deletion retains backup")
    _check(broken_cleanup.has_save(), "failed deletion leaves has_save true")
    _check(broken_cleanup.load_game().get("hp") == 77, "failed deletion cannot resurrect old backup")
    normal.delete_save()
    _check(not normal.has_save(), "successful deletion removes both primary and backup")

    # A successful restore is loadable even when backup cleanup still fails.
    _clear()
    normal.save_game({"hp": 88})
    backup_copy = DirAccess.copy_absolute(
        ProjectSettings.globalize_path("user://savegame.save"),
        ProjectSettings.globalize_path("user://savegame.save.bak")
    )
    _check(backup_copy == OK, "restore cleanup fixture created")
    var removal: Error = DirAccess.remove_absolute(ProjectSettings.globalize_path("user://savegame.save"))
    _check(removal == OK, "missing primary staged")
    var loads_before_restore: int = cleanup_loads.size()
    var errors_before_restore: int = cleanup_errors.size()
    _check(broken_cleanup.load_game().get("hp") == 88, "verified restored primary loads despite cleanup failure")
    _check(cleanup_loads.size() == loads_before_restore + 1, "restored primary emits load_completed")
    _check(cleanup_errors.size() == errors_before_restore, "successful recovery emits no error")
    _check(FileAccess.get_sha256("user://savegame.save") == FileAccess.get_sha256("user://savegame.save.bak"), "recovery bytes verified")
    _check(FileAccess.file_exists("user://savegame.save.bak"), "failed cleanup leaves recoverable backup")
    normal.delete_save()
    _check(not normal.has_save(), "delete after recovery removes both copies")

    # Stringify can produce text that reads back unchanged but cannot be loaded.
    var control_cases: Array[Dictionary] = [
        {"label": "U+001B", "value": String.chr(0x1b)},
        {"label": "vertical tab (U+000B)", "value": String.chr(0x0b)}
    ]
    for control_case in control_cases:
        _clear()
        # JSON numbers load as floats; keep the expected dictionary comparable.
        var previous: Dictionary = {"hp": 91.0, "label": "previous save"}
        var saves_before_seed: int = save_calls.size()
        normal.save_game(previous)
        _check(save_calls.size() == saves_before_seed + 1, "seed valid save for " + control_case.label)
        _check(normal.load_game() == previous, "seed save loads for " + control_case.label)
        var previous_hash: String = FileAccess.get_sha256("user://savegame.save")
        _check(not previous_hash.is_empty(), "seed save has encrypted bytes for " + control_case.label)
        var saves_before: int = save_calls.size()
        var loads_before: int = load_calls.size()
        var errors_before: int = errors.size()
        normal.save_game({"hp": 0, "label": "before" + control_case.value + "after"})
        _check(errors.size() == errors_before + 1, "rejected save emits one error for " + control_case.label)
        _check(save_calls.size() == saves_before, "rejected save emits no save_completed for " + control_case.label)
        _check(load_calls.size() == loads_before, "verification emits no load_completed for " + control_case.label)
        _check(FileAccess.get_sha256("user://savegame.save") == previous_hash, "old encrypted save bytes survive " + control_case.label)
        _check(not FileAccess.file_exists("user://savegame.save.tmp"), "rejected temporary save removed for " + control_case.label)
        _check(not FileAccess.file_exists("user://savegame.save.bak"), "rejection leaves no backup for " + control_case.label)
        _check(normal.load_game() == previous, "old save still loads after " + control_case.label)
        _check(load_calls.size() == loads_before + 1, "old save emits load_completed after " + control_case.label)
        _check(errors.size() == errors_before + 1, "loading old save adds no error after " + control_case.label)

    # Standard JSON escapes and literal backslash sequences remain saveable.
    var escaped_data: Dictionary = {"label": "tab\tnewline\nreturn\rquote\"slash\\literal\\u001b\\v"}
    var saves_before_escaped: int = save_calls.size()
    var errors_before_escaped: int = errors.size()
    normal.save_game(escaped_data)
    _check(save_calls.size() == saves_before_escaped + 1, "valid escaped strings can still replace a save")
    _check(normal.load_game() == escaped_data, "valid escaped strings round-trip")
    _check(errors.size() == errors_before_escaped, "valid escaped strings emit no error")

    # Invalid JSON numbers must not emit load_completed.
    _clear()
    var invalid: Array[String] = [
        '{"level":01}', '{"level":-01}', '{"level":1.}',
        '{"level":1e}', '{"level":+1}', '{"level":.5}'
    ]
    for payload in invalid:
        _write_json(payload)
        var loads_before: int = load_calls.size()
        var errors_before: int = errors.size()
        _check(normal.load_game().is_empty(), "reject malformed numeric token: " + payload)
        _check(load_calls.size() == loads_before, "no load_completed for malformed token: " + payload)
        _check(errors.size() == errors_before + 1, "save_error for malformed token: " + payload)

    _write_json('{"level":1.5e+2,"label":"01,}"}')
    var valid: Dictionary = normal.load_game()
    _check(valid.get("level") == 150.0, "accept valid exponent number")
    _check(valid.get("label") == "01,}", "quoted numbers and punctuation remain valid")
    _write_json('{"level":1,}')
    _check(normal.load_game().is_empty(), "reject trailing object comma")
    _write_json('{"level":"raw\nnewline"}')
    _check(normal.load_game().is_empty(), "reject raw control character")

    _clear()
    normal.save_game({"hp": 99})
    normal.delete_save()
    _check(not normal.has_save(), "delete_save cleans all recovery files")
    _check(normal.load_game().is_empty(), "deleted save cannot reappear")

    broken_move.free()
    broken_restore.free()
    broken_cleanup.free()
    normal.free()
    _clear()
    print("TEST RESULTS: %d assertions, %d failures" % [assertions, failures])
    quit(0 if failures == 0 else 1)
