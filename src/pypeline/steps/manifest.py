from pathlib import Path

from py_app_dev.core.exceptions import UserNotificationException


def manifest_output_subdir(manifest_file: str | None) -> Path:
    """
    Output subfolder for an install step that reads ``manifest_file``.

    Two steps of the same class with different manifests otherwise share their run record and generated files,
    so each run overwrites the other's and both reinstall every time. Without a manifest the step keeps its folder.
    """
    if not manifest_file:
        return Path()
    path = Path(manifest_file)
    # The anchor also catches Windows paths that are not absolute but still leave the project ("/x.json", "C:x.json").
    if path.anchor or ".." in path.parts:
        raise UserNotificationException(f"manifest_file must be a relative path inside the project, got '{manifest_file}'.")
    return path.with_suffix("")
