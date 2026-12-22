<!---
   Unit_Testing.md

   Created: Dec 2, 2019
   Updated:

   Author: Michael E. Tryby
           US EPA - ORD/CESER
--->


## Unit Testing SWMM

Needed: the build tools listed in [Build.md](../Build.md) and Boost.Test (`libboost-test-dev` on
Ubuntu). From the repository root:

```
cmake -S . -B build-tests -DBUILD_TESTS=ON
cmake --build build-tests --config Debug
ctest --test-dir build-tests -C Debug --output-on-failure
```

The Python tests are described in [python/README.md](../python/README.md).
