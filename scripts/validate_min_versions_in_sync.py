#!/usr/bin/env python3
"""
Check pandas required and optional dependencies are synced across:

pixi.toml
pandas/compat/_optional.py
pyproject.toml

TODO: doc/source/getting_started/install.rst

This is meant to be run as a pre-commit hook - to run it manually, you can do:

    pre-commit run validate-min-versions-in-sync --all-files
"""

from __future__ import annotations

import pathlib
import sys
import tomllib
from typing import (
    TYPE_CHECKING,
    Any,
)

if TYPE_CHECKING:
    from collections.abc import (
        Mapping,
        Sequence,
    )

BASE_PATH = pathlib.Path(__file__).parents[1]
DOC_PATH = (BASE_PATH / "doc/source/getting_started/install.rst").resolve()
PIXI_PATH = (BASE_PATH / "pixi.toml").resolve()
CODE_PATH = (BASE_PATH / "pandas/compat/_optional.py").resolve()
PYPROJECT_PATH = (BASE_PATH / "pyproject.toml").resolve()
EXCLUDE_DEPS = {"blosc", "tzdata", "pyqt", "pyqt5"}
ADDITIONAL_PIXI_OPTIONAL_DEPENDENCIES = {
    ("feature", "optional-dependencies-no-py315", "dependencies"): None,
    ("feature", "pyarrow", "dependencies"): None,
    ("feature", "test-base", "dependencies"): {"pytest"},
    ("feature", "test-clipboard", "dependencies"): {"qtpy"},
}
# pandas package is not available
# in pre-commit environment
sys.path.append(str(BASE_PATH / "pandas/compat"))
sys.path.append(str(BASE_PATH / "pandas/util"))
import _exceptions
import version

sys.modules["pandas.util.version"] = version
sys.modules["pandas.util._exceptions"] = _exceptions
import _optional


def _strip_extra_specifiers(version: str) -> str:
    # e.g. ">=2.11.0,!=2.14.1" -> only the minimum version is compared here
    return version.split(",", maxsplit=1)[0]


def _expand_extra(
    optional_dependencies: Mapping[str, Sequence[str]], extra: str
) -> frozenset[str]:
    dependencies: set[str] = set()
    for dependency in optional_dependencies[extra]:
        # drop the environment marker, if any
        dependency = dependency.split(";", maxsplit=1)[0].strip()
        if dependency.startswith("pandas["):
            nested_extras = dependency.removeprefix("pandas[").removesuffix("]")
            for nested_extra in nested_extras.split(","):
                dependencies |= _expand_extra(
                    optional_dependencies, nested_extra.strip()
                )
        else:
            dependencies.add(dependency)
    return frozenset(dependencies)


def get_toml_map_from(toml_dic: dict[str, Any]) -> dict[str, str]:
    toml_deps: dict[str, str] = {}
    optional_dependencies = toml_dic["project"]["optional-dependencies"]
    for dependency in _expand_extra(optional_dependencies, "all"):
        toml_package, toml_version = dependency.split(">=")
        toml_version = _strip_extra_specifiers(toml_version)
        if toml_deps.setdefault(toml_package, toml_version) != toml_version:
            raise ValueError(
                f"{toml_package} has conflicting minimum versions across "
                f"extras: {toml_deps[toml_package]} and {toml_version}"
            )
    return toml_deps


def get_versions_from_code() -> dict[str, str]:
    """Min versions for checking within pandas code."""
    install_map = _optional.INSTALL_MAPPING
    inverse_install_map = {v: k for k, v in install_map.items()}
    versions = _optional.VERSIONS
    for item in EXCLUDE_DEPS:
        item = inverse_install_map.get(item, item)
        versions.pop(item, None)
    return {install_map.get(k, k).casefold(): v for k, v in versions.items()}


def get_versions_from_ci(content: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """Min versions in pixi.toml for testing all optional dependencies."""
    separator = "" if any(line.endswith(("\n", "\r")) for line in content) else "\n"
    pixi_toml = tomllib.loads(separator.join(content))
    install_map = _optional.INSTALL_MAPPING
    required_deps = _get_required_dependencies_from_pixi_content(content, pixi_toml)
    optional_deps = _get_dependencies_from_pixi_table(
        pixi_toml["feature"]["optional-dependencies"]["dependencies"],
        install_map,
    )
    required_deps.update(
        _get_dependencies_from_pixi_table(
            pixi_toml["feature"]["numpy"]["dependencies"],
            install_map,
        )
    )
    for keys, packages in ADDITIONAL_PIXI_OPTIONAL_DEPENDENCIES.items():
        dependencies = pixi_toml
        for key in keys:
            dependencies = dependencies[key]
        optional_deps.update(
            _get_dependencies_from_pixi_table(dependencies, install_map, packages)
        )
    return required_deps, optional_deps


def _get_required_dependencies_from_pixi_content(
    content: list[str], pixi_toml: dict[str, Any]
) -> dict[str, str]:
    # pixi.toml keeps build and required deps in the same TOML table.
    required_deps = {}
    in_dependencies = False
    in_required_dependencies = False
    for line in content:
        line = line.strip()
        if not line:
            continue
        if line.startswith("["):
            in_dependencies = line == "[dependencies]"
            in_required_dependencies = False
            continue
        if not in_dependencies:
            continue
        if line.casefold() == "# required dependencies":
            in_required_dependencies = True
            continue
        if line.startswith("#"):
            in_required_dependencies = False
            continue
        if not in_required_dependencies:
            continue
        package = line.split("=", maxsplit=1)[0].strip()
        version = _get_version_from_pixi_spec(pixi_toml["dependencies"][package])
        if version is not None and package not in EXCLUDE_DEPS:
            required_deps[package.casefold()] = version
    return required_deps


def _get_dependencies_from_pixi_table(
    dependencies: dict[str, str | dict[str, Any]],
    install_map: dict[str, str],
    packages: set[str] | None = None,
) -> dict[str, str]:
    versions = {}
    for package, spec in dependencies.items():
        package = install_map.get(package, package).casefold()
        if package in EXCLUDE_DEPS or (
            packages is not None and package not in packages
        ):
            continue
        version = _get_version_from_pixi_spec(spec)
        if version is not None:
            versions[package] = version
    return versions


def _get_version_from_pixi_spec(spec: str | dict[str, Any]) -> str | None:
    if isinstance(spec, dict):
        spec = spec.get("version", "")
    if spec in {"", "*"}:
        return None
    for operator in ("==", ">=", "="):
        if spec.startswith(operator):
            version = spec.removeprefix(operator).split(",", maxsplit=1)[0]
            if "*" not in version:
                return version
    return None


def get_versions_from_toml() -> dict[str, str]:
    """Min versions in pyproject.toml for pip install pandas[extra]."""
    install_map = _optional.INSTALL_MAPPING
    with open(PYPROJECT_PATH, "rb") as pyproject_f:
        pyproject_toml = tomllib.load(pyproject_f)
    test_dependencies = _expand_extra(
        pyproject_toml["project"]["optional-dependencies"], "test"
    )
    pytest_plugins = frozenset(
        dep.split(">=")[0] for dep in test_dependencies if dep.startswith("pytest-")
    )
    optional_dependencies = {
        install_map.get(package, package).casefold(): version
        for package, version in get_toml_map_from(pyproject_toml).items()
        if package not in pytest_plugins
    }
    for item in EXCLUDE_DEPS:
        optional_dependencies.pop(item, None)
    return optional_dependencies


def main() -> int:
    ret = 0
    with open(PIXI_PATH, encoding="utf-8") as f:
        _, ci_optional = get_versions_from_ci(f.readlines())
    code_optional = get_versions_from_code()
    pyproject_optional = get_versions_from_toml()

    diff = (
        ci_optional.items() | code_optional.items() | pyproject_optional.items()
    ) - (ci_optional.items() & code_optional.items() & pyproject_optional.items())

    if diff:
        packages = {package for package, _ in diff}
        out = sys.stdout
        out.write(
            f"The follow minimum version differences were found between  "
            f"{PIXI_PATH}, {CODE_PATH} AND {PYPROJECT_PATH}. "
            f"Please ensure these are aligned: \n\n"
        )

        for package in packages:
            out.write(
                f"{package}\n"
                f"{PIXI_PATH}: {ci_optional.get(package, 'Not specified')}\n"
                f"{CODE_PATH}: {code_optional.get(package, 'Not specified')}\n"
                f"{PYPROJECT_PATH}: {pyproject_optional.get(package, 'Not specified')}\n\n"  # noqa: E501
            )
        ret |= 1
    return ret


if __name__ == "__main__":
    sys.exit(main())
