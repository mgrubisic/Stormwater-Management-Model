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
https://code.qt.io), PyQtGraph (MIT), Matplotlib and NumPy (BSD-type licences) and Python.
The Qt libraries are separate files in the folder _internal and can be replaced.
