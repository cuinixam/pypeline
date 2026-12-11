import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
import yaml
from py_app_dev.core.data_registry import DataRegistry
from py_app_dev.core.exceptions import UserNotificationException
from py_app_dev.core.runnable import Executor

from pypeline.domain.artifacts import ProjectArtifactsLocator
from pypeline.domain.execution_context import ExecutionContext
from pypeline.domain.external_project import ExternalProject
from pypeline.main import package_version_file
from pypeline.steps.west_install import (
    WestDependency,
    WestInstall,
    WestInstallConfig,
    WestInstallResult,
    WestManifest,
    WestManifestFile,
    WestRemote,
    WestWorkspaceDir,
)
from tests.conftest import assert_element_of_type

# ============================================================================
# WestRemote Tests
# ============================================================================


def test_west_remote_creation() -> None:
    remote = WestRemote(name="origin", url_base="https://github.com/org")
    assert remote.name == "origin"
    assert remote.url_base == "https://github.com/org"


def test_west_remote_to_dict() -> None:
    remote = WestRemote(name="origin", url_base="https://github.com/org")
    d = remote.to_dict()
    # url_base should be serialized with alias (url-base) for west compatibility
    assert d["name"] == "origin"
    assert d["url-base"] == "https://github.com/org"


def test_west_remote_from_dict() -> None:
    # Note: uses 'url-base' alias for deserialization (as in west.yaml format)
    d = {"name": "origin", "url-base": "https://github.com/org"}
    remote = WestRemote.from_dict(d)
    assert remote.name == "origin"
    assert remote.url_base == "https://github.com/org"


# ============================================================================
# WestDependency Tests
# ============================================================================


def test_west_dependency_creation() -> None:
    dep = WestDependency(name="zephyr", remote="origin", revision="v3.2.0", path="modules/zephyr")
    assert dep.name == "zephyr"
    assert dep.remote == "origin"
    assert dep.revision == "v3.2.0"
    assert dep.path == "modules/zephyr"


def test_west_dependency_to_dict() -> None:
    dep = WestDependency(name="zephyr", remote="origin", revision="v3.2.0", path="modules/zephyr")
    d = dep.to_dict()
    assert d == {"name": "zephyr", "remote": "origin", "revision": "v3.2.0", "path": "modules/zephyr"}


def test_west_dependency_from_dict() -> None:
    d = {"name": "zephyr", "remote": "origin", "revision": "v3.2.0", "path": "modules/zephyr"}
    dep = WestDependency.from_dict(d)
    assert dep.name == "zephyr"
    assert dep.remote == "origin"
    assert dep.revision == "v3.2.0"
    assert dep.path == "modules/zephyr"


def test_west_dependency_clone_depth() -> None:
    dep = WestDependency(name="zephyr", remote="origin", revision="main", path="modules/zephyr", clone_depth=1)
    assert dep.clone_depth == 1
    d = dep.to_dict()
    assert d["clone-depth"] == 1


def test_west_dependency_clone_depth_from_dict() -> None:
    d = {"name": "zephyr", "remote": "origin", "revision": "main", "path": "modules/zephyr", "clone-depth": 1}
    dep = WestDependency.from_dict(d)
    assert dep.clone_depth == 1


def test_west_dependency_clone_depth_none_by_default() -> None:
    dep = WestDependency(name="zephyr", remote="origin", revision="main", path="modules/zephyr")
    assert dep.clone_depth is None


@pytest.mark.parametrize("west_commands", [None, "scripts/west-commands.yml"])
def test_west_dependency_west_commands_round_trip(west_commands: str | None) -> None:
    d = {"name": "zephyr", "remote": "origin", "revision": "main", "path": "modules/zephyr"}
    if west_commands:
        d["west-commands"] = west_commands
    dep = WestDependency.from_dict(d)
    assert dep.west_commands == west_commands
    assert dep.to_dict().get("west-commands") == west_commands


# ============================================================================
# WestManifest Tests
# ============================================================================


def test_west_manifest_defaults() -> None:
    manifest = WestManifest()
    assert manifest.remotes == []
    assert manifest.projects == []


def test_west_manifest_with_data() -> None:
    remote = WestRemote(name="origin", url_base="https://github.com/org")
    dep = WestDependency(name="zephyr", remote="origin", revision="v3.2.0", path="modules/zephyr")
    manifest = WestManifest(remotes=[remote], projects=[dep])

    assert len(manifest.remotes) == 1
    assert len(manifest.projects) == 1
    assert manifest.remotes[0].name == "origin"
    assert manifest.projects[0].name == "zephyr"


# ============================================================================
# WestManifestFile Tests
# ============================================================================


def test_west_manifest_file_from_file(tmp_path: Path) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: zephyr
      remote: origin
      revision: v3.2.0
      path: modules/zephyr
"""
    manifest_file = tmp_path / "west.yaml"
    manifest_file.write_text(manifest_content)

    west_manifest = WestManifestFile.from_file(manifest_file)

    assert west_manifest.file == manifest_file
    remote = assert_element_of_type(west_manifest.payload.remotes, WestRemote)
    assert remote.name == "origin"
    assert remote.url_base == "https://github.com/org"
    dep = assert_element_of_type(west_manifest.payload.projects, WestDependency)
    assert dep.name == "zephyr"
    assert dep.remote == "origin"
    assert dep.revision == "v3.2.0"
    assert dep.path == "modules/zephyr"


def test_west_manifest_file_parse_error(tmp_path: Path) -> None:
    manifest_file = tmp_path / "west.yaml"
    manifest_file.write_text("invalid: yaml: content: [")

    with pytest.raises(UserNotificationException, match="Failed parsing configuration file"):
        WestManifestFile.from_file(manifest_file)


def test_west_manifest_file_from_file_with_multiple_dependencies(tmp_path: Path) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
    - name: nordic
      url-base: https://github.com/nordic
  projects:
    - name: zephyr
      remote: origin
      revision: v3.2.0
      path: modules/zephyr
    - name: sdk-nrf
      remote: nordic
      revision: v2.5.0
      path: modules/nrf
"""
    manifest_file = tmp_path / "west.yaml"
    manifest_file.write_text(manifest_content)

    west_manifest = WestManifestFile.from_file(manifest_file)

    assert len(west_manifest.payload.remotes) == 2
    assert len(west_manifest.payload.projects) == 2


def test_west_manifest_file_with_clone_depth(tmp_path: Path) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: zephyr
      remote: origin
      revision: main
      path: modules/zephyr
      clone-depth: 1
"""
    manifest_file = tmp_path / "west.yaml"
    manifest_file.write_text(manifest_content)

    west_manifest = WestManifestFile.from_file(manifest_file)

    dep = assert_element_of_type(west_manifest.payload.projects, WestDependency)
    assert dep.clone_depth == 1


def test_west_install_reports_file_line_and_column_for_a_malformed_manifest(tmp_path: Path) -> None:
    manifest_file = tmp_path / "west.yaml"
    manifest_file.write_text(
        "manifest:\n"
        "  projects:\n"
        "    - name: zephyr\n"
        "      remote: origin\n"
        "      revision: v3.2.0\n"  # the required 'path' field is missing
    )

    with pytest.raises(UserNotificationException, match=rf"{manifest_file.name}:\d+:\d+"):
        WestManifestFile.from_file(manifest_file)


# ============================================================================
# WestInstallResult Tests
# ============================================================================


def test_west_install_result_empty() -> None:
    result = WestInstallResult()
    assert result.installed_dirs == []


def test_west_install_result_with_dirs() -> None:
    dirs = [Path("/path/to/dep1"), Path("/path/to/dep2")]
    result = WestInstallResult(installed_dirs=dirs)
    assert result.installed_dirs == dirs


def test_west_install_result_to_json_string() -> None:
    dirs = [Path("/path/to/dep1"), Path("/path/to/dep2")]
    result = WestInstallResult(installed_dirs=dirs)
    json_str = result.to_json_string()

    parsed = json.loads(json_str)
    assert "installed_dirs" in parsed
    assert len(parsed["installed_dirs"]) == 2


def test_west_install_result_to_json_file(tmp_path: Path) -> None:
    dirs = [Path("/path/to/dep1"), Path("/path/to/dep2")]
    result = WestInstallResult(installed_dirs=dirs)

    result_file = tmp_path / "subdir" / "result.json"
    result.to_json_file(result_file)

    assert result_file.exists()
    parsed = json.loads(result_file.read_text())
    assert len(parsed["installed_dirs"]) == 2


def test_west_install_result_from_json_file(tmp_path: Path) -> None:
    result_file = tmp_path / "result.json"
    result_file.write_text('{"installed_dirs": ["/path/to/dep1", "/path/to/dep2"]}')

    result = WestInstallResult.from_json_file(result_file)

    assert len(result.installed_dirs) == 2
    assert result.installed_dirs[0] == Path("/path/to/dep1")


def test_west_install_result_from_json_file_invalid(tmp_path: Path) -> None:
    result_file = tmp_path / "result.json"
    result_file.write_text("invalid json")

    with pytest.raises(UserNotificationException):
        WestInstallResult.from_json_file(result_file)


# ============================================================================
# WestInstall Step Tests
# ============================================================================


@pytest.fixture
def west_execution_context(project: Path) -> Mock:
    """Fixture for WestInstall-specific execution context with data_registry."""
    context = Mock(spec=ExecutionContext)
    context.project_root_dir = project
    context.create_artifacts_locator.return_value = ProjectArtifactsLocator(project)
    context.data_registry = DataRegistry()
    context.user_config_files = []
    context.get_input.return_value = None
    return context


def test_west_install_get_name(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name")
    assert step.get_name() == "WestInstall"


def test_west_install_get_id_default(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name")
    assert step.get_id() == "WestInstall"


def test_west_install_uses_an_output_folder_named_after_the_configured_manifest(west_execution_context: Mock) -> None:
    default = WestInstall(west_execution_context, "group_name")
    step = WestInstall(west_execution_context, "group_name", {"manifest_file": "deps/west.yaml"})

    assert step.output_dir == default.output_dir / "deps" / "west"
    # The subfolder keeps the run record apart, so the id stays the class name.
    assert step.get_id() == "WestInstall"


@pytest.mark.parametrize("manifest_file", ["../west.yaml", "/west.yaml", Path.cwd().anchor + "west.yaml"])
def test_west_install_rejects_a_manifest_file_outside_the_project(west_execution_context: Mock, manifest_file: str) -> None:
    with pytest.raises(UserNotificationException, match="manifest_file"):
        WestInstall(west_execution_context, "group_name", {"manifest_file": manifest_file})


def test_west_install_raises_when_the_configured_manifest_file_is_missing(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name", {"manifest_file": "west-optional.yaml"})

    with pytest.raises(UserNotificationException, match=r"west-optional\.yaml"):
        step.run()


def test_west_install_no_manifests_skips(west_execution_context: Mock) -> None:
    """When no west.yaml exists and no manifests registered, step returns early."""
    step = WestInstall(west_execution_context, "group_name")
    result = step.run()

    assert result == 0
    west_execution_context.create_process_executor.assert_not_called()


def test_west_install_loads_source_manifest(west_execution_context: Mock) -> None:
    """WestInstall loads manifests from project root west.yaml."""
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: dep1
      remote: origin
      revision: v1.0.0
      path: external/dep1
"""
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(manifest_content)

    step = WestInstall(west_execution_context, "group_name")

    assert len(step._manifests) == 1
    assert len(step._manifests[0].projects) == 1
    assert step._manifests[0].projects[0].name == "dep1"


def test_west_install_output_manifest_file_path(west_execution_context: Mock) -> None:
    """Verify the output manifest file path is in the output directory."""
    step = WestInstall(west_execution_context, "group_name")

    assert step._output_manifest_file.name == "west.yaml"
    assert step.output_dir in step._output_manifest_file.parents or step._output_manifest_file.parent == step.output_dir


def test_west_install_result_file_path(west_execution_context: Mock) -> None:
    """Verify the result file path is in the output directory."""
    step = WestInstall(west_execution_context, "group_name")

    assert step._install_result_file.name == "west_install_result.json"
    assert step.output_dir in step._install_result_file.parents or step._install_result_file.parent == step.output_dir


def test_west_install_merge_manifests(west_execution_context: Mock) -> None:
    """
    Test that manifests are merged correctly.

    Entries are matched by name: a later manifest's entry with the same
    name overrides the earlier one (git-config style precedence).
    """
    step = WestInstall(west_execution_context, "group_name")

    # Identical remotes (same name AND url_base) - should dedupe
    remote1 = WestRemote(name="origin", url_base="https://github.com/org")
    remote2 = WestRemote(name="origin", url_base="https://github.com/org")  # true duplicate
    remote3 = WestRemote(name="secondary", url_base="https://github.com/sec")

    dep1 = WestDependency(name="dep1", remote="origin", revision="v1.0", path="deps/dep1")
    dep2 = WestDependency(name="dep1", remote="origin", revision="v2.0", path="deps/dep1")  # same name, newer revision
    dep3 = WestDependency(name="dep2", remote="secondary", revision="v1.0", path="deps/dep2")

    manifest1 = WestManifest(remotes=[remote1], projects=[dep1])
    manifest2 = WestManifest(remotes=[remote2, remote3], projects=[dep2, dep3])

    merged = step._do_merge_manifests([manifest1, manifest2])

    # True duplicates (identical objects) are removed
    assert len(merged.remotes) == 2
    assert merged.remotes[0].name == "origin"
    assert merged.remotes[0].url_base == "https://github.com/org"
    assert merged.remotes[1].name == "secondary"

    # Same name resolves to a single entry; the later manifest's definition wins
    assert len(merged.projects) == 2
    assert merged.projects[0].name == "dep1"
    assert merged.projects[0].revision == "v2.0"
    assert merged.projects[1].name == "dep2"


def test_west_install_write_manifest_generates_yaml(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name")

    remote = WestRemote(name="origin", url_base="https://github.com/org")
    dep = WestDependency(name="dep1", remote="origin", revision="v1.0", path="deps/dep1")
    manifest = WestManifest(remotes=[remote], projects=[dep])

    step._write_west_manifest_file(manifest)

    output_file = step._output_manifest_file
    assert output_file.exists()

    parsed = yaml.safe_load(output_file.read_text())
    assert "manifest" in parsed
    assert len(parsed["manifest"]["remotes"]) == 1
    assert len(parsed["manifest"]["projects"]) == 1
    # Check url-base is converted back (not url_base)
    assert parsed["manifest"]["remotes"][0]["url-base"] == "https://github.com/org"


def test_west_install_merges_multiple_manifests_and_strips_provenance_when_stored(west_execution_context: Mock, tmp_path: Path) -> None:
    root_manifest = west_execution_context.project_root_dir / "west.yaml"
    root_manifest.write_text(
        "manifest:\n"
        "  remotes:\n"
        "    - name: origin\n"
        "      url-base: https://github.com/org\n"
        "  projects:\n"
        "    - name: zephyr\n"
        "      remote: origin\n"
        "      revision: v3.2.0\n"
        "      path: modules/zephyr\n"
    )
    # A second manifest file contributed by an earlier step pins zephyr higher and adds a project.
    overlay = tmp_path / "overlay" / "west.yaml"
    overlay.parent.mkdir()
    overlay.write_text(
        "manifest:\n"
        "  projects:\n"
        "    - name: zephyr\n"
        "      remote: origin\n"
        "      revision: v3.5.0\n"
        "      path: modules/zephyr\n"
        "    - name: hal\n"
        "      remote: origin\n"
        "      revision: v1.0.0\n"
        "      path: modules/hal\n"
    )
    west_execution_context.data_registry.insert(WestManifestFile.from_file(overlay), provider="EarlierStep")

    step = WestInstall(west_execution_context, "deps")
    merged = step._merge_manifests()

    # The later source wins by name (v3.5.0 over v3.2.0); the extra project is added.
    merged_revisions = {project.name: project.revision for project in merged.projects}
    assert merged_revisions == {"zephyr": "v3.5.0", "hal": "v1.0.0"}
    # The surviving element still knows which file it came from.
    winning_zephyr = next(project for project in merged.projects if project.name == "zephyr")
    assert winning_zephyr.location is not None and winning_zephyr.location.file == overlay

    step._write_west_manifest_file(merged)

    stored = step._output_manifest_file.read_text()
    # Provenance is parse-time metadata: it guides merging and caching but never reaches the generated file.
    assert "_source_location" not in stored
    stored_revisions = {project["name"]: project["revision"] for project in yaml.safe_load(stored)["manifest"]["projects"]}
    assert stored_revisions == {"zephyr": "v3.5.0", "hal": "v1.0.0"}


def test_west_install_write_manifest_with_clone_depth(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name")

    remote = WestRemote(name="origin", url_base="https://github.com/org")
    dep = WestDependency(name="dep1", remote="origin", revision="main", path="deps/dep1", clone_depth=1)
    manifest = WestManifest(remotes=[remote], projects=[dep])

    step._write_west_manifest_file(manifest)

    parsed = yaml.safe_load(step._output_manifest_file.read_text())
    project = parsed["manifest"]["projects"][0]
    # Check clone-depth is converted back (not clone_depth)
    assert project["clone-depth"] == 1
    assert "clone_depth" not in project


def test_west_install_write_manifest_keeps_west_commands(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name")
    dep = WestDependency(name="zephyr", remote="origin", revision="v4.4.0", path="zephyr", west_commands="scripts/west-commands.yml")
    manifest = WestManifest(remotes=[WestRemote(name="origin", url_base="https://github.com/org")], projects=[dep])

    step._write_west_manifest_file(manifest)

    project = yaml.safe_load(step._output_manifest_file.read_text())["manifest"]["projects"][0]
    assert project["west-commands"] == "scripts/west-commands.yml"


def test_west_install_write_manifest_skips_empty(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name")
    manifest = WestManifest()

    step._write_west_manifest_file(manifest)

    # No file should be created for empty manifest
    assert not step._output_manifest_file.exists()


def test_west_install_run_with_manifest(west_execution_context: Mock) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: dep1
      remote: origin
      revision: v1.0.0
      path: external/dep1
"""
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(manifest_content)

    # Mock the process executor
    mock_executor = Mock()
    west_execution_context.create_process_executor.return_value = mock_executor

    step = WestInstall(west_execution_context, "group_name")
    result = step.run()

    assert result == 0
    # west init and west update should be called
    assert west_execution_context.create_process_executor.call_count == 2


def test_west_install_run_records_installed_directories(west_execution_context: Mock) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: dep1
      remote: origin
      revision: v1.0.0
      path: dep1
"""
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(manifest_content)

    # Create the workspace directory and dependency directory (default is build_dir)
    artifacts_locator = ProjectArtifactsLocator(west_execution_context.project_root_dir)
    workspace_dir = artifacts_locator.build_dir
    dep_dir = workspace_dir / "dep1"
    dep_dir.mkdir(parents=True)

    mock_executor = Mock()
    west_execution_context.create_process_executor.return_value = mock_executor

    step = WestInstall(west_execution_context, "group_name")
    step.run()

    assert workspace_dir in step.installed_dirs
    assert dep_dir in step.installed_dirs


def test_west_install_get_inputs_includes_source_manifest(west_execution_context: Mock) -> None:
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text("manifest: {remotes: [], projects: []}")

    step = WestInstall(west_execution_context, "group_name")
    inputs = step.get_inputs()

    assert manifest_file in inputs
    # The package version file re-runs the step when pypeline (and its west step logic) is upgraded.
    assert package_version_file() in inputs


def test_west_install_get_outputs(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name")
    outputs = step.get_outputs()

    assert step._output_manifest_file in outputs
    assert step._install_result_file in outputs


def test_west_install_update_execution_context(west_execution_context: Mock) -> None:
    # Create result file with installed dirs
    step = WestInstall(west_execution_context, "group_name")
    step._install_result_file.parent.mkdir(parents=True, exist_ok=True)

    dirs = [Path("/path/to/lib1"), Path("/path/to/lib2")]
    result = WestInstallResult(installed_dirs=dirs)
    result.to_json_file(step._install_result_file)

    step.update_execution_context()

    west_execution_context.add_install_dirs.assert_called_once()
    call_args = west_execution_context.add_install_dirs.call_args[0][0]
    assert [install_dir.path for install_dir in call_args] == dirs


def test_west_install_update_execution_context_no_file(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name")
    step.update_execution_context()

    west_execution_context.add_install_dirs.assert_not_called()


def test_west_install_with_data_registry_manifest(west_execution_context: Mock) -> None:
    # Register a WestManifestFile in the data registry
    registered_manifest = WestManifestFile(
        payload=WestManifest(
            remotes=[WestRemote(name="registry", url_base="https://registry.com")],
            projects=[WestDependency(name="reg-dep", remote="registry", revision="v1.0", path="deps/reg-dep")],
        )
    )
    west_execution_context.data_registry.insert(registered_manifest, provider="TestProvider")

    step = WestInstall(west_execution_context, "group_name")

    manifest = assert_element_of_type(step._manifests, WestManifest)
    assert manifest.projects[0].name == "reg-dep"


def test_west_install_merges_source_and_registry_manifests(west_execution_context: Mock) -> None:
    # Create source manifest
    manifest_content = """
manifest:
  remotes:
    - name: source
      url-base: https://source.com
  projects:
    - name: source-dep
      remote: source
      revision: v1.0.0
      path: deps/source-dep
"""
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(manifest_content)

    # Register a WestManifestFile
    registered_manifest = WestManifestFile(
        payload=WestManifest(
            remotes=[WestRemote(name="registry", url_base="https://registry.com")],
            projects=[WestDependency(name="reg-dep", remote="registry", revision="v1.0", path="deps/reg-dep")],
        )
    )
    west_execution_context.data_registry.insert(registered_manifest, provider="TestProvider")

    step = WestInstall(west_execution_context, "group_name")

    assert len(step._manifests) == 2


def test_west_install_run_failure_raises_exception(west_execution_context: Mock) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: dep1
      remote: origin
      revision: v1.0.0
      path: deps/dep1
"""
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(manifest_content)

    # Mock the process executor to raise an exception
    mock_executor = Mock()
    mock_executor.execute.side_effect = Exception("west command failed")
    west_execution_context.create_process_executor.return_value = mock_executor

    step = WestInstall(west_execution_context, "group_name")

    with pytest.raises(UserNotificationException, match="Failed to initialize and update with west"):
        step.run()


def test_west_install_west_init_command(west_execution_context: Mock) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: dep1
      remote: origin
      revision: v1.0.0
      path: deps/dep1
"""
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(manifest_content)

    mock_executor = Mock()
    west_execution_context.create_process_executor.return_value = mock_executor

    step = WestInstall(west_execution_context, "group_name")
    step.run()

    # First call should be west init
    first_call = west_execution_context.create_process_executor.call_args_list[0]
    command = first_call[0][0]

    assert command[0] == "west"
    assert command[1] == "init"
    assert "-l" in command
    assert "--mf" in command


def test_west_install_west_update_command(west_execution_context: Mock) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: dep1
      remote: origin
      revision: v1.0.0
      path: deps/dep1
"""
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(manifest_content)

    mock_executor = Mock()
    west_execution_context.create_process_executor.return_value = mock_executor

    step = WestInstall(west_execution_context, "group_name")
    step.run()

    # Second call should be west update
    second_call = west_execution_context.create_process_executor.call_args_list[1]
    command = second_call[0][0]

    assert command == ["west", "update"]


def test_west_install_result_file_created_after_run(west_execution_context: Mock) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: dep1
      remote: origin
      revision: v1.0.0
      path: deps/dep1
"""
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(manifest_content)

    mock_executor = Mock()
    west_execution_context.create_process_executor.return_value = mock_executor

    step = WestInstall(west_execution_context, "group_name")
    step.run()

    assert step._install_result_file.exists()


def test_west_install_duplicate_installed_dirs_removed(west_execution_context: Mock) -> None:
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: dep1
      remote: origin
      revision: v1.0.0
      path: dep1
    - name: dep1-alias
      remote: origin
      revision: v1.0.0
      path: dep1
"""
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(manifest_content)

    # Create the workspace directory and dependency directory (default is build_dir)
    artifacts_locator = ProjectArtifactsLocator(west_execution_context.project_root_dir)
    workspace_dir = artifacts_locator.build_dir
    dep_dir = workspace_dir / "dep1"
    dep_dir.mkdir(parents=True)

    mock_executor = Mock()
    west_execution_context.create_process_executor.return_value = mock_executor

    step = WestInstall(west_execution_context, "group_name")
    step.run()

    # dep1 should appear only once
    dep1_count = sum(1 for d in step.installed_dirs if d == dep_dir)
    assert dep1_count == 1


def test_west_manifest_file_handles_malformed_yaml(tmp_path: Path) -> None:
    manifest_file = tmp_path / "west.yaml"
    # This has a colon inside an unquoted string which causes a parser error
    manifest_file.write_text("manifest:\n  key: value: error")

    with pytest.raises(UserNotificationException, match="Failed parsing configuration file"):
        WestManifestFile.from_file(manifest_file)


# ============================================================================
# WestInstallConfig and WestWorkspaceDir Tests
# ============================================================================


def test_west_install_config_defaults() -> None:
    config = WestInstallConfig()
    assert config.workspace_dir is None


def test_west_install_config_from_dict() -> None:
    config = WestInstallConfig.from_dict({"workspace_dir": "external/deps"})
    assert config.workspace_dir == "external/deps"


def test_west_install_config_manifest_file_from_dict() -> None:
    config = WestInstallConfig.from_dict({"manifest_file": "deps/west.yaml"})
    assert config.manifest_file == "deps/west.yaml"


def test_west_install_config_both_options() -> None:
    config = WestInstallConfig.from_dict({"workspace_dir": "external/deps", "manifest_file": "deps/west.yaml"})
    assert config.workspace_dir == "external/deps"
    assert config.manifest_file == "deps/west.yaml"


def test_west_workspace_dir_creation() -> None:
    workspace = WestWorkspaceDir(path=Path("/custom/path"))
    assert workspace.path == Path("/custom/path")


def test_west_install_workspace_dir_from_config(west_execution_context: Mock) -> None:
    config = {"workspace_dir": "custom/workspace"}
    step = WestInstall(west_execution_context, "group_name", config)

    expected_path = west_execution_context.project_root_dir / "custom/workspace"
    assert step._west_workspace_dir == expected_path


def test_west_install_workspace_dir_from_data_registry(west_execution_context: Mock) -> None:
    custom_path = west_execution_context.project_root_dir / "registry/workspace"

    # Register workspace dir in data registry
    west_execution_context.data_registry.insert(WestWorkspaceDir(path=custom_path), provider="TestProvider")

    # Config also provides a workspace_dir, but registry should win
    config = {"workspace_dir": "config/workspace"}
    step = WestInstall(west_execution_context, "group_name", config)

    assert step._west_workspace_dir == custom_path


def test_west_install_workspace_dir_fallback_to_build_dir(west_execution_context: Mock) -> None:
    step = WestInstall(west_execution_context, "group_name")

    artifacts_locator = ProjectArtifactsLocator(west_execution_context.project_root_dir)
    assert step._west_workspace_dir == artifacts_locator.build_dir


def test_west_install_workspace_dir_registry_priority_over_config(west_execution_context: Mock) -> None:
    registry_path = west_execution_context.project_root_dir / "from_registry"
    config_path = "from_config"

    # Register in data registry
    west_execution_context.data_registry.insert(WestWorkspaceDir(path=registry_path), provider="TestProvider")

    config = {"workspace_dir": config_path}
    step = WestInstall(west_execution_context, "group_name", config)

    # Registry should win
    assert step._west_workspace_dir == registry_path
    assert step._west_workspace_dir != west_execution_context.project_root_dir / config_path


def test_west_install_manifest_file_from_config(west_execution_context: Mock) -> None:
    """Test that custom manifest file path from config is used."""
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: custom-dep
      remote: origin
      revision: v1.0.0
      path: deps/custom-dep
"""
    custom_manifest = west_execution_context.project_root_dir / "custom" / "west.yaml"
    custom_manifest.parent.mkdir(parents=True)
    custom_manifest.write_text(manifest_content)

    config = {"manifest_file": "custom/west.yaml"}
    step = WestInstall(west_execution_context, "group_name", config)

    assert step._source_manifest_file == custom_manifest
    assert len(step._manifests) == 1
    assert step._manifests[0].projects[0].name == "custom-dep"


def test_west_install_manifest_file_fallback_to_default(west_execution_context: Mock) -> None:
    """Test that default west.yaml in project root is used when no config."""
    step = WestInstall(west_execution_context, "group_name")

    expected_path = west_execution_context.project_root_dir / "west.yaml"
    assert step._source_manifest_file == expected_path


def test_west_install_get_config_includes_manifest_file(west_execution_context: Mock) -> None:
    """Test that get_config includes manifest_file when configured."""
    config = {"manifest_file": "deps/west.yaml", "workspace_dir": "external"}
    step = WestInstall(west_execution_context, "group_name", config)

    result = step.get_config()
    assert result is not None
    assert result["manifest_file"] == "deps/west.yaml"
    assert result["workspace_dir"] == "external"


def test_west_install_get_config_only_manifest_file(west_execution_context: Mock) -> None:
    """Test that get_config returns manifest_file when only it is configured."""
    config = {"manifest_file": "deps/west.yaml"}
    step = WestInstall(west_execution_context, "group_name", config)

    result = step.get_config()
    assert result is not None
    assert result["manifest_file"] == "deps/west.yaml"
    assert "workspace_dir" not in result


# ============================================================================
# revision_scoped_paths Tests
# ============================================================================


@pytest.mark.parametrize("config, expected", [(None, False), ({"revision_scoped_paths": True}, True), ({"revision_scoped_paths": False}, False)])
def test_west_install_config_revision_scoped_paths(config: dict[str, Any] | None, expected: bool) -> None:
    parsed = WestInstallConfig.from_dict(config) if config else WestInstallConfig()
    assert parsed.revision_scoped_paths is expected


@pytest.mark.parametrize(
    "config, revision, expected_path",
    [
        (None, "v3.2.0", "external/zephyr"),
        ({"revision_scoped_paths": True}, "v3.2.0", "external/zephyr/v3.2.0"),
        ({"revision_scoped_paths": True}, "release/new", "external/zephyr/release_new"),
    ],
)
def test_west_install_merge_applies_revision_scoped_paths(west_execution_context: Mock, config: dict[str, Any] | None, revision: str, expected_path: str) -> None:
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text(f"manifest:\n  projects:\n    - name: zephyr\n      remote: origin\n      revision: {revision}\n      path: external/zephyr\n")

    step = WestInstall(west_execution_context, "deps", config)

    assert step._merge_manifests().projects[0].path == expected_path


def test_west_install_revision_scoped_path_reaches_generated_manifest(west_execution_context: Mock) -> None:
    manifest_file = west_execution_context.project_root_dir / "west.yaml"
    manifest_file.write_text("manifest:\n  projects:\n    - name: zephyr\n      remote: origin\n      revision: v3.2.0\n      path: external/zephyr\n")
    west_execution_context.create_process_executor.return_value = Mock()

    step = WestInstall(west_execution_context, "deps", {"revision_scoped_paths": True})
    step.run()

    stored = yaml.safe_load(step._output_manifest_file.read_text())
    assert stored["manifest"]["projects"][0]["path"] == "external/zephyr/v3.2.0"


@pytest.mark.parametrize("scoped, expected", [(True, {"revision_scoped_paths": "True"}), (False, None)])
def test_west_install_get_config_revision_scoped_paths(west_execution_context: Mock, scoped: bool, expected: dict[str, str] | None) -> None:
    step = WestInstall(west_execution_context, "group_name", {"revision_scoped_paths": scoped})
    assert step.get_config() == expected


# ============================================================================
# ExternalProject registry publication (consumers locate deps by name)
# ============================================================================


def _write_single_dep_manifest(project_root: Path, revision: str = "v3.2.0") -> None:
    (project_root / "west.yaml").write_text(f"manifest:\n  projects:\n    - name: zephyr\n      remote: origin\n      revision: {revision}\n      path: external/zephyr\n")


def test_west_install_publishes_external_project_to_registry(west_execution_context: Mock) -> None:
    _write_single_dep_manifest(west_execution_context.project_root_dir)
    west_execution_context.create_process_executor.return_value = Mock()
    step = WestInstall(west_execution_context, "deps")
    (step._west_workspace_dir / "external/zephyr").mkdir(parents=True)  # simulate the clone west would create

    step.run()
    step.update_execution_context()

    assert west_execution_context.data_registry.find_data(ExternalProject) == [
        ExternalProject(name="zephyr", revision="v3.2.0", path=step._west_workspace_dir / "external/zephyr")
    ]


def test_west_install_publishes_revision_scoped_path_so_consumers_find_it(west_execution_context: Mock) -> None:
    _write_single_dep_manifest(west_execution_context.project_root_dir)
    west_execution_context.create_process_executor.return_value = Mock()
    step = WestInstall(west_execution_context, "deps", {"revision_scoped_paths": True})
    (step._west_workspace_dir / "external/zephyr/v3.2.0").mkdir(parents=True)  # simulate the scoped clone

    step.run()
    step.update_execution_context()

    published = west_execution_context.data_registry.find_data(ExternalProject)[0]
    assert published.name == "zephyr"
    assert published.path == step._west_workspace_dir / "external/zephyr/v3.2.0"


def test_west_install_publishes_external_project_on_cache_hit(west_execution_context: Mock) -> None:
    _write_single_dep_manifest(west_execution_context.project_root_dir)
    west_execution_context.create_process_executor.return_value = Mock()
    step = WestInstall(west_execution_context, "deps")
    (step._west_workspace_dir / "external/zephyr").mkdir(parents=True)
    step.run()  # produces the persisted install result on disk

    west_execution_context.data_registry = DataRegistry()
    cached_step = WestInstall(west_execution_context, "deps")  # a later invocation that skips run()
    cached_step.update_execution_context()

    assert [p.name for p in west_execution_context.data_registry.find_data(ExternalProject)] == ["zephyr"]


# ============================================================================
# Generic Execution Context Inheritance Tests
# ============================================================================


class CustomExecutionContext(ExecutionContext):
    """Custom execution context with additional attributes for testing generic inheritance."""

    def __init__(self, project_root_dir: Path, custom_attribute: str) -> None:
        super().__init__(project_root_dir)
        self.custom_attribute = custom_attribute


class CustomWestInstall(WestInstall[CustomExecutionContext]):
    """Subclass that uses a custom execution context type."""

    def _collect_manifests(self) -> list[WestManifestFile]:
        # Access the custom attribute - this verifies type safety
        _ = self.execution_context.custom_attribute
        return super()._collect_manifests()

    def get_custom_attribute(self) -> str:
        """Method that accesses the custom execution context attribute."""
        return self.execution_context.custom_attribute


def test_west_install_generic_inheritance_with_custom_context(tmp_path: Path) -> None:
    """Test that WestInstall can be subclassed with a custom ExecutionContext type."""
    custom_context = CustomExecutionContext(tmp_path, custom_attribute="test_value")

    step = CustomWestInstall(custom_context, "group_name")

    # Verify the custom attribute is accessible via the typed getter
    assert step.get_custom_attribute() == "test_value"
    # Verify the execution context is the same instance we passed in
    assert step.execution_context is custom_context


def test_west_install_generic_subclass_collect_manifests(tmp_path: Path) -> None:
    """Test that overridden _collect_manifests can access custom context attributes."""
    custom_context = CustomExecutionContext(tmp_path, custom_attribute="manifest_test")

    # Create a manifest file to be collected
    manifest_content = """
manifest:
  remotes:
    - name: origin
      url-base: https://github.com/org
  projects:
    - name: dep1
      remote: origin
      revision: v1.0.0
      path: deps/dep1
"""
    manifest_file = tmp_path / "west.yaml"
    manifest_file.write_text(manifest_content)

    step = CustomWestInstall(custom_context, "group_name")

    assert assert_element_of_type(step._manifests, WestManifest).projects[0].name == "dep1"


def test_two_west_install_steps_with_different_manifests_skip_on_the_second_run(west_execution_context: Mock, project: Path) -> None:
    """Regression for #18: two steps of the same class must not share their run record or generated files."""
    manifest = (
        "manifest:\n  remotes:\n    - name: origin\n      url-base: https://github.com/org\n"
        "  projects:\n    - name: {name}\n      remote: origin\n      revision: v1.0.0\n      path: modules/{name}\n"
    )
    (project / "west.yaml").write_text(manifest.format(name="zephyr"))
    (project / "west-optional.yaml").write_text(manifest.format(name="cmsis"))

    for _ in range(2):
        # No group name: a flat pipeline file puts both steps in the same build folder.
        for config in (None, {"manifest_file": "west-optional.yaml"}):
            step = WestInstall(west_execution_context, None, config)
            Executor(step.output_dir).execute(step)

    # west init + west update for each step on the first round only.
    assert west_execution_context.create_process_executor.call_count == 4
