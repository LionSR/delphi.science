"""Adds to a built package the files the library shares with the site, which owns them (`[tool.delphi]` in pyproject.toml)."""

import shutil
import tomllib
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

HERE = Path(__file__).resolve().parent
SITE_FILES = tomllib.loads((HERE / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["delphi"]["site-files"]


class BuildWithSiteFiles(build_py):
    def run(self) -> None:
        super().run()
        if self.editable_mode:  # an editable install reads them from the checkout
            return
        for name in SITE_FILES:
            target = Path(self.build_lib) / "delphi" / "data" / "site" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE.parent / "site" / name, target)


setup(cmdclass={"build_py": BuildWithSiteFiles})
