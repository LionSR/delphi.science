"""Adds to a built package and sdist the files the library shares with the site, which owns them (`[tool.delphi]` in pyproject.toml)."""

import shutil
import tomllib
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

HERE = Path(__file__).resolve().parent
SITE_FILES = tomllib.loads((HERE / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["delphi"]["site-files"]


def _site_source(name: str) -> Path:
    checkout = HERE.parent / "site" / name
    if checkout.is_file():
        return checkout
    bundled = HERE / "delphi" / "data" / "site" / name
    if bundled.is_file():
        return bundled
    raise FileNotFoundError(f"Missing shared site file {name!r} in {checkout} and {bundled}")


class BuildWithSiteFiles(build_py):
    def run(self) -> None:
        super().run()
        if self.editable_mode:  # an editable install reads them from the checkout
            return
        for name in SITE_FILES:
            target = Path(self.build_lib) / "delphi" / "data" / "site" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(_site_source(name), target)


class SdistWithSiteFiles(sdist):
    def make_release_tree(self, base_dir: str, files: list[str]) -> None:
        super().make_release_tree(base_dir, files)
        for name in SITE_FILES:
            target = Path(base_dir) / "delphi" / "data" / "site" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(_site_source(name), target)


setup(cmdclass={"build_py": BuildWithSiteFiles, "sdist": SdistWithSiteFiles})
