# Changelog

## [0.10.0](https://github.com/thevivotran/carange/compare/v0.9.0...v0.10.0) (2027-01-02)


### Features

* **email:** hold personal GrabFood orders for review ([#123](https://github.com/thevivotran/carange/issues/123)) ([f1f6edf](https://github.com/thevivotran/carange/commit/f1f6edffee54220910cc4e60550a138c5aff2a00))
* **email:** mark hand-forwarded expenses as an advance ([f8a0832](https://github.com/thevivotran/carange/commit/f8a0832cf53edbd34c1b6dc3106586f68944da09))
* **email:** mark hand-forwarded expenses as an advance ([41eaf2b](https://github.com/thevivotran/carange/commit/41eaf2b794081185b629f24b51aa72fe8b43773e))
* **email:** set the spender on hand-forwarded mail ([95d2f03](https://github.com/thevivotran/carange/commit/95d2f0379e1e83e574b73d239eccf6c5f1f0d856))
* **email:** set the spender on hand-forwarded mail ([187d79f](https://github.com/thevivotran/carange/commit/187d79f512c7fccabca6741797efdef93aa14142))
* **forecast:** project usual spending, likely range and monthly breakdown ([#116](https://github.com/thevivotran/carange/issues/116)) ([eedd19c](https://github.com/thevivotran/carange/commit/eedd19c3ba8a41b7edff10cd01dafc8718f526b6))


### Bug Fixes

* **deps:** set minimum versions for certifi, h11 and idna ([#126](https://github.com/thevivotran/carange/issues/126)) ([ed56aba](https://github.com/thevivotran/carange/commit/ed56aba55d10a0ba857a3d4ea97c73f80e5e3944))
* **email:** read Vietcombank card payment notifications ([#125](https://github.com/thevivotran/carange/issues/125)) ([575d7c2](https://github.com/thevivotran/carange/commit/575d7c2981fb0825ccdea05a4ccee24c48867305))
* **email:** read Vietcombank transfer receipts and skip its other mail ([#120](https://github.com/thevivotran/carange/issues/120)) ([6f8960e](https://github.com/thevivotran/carange/commit/6f8960eaef7bcff1404b6dd7d85dc5a47245c165))
* **email:** treat GrabFood receipts with no payment section as family ([827bf75](https://github.com/thevivotran/carange/commit/827bf75d8d52c8c9bea589c35c18471cf534fe80))
* **email:** treat GrabFood receipts with no payment section as family ([3b54c30](https://github.com/thevivotran/carange/commit/3b54c30da80b8c3a644b35cdddac83946a527ba1))
* **security:** address Hermes security scan findings ([98aead0](https://github.com/thevivotran/carange/commit/98aead034825c984368d6d05b9e73bc079c97d65))
* **security:** bound email header decoding so one mail cannot stall ingestion ([#121](https://github.com/thevivotran/carange/issues/121)) ([b6cfbd9](https://github.com/thevivotran/carange/commit/b6cfbd9f746917ac9bac399afedc1d36749ec144))
* **security:** bound the time spent parsing a large message ([749dd94](https://github.com/thevivotran/carange/commit/749dd944f9cb95af938e567d87a2b435e6ad8371))
* **security:** format the new tests ([10d10c8](https://github.com/thevivotran/carange/commit/10d10c8fae9e5b87ba57ccc6e9838809b1d84490))
* **security:** hold mail from unverified senders for review ([994be43](https://github.com/thevivotran/carange/commit/994be43357d68e1e47ddae0df217de68f08eeece))
* **security:** keep exported text from being read as a spreadsheet formula ([7155905](https://github.com/thevivotran/carange/commit/7155905edb422a692a7311203d25fcb2365cf6d9))
* **security:** keep one bad message from stopping mail import ([f001e37](https://github.com/thevivotran/carange/commit/f001e3739fccef0c0a65cbe2a1c07ebea7cb8e5d))
* **security:** mask DB password and Telegram token in logs ([#117](https://github.com/thevivotran/carange/issues/117)) ([21997e3](https://github.com/thevivotran/carange/commit/21997e3197ac0a6eb48c06420b19dadd7bf1ab7d))
* **security:** pass stored names to click handlers through data attributes ([6eb299e](https://github.com/thevivotran/carange/commit/6eb299eebb2ff9a395d60a0d6c6ac8c8a899ba60))
* **security:** pin and verify third-party browser assets ([de46cf9](https://github.com/thevivotran/carange/commit/de46cf910ff72bf26bef9e0cfd9dc33d1e36de2b))
* **security:** tie the mailbox password to its host and user ([930e3f0](https://github.com/thevivotran/carange/commit/930e3f00d9b069d24d1c866cd906498b789ed801))
* **security:** verify the mail server certificate in the connection test ([6df6503](https://github.com/thevivotran/carange/commit/6df65031b8909a9bb5407b42f71f40f6eb57a586))
* **ux:** make shared data-money inputs IME-safe too ([3dbe78e](https://github.com/thevivotran/carange/commit/3dbe78e31bc13d777a5e4f69fbac43c62693adee))
* **ux:** readable surfaces and text in dark mode on every page ([#124](https://github.com/thevivotran/carange/issues/124)) ([40c47ea](https://github.com/thevivotran/carange/commit/40c47ea3213351699aa2d91aae6bf2ce1f876766))
* **ux:** Vietnamese alphabetical category order on every page ([bc3e05a](https://github.com/thevivotran/carange/commit/bc3e05a03eed5cae157a2bec34c3b2a309fbfded))
* **ux:** Vietnamese IME-safe amount entry and Vietnamese category order ([f0e8fc1](https://github.com/thevivotran/carange/commit/f0e8fc1aa0d83e66a23e5139097200cfb7c5e6c7))

## [0.9.0](https://github.com/thevivotran/carange/compare/v0.8.0...v0.9.0) (2026-11-15)


### Features

* **ux:** faster quick-add and calmer first-run states ([#103](https://github.com/thevivotran/carange/issues/103)) ([3192cf5](https://github.com/thevivotran/carange/commit/3192cf5059bb33f893cde069f82acfc8d811c6b7))
* **ux:** regroup navigation and split Settings into tabs ([#104](https://github.com/thevivotran/carange/issues/104)) ([764e811](https://github.com/thevivotran/carange/commit/764e811f599b1b8db081881a69dc9c552822f733))


### Bug Fixes

* **deps:** bump mako to 1.4.3 (GHSA-5639-2j2p-m4mx) ([#107](https://github.com/thevivotran/carange/issues/107)) ([305b138](https://github.com/thevivotran/carange/commit/305b138a6e47d740dfa3883bf4ecfecc9e7bc7ba))
* **deps:** patch soupsieve and opentelemetry-api advisories ([3d0d5ac](https://github.com/thevivotran/carange/commit/3d0d5acd39e540b201d3f593818487eac5371240))
* **deps:** sync uv.lock with patched anyio/soupsieve/urllib3 ([a087060](https://github.com/thevivotran/carange/commit/a087060fcb691f39cb8ee6b690a562031ab58669))
* **security:** block CSRF, reflected XSS, and open redirects ([f551f24](https://github.com/thevivotran/carange/commit/f551f241ca5da5013b24367e280f0ef02a9a4731))
* **ux:** accessibility and visual polish pass ([#105](https://github.com/thevivotran/carange/issues/105)) ([dd887a6](https://github.com/thevivotran/carange/commit/dd887a6aee75093b79436bebdaa7ebf600121384))
* **ux:** trust & correctness pass from the UX review ([8995ada](https://github.com/thevivotran/carange/commit/8995ada8409fd8e5575501ed6f9dbdf898df43e0))

## [0.8.0](https://github.com/thevivotran/carange/compare/v0.7.0...v0.8.0) (2026-09-26)


### Features

* **dashboard:** unify money-flow classification in a ledger module ([702e68f](https://github.com/thevivotran/carange/commit/702e68f096abb23a7c8f4d623d76d6fc6c0ca243))
* **transactions:** attribute transactions to a household spender ([ce6d31a](https://github.com/thevivotran/carange/commit/ce6d31a8310ca89172a5d2e5d9c0cf812793160c))


### Bug Fixes

* **deps:** patch anyio and soupsieve advisories ([163cc8b](https://github.com/thevivotran/carange/commit/163cc8b705105dbd38d01888e5646e427712a045))
* **email-worker:** handle Grab's new currency-symbol receipt format ([668be18](https://github.com/thevivotran/carange/commit/668be1840f161fb713aa8820768f9cb87e3b8dba))
* **ledger:** Phase 4 clean corrections — savings/investment roles + net worth ([b43bdcb](https://github.com/thevivotran/carange/commit/b43bdcbf2921ff81608ae05827bf1cb3b055dd29))


### Documentation

* **ledger:** document the "adding a new money pot" contract ([2955737](https://github.com/thevivotran/carange/commit/2955737b9b50f2be369036ec34ef579425ae2c74))

## [0.7.0](https://github.com/thevivotran/carange/compare/v0.6.0...v0.7.0) (2026-07-05)


### Features

* add income sources tracking with comp event timeline ([b34c43b](https://github.com/thevivotran/carange/commit/b34c43b7cdacb68803522a3a0134239a56b81a43))


### Bug Fixes

* renumber income_sources migration to 0034 ([6eaba3d](https://github.com/thevivotran/carange/commit/6eaba3d6e58e56f48881f6ff1f6df0961b36a1d2))
* **security:** bump pydantic-settings to 2.14.2 in uv.lock ([44cca5f](https://github.com/thevivotran/carange/commit/44cca5f4f6c28e02b5255cd35b50c91b7a51923c))
* serialize first-boot schema creation across uvicorn workers ([95b830a](https://github.com/thevivotran/carange/commit/95b830a3e180a503af4fc8717ddd33125a33e032))

## [0.6.0](https://github.com/thevivotran/carange/compare/v0.5.1...v0.6.0) (2026-07-04)


### Features

* add category spend_nature and reporting-time outlier filter ([#75](https://github.com/thevivotran/carange/issues/75)) ([85d5a9b](https://github.com/thevivotran/carange/commit/85d5a9bacfa4b2e236815ce3ed5b449ac1a6aacc))


### Bug Fixes

* **tx:** make duplicate-warning modal ship on all pages ([#71](https://github.com/thevivotran/carange/issues/71)) ([baad7b4](https://github.com/thevivotran/carange/commit/baad7b469208fc1a2efe0064321b58040699f9bb))


### Performance Improvements

* eliminate N+1 queries in CSV import, ingest batch, forecast, and per-page category cache ([#72](https://github.com/thevivotran/carange/issues/72)) ([023d45e](https://github.com/thevivotran/carange/commit/023d45e69ea7dab8c609fc218219988e856a351d))

## [0.5.1](https://github.com/thevivotran/carange/compare/v0.5.0...v0.5.1) (2026-07-02)


### Bug Fixes

* **qa:** 11 confirmed UX/data bugs from dogfood + Claude Code audit ([#68](https://github.com/thevivotran/carange/issues/68)) ([1759033](https://github.com/thevivotran/carange/commit/1759033e651f371841f8c9e8a28baae1b48aaf87))

## [0.5.0](https://github.com/thevivotran/carange/compare/v0.4.0...v0.5.0) (2026-06-23)


### Features

* **savings:** add Trash button and modal for soft-deleted bundles ([78db06e](https://github.com/thevivotran/carange/commit/78db06e19e3fb879913d5e9eba540cb32c8b9408))


### Bug Fixes

* auto-load categories when opening Add Transaction modal ([#66](https://github.com/thevivotran/carange/issues/66)) ([dd1e210](https://github.com/thevivotran/carange/commit/dd1e210787111e0900b3bca33ed6c7264ea1d78b))
* double /v1/ in Ollama chat endpoint URL ([#62](https://github.com/thevivotran/carange/issues/62)) ([b0b82f0](https://github.com/thevivotran/carange/commit/b0b82f0690caf09f5f77ec18c26b0ce24347c25f))
* handle pgloader OID-prefixed index names in migration 0029 ([#64](https://github.com/thevivotran/carange/issues/64)) ([f57cfec](https://github.com/thevivotran/carange/commit/f57cfecc6de7807b91f7168fb3da2fc561efbacf))
* resolve JS function naming collisions, remove flashy loading UX, sync summary with filters ([577b55c](https://github.com/thevivotran/carange/commit/577b55c131343a6ceff76bac0de2993936563ec5))
* savings-bundle dedup + symmetric cash_on_hand + op-surplus ([#65](https://github.com/thevivotran/carange/issues/65)) ([9d092e3](https://github.com/thevivotran/carange/commit/9d092e36991da3aad2e6b79a96a0b40b3407c27d))
* **savings:** remove Savings Goal monetary progress bar ([a50f869](https://github.com/thevivotran/carange/commit/a50f86941adc1f59f7c48272775c6937f2a0cff5))
* use /chat/completions relative to the already-/v1 base URL. ([b0b82f0](https://github.com/thevivotran/carange/commit/b0b82f0690caf09f5f77ec18c26b0ce24347c25f))


### Performance Improvements

* comprehensive DB performance tuning ([#63](https://github.com/thevivotran/carange/issues/63)) ([3b03060](https://github.com/thevivotran/carange/commit/3b0306055e82a2490ce33b91eba78e3b8f3fed1b))

## [0.4.0](https://github.com/thevivotran/carange/compare/v0.3.1...v0.4.0) (2026-06-21)


### Features

* **budget:** budget-aware transactions and Telegram notifications ([#50](https://github.com/thevivotran/carange/issues/50)) ([89437aa](https://github.com/thevivotran/carange/commit/89437aaa76b94a2d9378d0ab3710b9c50206442a))
* **savings-transactions:** unify forms, auto-create linked tx, categ… ([#51](https://github.com/thevivotran/carange/issues/51)) ([a21b5b4](https://github.com/thevivotran/carange/commit/a21b5b427139272ec37d35306c829ce5fd2c5919))
* **telegram:** fix notification format, add budget bar to ingested txns, and add ?focus deep-link ([#46](https://github.com/thevivotran/carange/issues/46)) ([5823257](https://github.com/thevivotran/carange/commit/58232573bc967e25ae1516a82313f51a12a932ad))


### Bug Fixes

* **notify:** surface missing-credentials warning and pass telegram_hide_amounts to manual tx ping ([#48](https://github.com/thevivotran/carange/issues/48)) ([6d4a75f](https://github.com/thevivotran/carange/commit/6d4a75fa4b18a2534677e3b3ea9daf1dafe00793))
* resolve merge conflict in build.yaml — accept both actions/checkout@v7 and dorny/paths-filter@v4 ([c0c263b](https://github.com/thevivotran/carange/commit/c0c263b13dccceee7571f23065d24344f688045b))


### Documentation

* update all README files to reflect current PostgreSQL-only, budget, forecast, and Telegram notifications state ([ed5640b](https://github.com/thevivotran/carange/commit/ed5640b01ed5e9f7bfe4fe2b7a9afceafd89efca))

## [0.3.1](https://github.com/thevivotran/carange/compare/v0.3.0...v0.3.1) (2026-06-18)


### Bug Fixes

* **telegram:** force IPv4 to prevent ENETUNREACH in k8s flannel pods ([#44](https://github.com/thevivotran/carange/issues/44)) ([4080684](https://github.com/thevivotran/carange/commit/40806849fc83ce0d8a89ee52f698cbacd30bcac7))

## [0.3.0](https://github.com/thevivotran/carange/compare/v0.2.1...v0.3.0) (2026-06-18)


### Features

* **budget:** surface budget awareness in transactions and Telegram ([#42](https://github.com/thevivotran/carange/issues/42)) ([907f2f7](https://github.com/thevivotran/carange/commit/907f2f763453bc4ce0962401583216a335fe5186))
* **ocr:** upgrade to PaddleOCR 3.x + add VN bank parsers + AI fallback loop ([e537c7e](https://github.com/thevivotran/carange/commit/e537c7e836bf7dcb35ae0ced13ac33819c7fe7ac))


### Bug Fixes

* **ci:** use python:3.12-slim base image for ocr-worker Docker build ([94b5425](https://github.com/thevivotran/carange/commit/94b542569dc28e606d2c86fb0f7b422c54d62904))
* **security:** add human approval gate for AI-generated parsers (Option A) ([2b61945](https://github.com/thevivotran/carange/commit/2b61945bc8cb305bcf79942b77260da644f1663b))

## [0.2.1](https://github.com/thevivotran/carange/compare/v0.2.0...v0.2.1) (2026-06-17)


### Bug Fixes

* **notify:** commit tx_ingested atomically with transaction to fix ordering race ([83aa0a1](https://github.com/thevivotran/carange/commit/83aa0a134f76640fc02aa6f19ee9ee0be91a3f58))

## [0.2.0](https://github.com/thevivotran/carange/compare/v0.1.1...v0.2.0) (2026-06-16)


### Features

* **notify:** replace fire-and-forget Telegram with durable event queue ([#39](https://github.com/thevivotran/carange/issues/39)) ([e913f36](https://github.com/thevivotran/carange/commit/e913f36df4902a7ec402f887733f5d64a8ca28ad))


### Bug Fixes

* **notify:** make Telegram sends non-blocking to prevent request stalls ([022400d](https://github.com/thevivotran/carange/commit/022400df579ba1212b346ed81997126ee6bbd11f))

## [0.1.1](https://github.com/thevivotran/carange/compare/v0.1.0...v0.1.1) (2026-06-16)


### Bug Fixes

* **budget:** make progress bar fill consistently reflect % used ([1d88bba](https://github.com/thevivotran/carange/commit/1d88bba757219d98edba868479fa5e80b4d10cdc))
* **notify:** fire Telegram advance ping when converting normal → advance ([a3ea7ad](https://github.com/thevivotran/carange/commit/a3ea7ad664de2748d2f1959a9a049370518a85ce))

## Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project follows [Semantic Versioning](https://semver.org/). Releases and
their changelog entries below are generated automatically by
[release-please](https://github.com/googleapis/release-please) from
[Conventional Commits](https://www.conventionalcommits.org/) merged into `main`.

---

Earlier history is available via `git log` and the merged pull requests on GitHub.
