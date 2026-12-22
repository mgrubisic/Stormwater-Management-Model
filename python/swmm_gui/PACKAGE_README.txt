SWMM PYTHON INTERFACE
=====================

Start swmm-gui (Windows: swmm-gui.exe). No installation, Python or compiler is needed.
File > Open demo model shows a small example; F9 runs the simulation.

This is an unofficial program with the SWMM engine of
https://github.com/mgrubisic/Stormwater-Management-Model
It is not an EPA product and is not endorsed by EPA. It does not replace all functions
of EPA's own interface yet; see python/swmm_gui/README.md in the repository.

The program is not signed, so Windows may ask for a confirmation at the first start.

It contains Qt and Qt for Python (LGPL 3, https://www.qt.io, sources at
https://code.qt.io), PyQtGraph (MIT), Matplotlib, NumPy, pandas and NetworkX (BSD-type
licences), pyproj (MIT), pyshp (MIT) and Python.
It also contains three projects of https://github.com/pyswmm: PySWMM (BSD 2-Clause),
swmm-toolkit (CC0 and MIT) and swmmio (MIT, copyright Adam Erispaha and swmmio developers).
The Qt libraries are separate files in the folder _internal and can be replaced.
