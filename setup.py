"""Copies the example configs and the built frontend into the package at build time, so a non-editable install
(``pip install .`` or a wheel) finds them. An editable install or a source checkout reads the originals."""
import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parent


class BuildWithAssets(build_py):
    def run(self):
        super().run()
        dest = Path(self.build_lib) / "irsense_server" / "_bundle"
        for src, name in ((ROOT / "configs", "configs"), (ROOT / "web" / "dist", "dist")):
            if src.is_dir():
                shutil.rmtree(dest / name, ignore_errors=True)
                shutil.copytree(src, dest / name)


setup(cmdclass={"build_py": BuildWithAssets})
