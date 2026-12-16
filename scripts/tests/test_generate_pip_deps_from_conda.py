import pytest

from scripts.generate_pip_deps_from_conda import conda_package_to_pip


@pytest.mark.parametrize(
    "conda, pip",
    [
        ("pkg-config *", None),
        ("c-compiler *", None),
        ("python 3.14.*", None),
        ("natsort *", "natsort"),
        ("pytest >=8.3.4", "pytest>=8.3.4"),
        ("cython >=3.2.4,<4.0.0a0", "cython>=3.2.4,<4.0.0a0"),
        ("mypy ==2.4.0", "mypy==2.4.0"),
        ("pyarrow 25.*", "pyarrow==25.*"),
        ("pytables >=3.10.2", "tables>=3.10.2"),
        ("meson >=1.7.0,<2", "meson[ninja]>=1.7.0,<2"),
        ("tzdata >=2023.3", "tzdata>=2023.3"),
    ],
)
def test_conda_package_to_pip(conda, pip) -> None:
    assert conda_package_to_pip(conda) == pip
