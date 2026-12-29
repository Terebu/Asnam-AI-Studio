# ASNAM Mobile Compatibility Checker integration

Bundled ASNAM-owned source: [Terebu/ASNAM-AMCC](https://github.com/Terebu/ASNAM-AMCC), tag v0.1.0, commit `8cdeb906c2890ea66247903f5d4c951a5dfcf796`. The Studio integration includes only static scan dependencies; no previous scans, user projects, fixtures, model weights, executables, or generated files are copied. Source remains attributed to the ASNAM project. The upstream repository had no separate license declaration at the pinned revision; the code is its owner's authorized integration and is not represented as a separately licensed third-party package.

Studio-specific changes: reject linked `game`/SDK `common` roots; allow a bounded scratch directory on the Studio data drive for nested RPA inspection. No Ren’Py lint execution or SDK/engine installation is exposed.
