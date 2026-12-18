# Changelog

## [0.1.0-alpha.6](https://github.com/data-director-agent/data-director/compare/inventory-v0.1.0-alpha.5...inventory-v0.1.0-alpha.6) (2026-12-18)


### Features

* **artefact-checks:** Check a dataset's data files, not only its code ([#1686](https://github.com/data-director-agent/data-director/issues/1686)) ([3a824cf](https://github.com/data-director-agent/data-director/commit/3a824cf9847e3f112732c9d88b0f53e7c95b148f))
* **inventory:** Identify formats against PRONOM v125 ([#1430](https://github.com/data-director-agent/data-director/issues/1430)) ([58d2d16](https://github.com/data-director-agent/data-director/commit/58d2d1656bf75811bb65b28a4299e9213775047e))
* **inventory:** Pin PRONOM v125 signatures for format identification ([#1433](https://github.com/data-director-agent/data-director/issues/1433)) ([3379998](https://github.com/data-director-agent/data-director/commit/3379998a38851370e41b50c60b279cb071f03ee2))
* **inventory:** Write table fields' summary values under disclosure control ([#1354](https://github.com/data-director-agent/data-director/issues/1354)) ([99b600c](https://github.com/data-director-agent/data-director/commit/99b600ceeeb5d3cac00ac7aa563b98fbb361a9c7))
* **release:** Publish the contract-free libraries to PyPI ([#1685](https://github.com/data-director-agent/data-director/issues/1685)) ([e7b50c1](https://github.com/data-director-agent/data-director/commit/e7b50c14e8f583edcce82e8b9aaca50520e5b99b))


### Documentation

* **specs:** Register the agents' external sources ([#1408](https://github.com/data-director-agent/data-director/issues/1408)) ([d76e185](https://github.com/data-director-agent/data-director/commit/d76e1855f95f6cc3b813754ef9fb9ce077115866))

## [0.1.0-alpha.5](https://github.com/data-director-agent/data-director/compare/inventory-v0.1.0-alpha.4...inventory-v0.1.0-alpha.5) (2026-11-21)


### Features

* **inventory:** build the pyodide bundle and check it against the command ([#1048](https://github.com/data-director-agent/data-director/issues/1048)) ([21d53ab](https://github.com/data-director-agent/data-director/commit/21d53ab74213232eba79637de550342babbe1ece))
* **inventory:** compare personal-data detectors on a synthetic evaluation set ([#1144](https://github.com/data-director-agent/data-director/issues/1144)) ([d3a0106](https://github.com/data-director-agent/data-director/commit/d3a0106a92ada10abda7842c99b731a409847b60))
* **inventory:** flag possible personal data where the command finds it ([#1122](https://github.com/data-director-agent/data-director/issues/1122)) ([3901653](https://github.com/data-director-agent/data-director/commit/39016531293c04534067555da3153759307dca54))
* **inventory:** one inventory of several folders, each updated on its own ([#846](https://github.com/data-director-agent/data-director/issues/846)) ([44a27f7](https://github.com/data-director-agent/data-director/commit/44a27f7c7887c00f2e2ec874d7b25e880de677b6))


### Bug Fixes

* Address the workshop dry-run findings in ethics, files, metadata and the inventory ([#1248](https://github.com/data-director-agent/data-director/issues/1248)) ([a76b427](https://github.com/data-director-agent/data-director/commit/a76b427355b9e12a5c6b41c828de2809f4067211))

## [0.1.0-alpha.4](https://github.com/data-director-agent/data-director/compare/inventory-v0.1.0-alpha.3...inventory-v0.1.0-alpha.4) (2026-11-07)


### Features

* **inventory:** detect pyodide runtime and report per-file progress ([#620](https://github.com/data-director-agent/data-director/issues/620)) ([0634caa](https://github.com/data-director-agent/data-director/commit/0634caa87667a6aa4bb9acc906f91397023883dd))

## [0.1.0-alpha.3](https://github.com/data-director-agent/data-director/compare/inventory-v0.1.0-alpha.2...inventory-v0.1.0-alpha.3) (2026-11-06)


### Features

* **app:** show an inventory in readable form ([e4461f1](https://github.com/data-director-agent/data-director/commit/e4461f1b6314bcdb938cc9a6f5d3f05b1809886c))
* **inventory:** add a TypeScript library for reading an inventory ([aacfbea](https://github.com/data-director-agent/data-director/commit/aacfbeafef963525a366fc318ef913925e61b378))


### Bug Fixes

* **inventory:** complete the package metadata for PyPI ([20918d7](https://github.com/data-director-agent/data-director/commit/20918d7da918d9742a303179c6cd3bbaf3ec3f09))


### Documentation

* describe the inventory library and the inventory dialog, and wire them into CI ([ced5cca](https://github.com/data-director-agent/data-director/commit/ced5ccac2af755851622639ea363f17877aaaf29))
* **inventory:** complete the package metadata for PyPI ([4c3f782](https://github.com/data-director-agent/data-director/commit/4c3f782bdefef97dfc7dd205ced16d80329e458b))

## [0.1.0-alpha.2](https://github.com/data-director-agent/data-director/compare/inventory-v0.1.0-alpha.1...inventory-v0.1.0-alpha.2) (2026-11-06)


### Features

* **inventory:** publish to TestPyPI and add a data-director-inventory command ([#562](https://github.com/data-director-agent/data-director/issues/562)) ([d89c15d](https://github.com/data-director-agent/data-director/commit/d89c15d0b1223bfe70ad7e2163d7fe4cb80f3ec2)), closes [#552](https://github.com/data-director-agent/data-director/issues/552)

## [0.1.0-alpha.1](https://github.com/data-director-agent/data-director/compare/inventory-v0.1.0-alpha...inventory-v0.1.0-alpha.1) (2026-11-05)


### Features

* **app:** attach a folder's inventory in the chat ([#463](https://github.com/data-director-agent/data-director/issues/463)) ([12470f8](https://github.com/data-director-agent/data-director/commit/12470f86a9c7fd7508d5e084c97f0d2895d9a573))
* **inventory:** inventory a dataset's files where they live ([#393](https://github.com/data-director-agent/data-director/issues/393)) ([2238ce6](https://github.com/data-director-agent/data-director/commit/2238ce657e8158931229f4339cafc83a857bbb03))


### Bug Fixes

* **docs:** publish the inventory changelog ([#466](https://github.com/data-director-agent/data-director/issues/466)) ([e238600](https://github.com/data-director-agent/data-director/commit/e238600fadfe267f3af84a11d779088cf42b50d2))


### Documentation

* replace decision records with living specs ([#434](https://github.com/data-director-agent/data-director/issues/434)) ([a19caba](https://github.com/data-director-agent/data-director/commit/a19caba60b1f1fc0049c0a68c29feb2354b97db5))
