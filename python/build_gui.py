"""Build the graphical interface as a program with PyInstaller.

    pip install -r python/requirements-gui.txt pyinstaller
    python python/build_gui.py <folder with the engine library>

The result is dist/swmm-gui.
"""
import sys
from pathlib import Path

import PyInstaller.__main__

here = Path(__file__).resolve().parent
engine = Path(sys.argv[1]).resolve()
PyInstaller.__main__.run([
    str(here / "run_gui.py"), "--name=swmm-gui", "--windowed", "--noconfirm", "--clean",
    f"--paths={here}",
    # as data: the engine keeps its files together in one folder
    f"--add-data={engine}:bin", f"--add-data={here / 'models'}:models",
    "--hidden-import=matplotlib.backends.backend_pdf",
    "--hidden-import=matplotlib.backends.backend_svg",
    f"--add-data={here / 'swmm_gui' / 'basemap.html'}:swmm_gui",
    "--collect-data=swmmio", "--collect-all=swmm", "--collect-all=pyswmm",
    "--copy-metadata=pyswmm", "--copy-metadata=swmm-toolkit", "--copy-metadata=swmmio",
    "--exclude-module=tkinter", "--exclude-module=scipy", "--exclude-module=pyarrow",
    "--exclude-module=pkg_resources", "--exclude-module=setuptools", "--exclude-module=pytest",
    "--exclude-module=pyswmm.tests",
    "--hidden-import=swmmio.tests.data",  # swmmio imports its test models at the start
    "--exclude-module=IPython", "--exclude-module=PyQt5", "--exclude-module=PyQt6",
])
