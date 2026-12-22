<!---
   Build.md

   Created: Dec 2, 2019
   Updated:

   Author: Michael E. Tryby
           US EPA - ORD/CESER
--->


## Building SWMM

Needed: CMake 3.13 or newer and a C/C++ compiler with OpenMP (Visual Studio Build Tools on Windows,
GCC on Linux). From the repository root:

```
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

The library and `runswmm` appear in `build/bin/Release`.
