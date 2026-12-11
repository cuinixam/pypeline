import errno
import os
import shutil
import sys
from pathlib import Path
from unittest.mock import Mock, call, patch

import pytest

from pypeline.bootstrap.run import (
    CERTIFI_REQUIREMENT,
    BootstrapConfig,
    CreateBootstrapEnvironment,
    CreateVirtualEnvironment,
    PyPiSource,
    PyPiSourceParser,
    UserNotificationException,
    instantiate_os_specific_venv,
    main,
)


def test_pip_configure(tmp_path: Path) -> None:
    # Arrange
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir(parents=True)

    # Act
    my_venv = instantiate_os_specific_venv(venv_dir)
    my_venv.pip_configure("https://my.pypi.org/simple/stable")

    # Assert
    pip_ini = venv_dir / ("pip.ini" if sys.platform.startswith("win32") else "pip.conf")
    assert pip_ini.exists()
    assert (
        pip_ini.read_text()
        == """\
[global]
index-url = https://my.pypi.org/simple/stable
"""
    )

    # Act: call item under test again with different index-url and verify_ssl=False
    my_venv.pip_configure("https://some.other.pypi.org/simple/stable", False)

    # Assert
    assert (
        pip_ini.read_text()
        == """\
[global]
index-url = https://some.other.pypi.org/simple/stable
cert = false
"""
    )


def test_gitignore_configure(tmp_path: Path) -> None:
    # Arrange
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir(parents=True)

    # Act
    my_venv = instantiate_os_specific_venv(venv_dir)
    my_venv.gitignore_configure()

    # Assert
    gitignore = venv_dir / ".gitignore"
    assert gitignore.exists()
    assert gitignore.read_text() == "*\n"


@pytest.mark.parametrize(
    "toml_content, section_name, expected_source",
    [
        # Poetry style
        pytest.param(
            """
[tool.poetry.source]
name = "my_pypi"
url = "https://pypi.org/simple"
verify_ssl = true # Extra key should be ignored
""",
            "tool.poetry.source",
            PyPiSource(name="my_pypi", url="https://pypi.org/simple"),
            id="poetry_source",
        ),
        # Pipfile style (double brackets, different section name)
        pytest.param(
            """
[[source]]
name = "pipfile_pypi"
url = "https://pipfile.org/simple"
""",
            "source",
            PyPiSource(name="pipfile_pypi", url="https://pipfile.org/simple"),
            id="pipfile_source",
        ),
        # UV style (double brackets, different section name)
        pytest.param(
            """
[[tool.uv.index]]
name = "uv_pypi"
url = "https://uv.org/simple"
""",
            "tool.uv.index",
            PyPiSource(name="uv_pypi", url="https://uv.org/simple"),
            id="uv_index",
        ),
        # Arbitrary section name, valid content
        pytest.param(
            """
[my.custom.repo]
name = "custom_repo"
url = "https://custom.com/repo"
""",
            "my.custom.repo",
            PyPiSource(name="custom_repo", url="https://custom.com/repo"),
            id="custom_section_name",
        ),
        # Multiple sections, only one valid source
        pytest.param(
            """
[tool.poetry]
name = "my_package"
version = "0.1.0"

[[tool.uv.index]]
name = "the_correct_one"
url = "https://correct.com/pypi"

[tool.pytest.ini_options]
minversion = "6.0"
""",
            "tool.uv.index",
            PyPiSource(name="the_correct_one", url="https://correct.com/pypi"),
            id="multiple_sections_one_valid",
        ),
        # Section with quoted values (double quotes are stripped, single quotes are not)
        pytest.param(
            """
[source]
name = "quoted_pypi"
url = "https://quoted.org/simple"
""",
            "source",
            PyPiSource(name="quoted_pypi", url="https://quoted.org/simple"),
            id="quoted_values",
        ),
        pytest.param(
            """
[tool.poetry]
name = "not_a_source_section"
version = "1.0"
""",
            "tool.poetry.source",
            None,
            id="irrelevant_section",
        ),
    ],
)
def test_find_pypi_source_in_content(toml_content: str, section_name: str, expected_source: PyPiSource | None) -> None:
    # Act
    pypi_source = PyPiSourceParser.from_toml_content(toml_content, section_name)

    # Assert
    assert pypi_source == expected_source


def test_pypi_source_from_pipfile(tmp_path: Path) -> None:
    # Arrange: Create project directory
    project_dir = tmp_path / "some_project"
    project_dir.mkdir(parents=True)

    # Act: No config files exist
    pypi_source = PyPiSourceParser.from_pyproject(project_dir)
    # Assert: Should find nothing
    assert pypi_source is None

    # Arrange: Add Pipfile with a source
    pipfile = project_dir / "Pipfile"
    pipfile.write_text(
        """
[[source]]
name = "pipfile_pypi"
url = "https://pipfile.org/simple"
verify_ssl = true
"""
    )
    # Act: Only Pipfile exists
    pypi_source = PyPiSourceParser.from_pyproject(project_dir)
    # Assert: Should find the source from Pipfile
    assert pypi_source == PyPiSource(name="pipfile_pypi", url="https://pipfile.org/simple")


def test_pypi_source_from_pyproject_toml(tmp_path: Path) -> None:
    # Arrange: Create project directory
    project_dir = tmp_path / "some_project"
    project_dir.mkdir(parents=True)

    # Act: No config files exist
    pypi_source = PyPiSourceParser.from_pyproject(project_dir)
    # Assert: Should find nothing
    assert pypi_source is None

    # Arrange: Add pyproject.toml with tool.poetry.source section
    pyproject_toml = project_dir / "pyproject.toml"
    pyproject_toml.write_text(
        """
[tool.otherstuff]
key = "value"

# This should be found because it matches tool.poetry.source
[tool.poetry.source]
name = "poetry_pypi_in_pyproject"
url = "https://poetry-pyproject.org/simple"

[build-system]
requires = ["setuptools"]
build-backend = "setuptools.build_meta"
"""
    )
    # Act
    pypi_source = PyPiSourceParser.from_pyproject(project_dir)
    # Assert
    assert pypi_source == PyPiSource(name="poetry_pypi_in_pyproject", url="https://poetry-pyproject.org/simple")


@pytest.mark.parametrize(
    "package_manager, python_version, expected_calls",
    [
        pytest.param(
            "uv>=0.6",
            "3.13",
            [
                ("UV_PYTHON", "3.13"),
                ("UV_MANAGED_PYTHON", "false"),
                ("UV_NO_PYTHON_DOWNLOADS", "true"),
            ],
            id="uv_with_version",
        ),
        pytest.param(
            "uv>=0.6",
            "3.11.5",
            [
                ("UV_PYTHON", "3.11.5"),
                ("UV_MANAGED_PYTHON", "false"),
                ("UV_NO_PYTHON_DOWNLOADS", "true"),
            ],
            id="uv_with_patch_version",
        ),
        pytest.param(
            "poetry>=2.0",
            "3.13",
            [
                ("POETRY_VIRTUALENVS_PREFER_ACTIVE_PYTHON", "false"),
                ("POETRY_VIRTUALENVS_USE_POETRY_PYTHON", "true"),
            ],
            id="poetry_with_version",
        ),
    ],
)
def test_ensure_correct_python_version_sets_env_vars(
    tmp_path: Path,
    package_manager: str,
    python_version: str,
    expected_calls: list[tuple[str, str]],
) -> None:
    """Test that _ensure_correct_python_version sets the correct environment variables."""
    # Arrange
    project_dir = tmp_path / "project"
    project_dir.mkdir(parents=True)

    config = BootstrapConfig(
        python_version=python_version,
        package_manager=package_manager,
    )

    bootstrap_env = CreateBootstrapEnvironment(config, project_dir)
    create_venv = CreateVirtualEnvironment(project_dir, bootstrap_env)

    # Mock the helper method to avoid actual environment modification
    mock_set_env = Mock()
    with patch.object(create_venv, "_set_env_var", mock_set_env):
        # Act
        create_venv._ensure_correct_python_version()

        # Assert: Verify _set_env_var was called with the right arguments
        expected_call_objects = [call(key, value) for key, value in expected_calls]
        mock_set_env.assert_has_calls(expected_call_objects)
        assert mock_set_env.call_count == len(expected_calls)


@pytest.mark.parametrize(
    "skip_venv_delete, stored_version, expect_emptied",
    [
        pytest.param(False, "3.10.0", True, id="delete_on_version_mismatch"),
        pytest.param(True, "3.10.0", False, id="skip_delete_on_version_mismatch"),
        pytest.param(False, None, True, id="delete_when_no_marker"),
        pytest.param(True, None, False, id="skip_delete_when_no_marker"),
        pytest.param(False, f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}", False, id="no_delete_when_version_matches"),
    ],
)
def test_check_python_version_compatibility_empties_venv_without_removing_it(
    tmp_path: Path,
    skip_venv_delete: bool,
    stored_version: str | None,
    expect_emptied: bool,
) -> None:
    project_dir = tmp_path / "project"
    venv_dir = project_dir / ".venv"
    (venv_dir / "lib").mkdir(parents=True)
    (venv_dir / "lib" / "module.py").write_text("")
    (venv_dir / "pyvenv.cfg").write_text("")
    if stored_version:
        (venv_dir / ".python_version").write_text(stored_version)

    config = BootstrapConfig(package_manager="uv>=0.6")
    bootstrap_env = CreateBootstrapEnvironment(config, project_dir)
    create_venv = CreateVirtualEnvironment(project_dir, bootstrap_env, skip_venv_delete=skip_venv_delete)

    real_rmtree = shutil.rmtree

    def rmtree_refusing_mount_point(path: Path) -> None:
        if Path(path) == venv_dir:
            raise OSError(errno.EBUSY, "Device or resource busy", str(path))
        real_rmtree(path)

    with patch("pypeline.bootstrap.run.shutil.rmtree", side_effect=rmtree_refusing_mount_point):
        create_venv._check_python_version_compatibility()

    assert venv_dir.is_dir()
    assert (not any(venv_dir.iterdir())) == expect_emptied


@pytest.mark.parametrize(
    "stored_version",
    [
        pytest.param(None, id="no_marker"),
        pytest.param("3.10.0", id="version_mismatch"),
    ],
)
def test_check_python_version_compatibility_reports_failed_venv_deletion(tmp_path: Path, stored_version: str | None) -> None:
    project_dir = tmp_path / "project"
    venv_dir = project_dir / ".venv"
    (venv_dir / "lib").mkdir(parents=True)
    if stored_version:
        (venv_dir / ".python_version").write_text(stored_version)

    config = BootstrapConfig(package_manager="uv>=0.6")
    bootstrap_env = CreateBootstrapEnvironment(config, project_dir)
    create_venv = CreateVirtualEnvironment(project_dir, bootstrap_env)

    with (
        patch("pypeline.bootstrap.run.shutil.rmtree", side_effect=PermissionError("python.exe is in use")),
        pytest.raises(UserNotificationException, match="Could not delete the contents of the virtual environment"),
    ):
        create_venv._check_python_version_compatibility()


def test_get_inputs_includes_python_executable(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir(parents=True)
    config = BootstrapConfig(package_manager="poetry>=2.1.0")
    env = CreateBootstrapEnvironment(config, project_dir)

    inputs = env.get_inputs()

    assert Path(os.path.realpath(sys.executable)) in inputs


@pytest.mark.parametrize("bundled_pip_version, expected_exit_code", [("26.2.1", 1), ("26.2.2", 0)])
def test_main_requires_fixed_pip_in_ensurepip(tmp_path: Path, bundled_pip_version: str, expected_exit_code: int) -> None:
    config_file = tmp_path / "bootstrap.json"
    config_file.write_text(f'{{"bootstrap_cache_dir": "{(tmp_path / "bootstrap_cache").as_posix()}"}}')

    with (
        patch("pypeline.bootstrap.run.ensurepip.version", return_value=bundled_pip_version),
        patch("pypeline.bootstrap.run.Executor.execute", return_value=0) as execute,
        patch.object(sys, "argv", ["bootstrap.py", "--project-dir", str(tmp_path), "--config", str(config_file)]),
    ):
        assert main() == expected_exit_code

    assert execute.called == (expected_exit_code == 0)


def test_create_bootstrap_environment_installs_certifi_floor_with_custom_packages(tmp_path: Path) -> None:
    config = BootstrapConfig(bootstrap_packages=["truststore"], bootstrap_cache_dir=tmp_path / "bootstrap_cache")
    bootstrap_env = CreateBootstrapEnvironment(config, tmp_path)

    with (
        patch("pypeline.bootstrap.run.venv.create"),
        patch("pypeline.bootstrap.run.VirtualEnvironment.pip") as pip,
    ):
        bootstrap_env.run()

    assert CERTIFI_REQUIREMENT in pip.call_args.args[0]


def test_bootstrap_env_hash_changes_with_certifi_floor() -> None:
    config = BootstrapConfig(python_version="3.13")

    with patch("pypeline.bootstrap.run.CERTIFI_REQUIREMENT", "certifi>=2000.1.1"):
        old_hash = config.compute_bootstrap_env_hash()

    assert config.compute_bootstrap_env_hash() != old_hash
