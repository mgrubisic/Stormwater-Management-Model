# SWMM graphical user interface (Windows)

Source code of EPA's GUI for SWMM 5.2.4, added unchanged from the archive `swmm524_gui`
(218 files). EPA's own description is in [readme.txt](readme.txt).

| Path | Content |
|---|---|
| `Epaswmm5/` | the GUI project (`Epaswmm5.dproj`) |
| `Components/` | EPA's custom Delphi components, needed before the project can be opened |

## Building

The GUI is written in **Delphi 10.4** and uses its VCL and TeeChart libraries. It cannot be built
with Visual Studio or CMake, and GitHub's machines have no Delphi. Building from the command line
needs a paid Delphi edition: the free Community Edition has no command-line compiler.

In the Delphi IDE:

1. Install the components as described in [Components/Installation.txt](Components/Installation.txt).
2. Open `Epaswmm5/Epaswmm5.dproj`, choose *Windows 64-bit* and *Release*, and build.
3. Put all files from `bin/` of the `swmm-windows-x64` package next to `Epaswmm5.exe`.

The build has not been tried in this fork. The help files (`UserGuide.chm`, `BasicTutorial.chm`,
`InletsTutorial.chm`) are not part of the archive.

## Connection to the engine

`Epaswmm5/swmm5.pas` loads `swmm5.dll` and calls 11 of its functions, all of which the engine in
this repository exports. The GUI accepts result files of engine versions 5.1.000 to 5.2.004
(`VERSIONID1`, `VERSIONID2` in `Uglobals.pas`). If `VERSION` in `src/solver/consts.h` is raised,
`VERSIONID2` has to be raised too.
