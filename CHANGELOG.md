# Changelog

## [1.0.0](https://github.com/LexanderPL/AssetBoard/compare/v1.2.0...v1.0.0) (2027-01-01)


### Features

* **account:** personal sidebar customization (F9.12) ([#374](https://github.com/LexanderPL/AssetBoard/issues/374)) ([f88894d](https://github.com/LexanderPL/AssetBoard/commit/f88894df81205f3a88f7f22242f97f448f59548e))
* add application foundation and configuration ([54c1276](https://github.com/LexanderPL/AssetBoard/commit/54c12769619be59910f98ad3ba992c0a80f792cf))
* add database foundation and money types ([a126310](https://github.com/LexanderPL/AssetBoard/commit/a12631057086bda5d529049c541c33e1433c9e8f))
* add Docker deployment and release automation ([#6](https://github.com/LexanderPL/AssetBoard/issues/6)) ([d2ecb13](https://github.com/LexanderPL/AssetBoard/commit/d2ecb13f63016980427ca579f0a5c193a59d6071))
* add repository scaffold and tooling ([#1](https://github.com/LexanderPL/AssetBoard/issues/1)) ([a7894f0](https://github.com/LexanderPL/AssetBoard/commit/a7894f024476067e376239920138fa4b3172911b))
* **admin:** delete deactivated users and clarify workspace members ([#451](https://github.com/LexanderPL/AssetBoard/issues/451)) ([bb5d4ec](https://github.com/LexanderPL/AssetBoard/commit/bb5d4ec5a656692207bb7e6cd14db966f471940a))
* **admin:** reset account passwords from the Users page ([#563](https://github.com/LexanderPL/AssetBoard/issues/563)) ([41033b3](https://github.com/LexanderPL/AssetBoard/commit/41033b31b4a46cf4cc9ab0bc1afaf3fa0fc3d2df))
* **api:** add workspace-scoped REST API v1 ([b434ef9](https://github.com/LexanderPL/AssetBoard/commit/b434ef97d46d470c65693914896fec313a704222)), refs [#80](https://github.com/LexanderPL/AssetBoard/issues/80)
* **archive:** add encrypted secrets and archive completeness (F9.3) ([#382](https://github.com/LexanderPL/AssetBoard/issues/382)) ([3396af9](https://github.com/LexanderPL/AssetBoard/commit/3396af9baf1dabe2f91e9e15d0d2516796367bbc))
* **archive:** add FIRE scenarios to the workspace archive (F8.6) ([#333](https://github.com/LexanderPL/AssetBoard/issues/333)) ([4974106](https://github.com/LexanderPL/AssetBoard/commit/49741062e7cbd0efdca238b40559861d7cf78841))
* **archive:** add full workspace ledger export (F4.1) ([#174](https://github.com/LexanderPL/AssetBoard/issues/174)) ([1e15ba3](https://github.com/LexanderPL/AssetBoard/commit/1e15ba3a7c2da4bb2aa4d39b84c4cea5e032b297))
* **archive:** archive recurring, income, tax and work data (F3.8) ([#380](https://github.com/LexanderPL/AssetBoard/issues/380)) ([f4866db](https://github.com/LexanderPL/AssetBoard/commit/f4866db504a64fa173e6f5cabe77d48717cf5c68))
* **archive:** extend the workspace archive to loans (F7.8) ([#296](https://github.com/LexanderPL/AssetBoard/issues/296)) ([3d2095c](https://github.com/LexanderPL/AssetBoard/commit/3d2095c5b5bc7e727d97b2213a4fa9fbde2a960c))
* **auth:** add instance administration of user accounts (F1.5 part B) ([#100](https://github.com/LexanderPL/AssetBoard/issues/100)) ([0593062](https://github.com/LexanderPL/AssetBoard/commit/05930624e7beb0037c2ec323fbd057bf1d6da8d3))
* **auth:** add OIDC client, account mapping and password-confirmed linking (F1.3 part A) ([785e15e](https://github.com/LexanderPL/AssetBoard/commit/785e15e9e58a94618323c8c003c6750c97166c3b))
* **auth:** add OIDC sign-in pages, break-glass login and provider logout (F1.3 part B) ([#96](https://github.com/LexanderPL/AssetBoard/issues/96)) ([634593f](https://github.com/LexanderPL/AssetBoard/commit/634593f9919b5c0826b0dccb59305d4b31182d01))
* **auth:** add proxy auth settings, TCP peer capture and shared account mapping (F1.4 part A) ([#97](https://github.com/LexanderPL/AssetBoard/issues/97)) ([3b12b56](https://github.com/LexanderPL/AssetBoard/commit/3b12b56f1aac9fb1c350a318a128d7a19979fe26))
* **auth:** add proxy sign-in routes, proxy-bound sessions and proxy-auth guide (F1.4 part B) ([#98](https://github.com/LexanderPL/AssetBoard/issues/98)) ([3fcb2e8](https://github.com/LexanderPL/AssetBoard/commit/3fcb2e85e8a863499f3a177a16f3b2dd618a660a))
* **auth:** add setup, sign-in and account pages with CSRF and access gate (F1.1 part B2) ([fcf6814](https://github.com/LexanderPL/AssetBoard/commit/fcf6814c1f4ee663d998a48df9f9cab5b3a63b87))
* **auth:** add the audit log page (F1.5 part C) ([#101](https://github.com/LexanderPL/AssetBoard/issues/101)) ([05cf5dc](https://github.com/LexanderPL/AssetBoard/commit/05cf5dca492b54c05672287e87e18e57e124e8ae))
* **auth:** add the profile page with linked sign-in methods (F1.5 part A) ([#99](https://github.com/LexanderPL/AssetBoard/issues/99)) ([d09a700](https://github.com/LexanderPL/AssetBoard/commit/d09a700dc8f8645e5a2a756dc3b38700cf03867c))
* **auth:** add throttle reservations, hash concurrency cap and CSRF primitives (F1.1 part B1) ([2b79af5](https://github.com/LexanderPL/AssetBoard/commit/2b79af5338122d5ba8698dde7b6174d0f41961f8))
* **auth:** add TOTP two-factor authentication (F1.6), with review fixes ([#136](https://github.com/LexanderPL/AssetBoard/issues/136)) ([1e03d02](https://github.com/LexanderPL/AssetBoard/commit/1e03d023dc68e6b7ec659a6c5e368f992cb56bd5))
* **auth:** F1.1 PR A — identity models, local auth services and admin CLI ([698ee69](https://github.com/LexanderPL/AssetBoard/commit/698ee69654c2ca265803c36a2192a1250ec691fd))
* **auth:** lower the minimum password length to 8 ([#107](https://github.com/LexanderPL/AssetBoard/issues/107)) ([d83de3d](https://github.com/LexanderPL/AssetBoard/commit/d83de3d9d69a33cbd66b1a198a8e47adf901f198))
* **auth:** two-step TOTP sign-in ([#173](https://github.com/LexanderPL/AssetBoard/issues/173)) ([5d6af55](https://github.com/LexanderPL/AssetBoard/commit/5d6af55229ee71f5e7cf680c7d06c09b8eb63af7))
* **auth:** verified open registration and password reset by email (pre-release B) ([#133](https://github.com/LexanderPL/AssetBoard/issues/133)) ([e8bc9fc](https://github.com/LexanderPL/AssetBoard/commit/e8bc9fc84052112bb1b6da4206959dc2d78c6566))
* **backups:** scheduled SQLite backups and restore (F9.4) ([#381](https://github.com/LexanderPL/AssetBoard/issues/381)) ([e184b9f](https://github.com/LexanderPL/AssetBoard/commit/e184b9f70057e13c07c444abcb0288d871c40c40))
* bridge performance gaps and auto-link portfolio net worth ([#259](https://github.com/LexanderPL/AssetBoard/issues/259)) ([1d632a1](https://github.com/LexanderPL/AssetBoard/commit/1d632a1d82d0a03fe68309e0d2fe0cdf623caa3e))
* **categories:** give every new workspace the suggested categories automatically ([#118](https://github.com/LexanderPL/AssetBoard/issues/118)) ([eb82693](https://github.com/LexanderPL/AssetBoard/commit/eb82693aeac70e309cdb322574293d3bb34aa568))
* **dashboard:** add configurable Home widgets (F9.1) ([#376](https://github.com/LexanderPL/AssetBoard/issues/376)) ([027d9db](https://github.com/LexanderPL/AssetBoard/commit/027d9dbc6648b60e51e38b1e2513ae1d7981ea15))
* **dashboard:** polish Home widgets and Customise (F9.1) ([#383](https://github.com/LexanderPL/AssetBoard/issues/383)) ([671673b](https://github.com/LexanderPL/AssetBoard/commit/671673b65868f5f9883673f93772a8f94fad9ca5))
* **dashboard:** split portfolio history and add net worth range (F9.1) ([#386](https://github.com/LexanderPL/AssetBoard/issues/386)) ([b13d91d](https://github.com/LexanderPL/AssetBoard/commit/b13d91da82266bec4e2f2087161c769906beaef2))
* **db:** log one line when startup migrations apply ([#104](https://github.com/LexanderPL/AssetBoard/issues/104)) ([1b3407c](https://github.com/LexanderPL/AssetBoard/commit/1b3407cd2802c309f5e790a99135759e131cd73d))
* **demo:** add deterministic demo workspace builder (F9.11a) ([#262](https://github.com/LexanderPL/AssetBoard/issues/262)) ([dc002a9](https://github.com/LexanderPL/AssetBoard/commit/dc002a9605bcd1126c717cc0ae4dab591a60483e))
* **demo:** add public demo mode with daily reset and restrictions (F9.11b) ([#263](https://github.com/LexanderPL/AssetBoard/issues/263)) ([fc4e57c](https://github.com/LexanderPL/AssetBoard/commit/fc4e57c306fe38ae02d20544944512d68cfe5f61))
* **deploy:** native systemd install, Proxmox LXC and Podman guides, release install assets ([#151](https://github.com/LexanderPL/AssetBoard/issues/151)) ([4ad4f10](https://github.com/LexanderPL/AssetBoard/commit/4ad4f1002deabb79469c54450356ce38a2b53940))
* **docs:** complete F9.7 docs, demo data, screenshots and i18n gate ([#396](https://github.com/LexanderPL/AssetBoard/issues/396)) ([27c0b6b](https://github.com/LexanderPL/AssetBoard/commit/27c0b6b48ca5cf6a1574aaddced616290be2085b))
* export the Taxes switch, lock received work months with Edit anyway, square popups ([#186](https://github.com/LexanderPL/AssetBoard/issues/186)) ([3cfecb5](https://github.com/LexanderPL/AssetBoard/commit/3cfecb545527d7371b2d1c6688b4f1fed91b859d))
* **fire:** add FIRE planner scenarios and settings (F8.1) ([#317](https://github.com/LexanderPL/AssetBoard/issues/317)) ([b612394](https://github.com/LexanderPL/AssetBoard/commit/b61239424ba998ad5db3793b97a561b6b5176666))
* **fire:** add scenario comparison and sensitivity (F8.5) ([#329](https://github.com/LexanderPL/AssetBoard/issues/329)) ([f5b39ed](https://github.com/LexanderPL/AssetBoard/commit/f5b39edd62cb7cd0086f86fe98f6cd3a0aaeb3a9))
* **fire:** add the living-plan year review (F8.16) ([#358](https://github.com/LexanderPL/AssetBoard/issues/358)) ([8a00b6b](https://github.com/LexanderPL/AssetBoard/commit/8a00b6bc21e21038039de1fa2dbdf5f19134fcf3))
* **fire:** add the one-plan view and setup wizard (F8.9) ([#344](https://github.com/LexanderPL/AssetBoard/issues/344)) ([0212261](https://github.com/LexanderPL/AssetBoard/commit/021226109143c6d8362415b63cb4ebaf7626723f))
* **fire:** add the optional horizon independence rule (F8.21) ([#375](https://github.com/LexanderPL/AssetBoard/issues/375)) ([8985f3a](https://github.com/LexanderPL/AssetBoard/commit/8985f3a65b693447d4d0e61cb65fe59ce3f17cc6))
* **fire:** add the pure FIRE projection engine (F8.2) ([#319](https://github.com/LexanderPL/AssetBoard/issues/319)) ([77b8c3e](https://github.com/LexanderPL/AssetBoard/commit/77b8c3e0921d9c3a69592f014023414272a0c013))
* **fire:** add the scenario results page, charts and CSV (F8.3) ([#320](https://github.com/LexanderPL/AssetBoard/issues/320)) ([7b1addf](https://github.com/LexanderPL/AssetBoard/commit/7b1addff0da44941cb9b656be7661cdf08f6c8dd))
* **fire:** clean up FIRE results and the editor (F8.15) ([#354](https://github.com/LexanderPL/AssetBoard/issues/354)) ([43e4f26](https://github.com/LexanderPL/AssetBoard/commit/43e4f26a6a05b855c87267b907deef60e9310845))
* **fire:** link FIRE inputs to real data and add loan payoff events (F8.4) ([#324](https://github.com/LexanderPL/AssetBoard/issues/324)) ([d312db2](https://github.com/LexanderPL/AssetBoard/commit/d312db247d59fb2e82949454b1bbbb5593f1dc86))
* **fire:** make FIRE one plan per workspace and archive 2.0 (F8.8) ([#343](https://github.com/LexanderPL/AssetBoard/issues/343)) ([9bca02b](https://github.com/LexanderPL/AssetBoard/commit/9bca02b93f2c3319f858ef79f060dfc9e74cf8eb))
* **fire:** polish FIRE setup and inputs (F8.14) ([#351](https://github.com/LexanderPL/AssetBoard/issues/351)) ([061ca00](https://github.com/LexanderPL/AssetBoard/commit/061ca004e540ee2e46410825a77e8900e69b413f))
* **fire:** polish the FIRE display and input layout (F8.18) ([#366](https://github.com/LexanderPL/AssetBoard/issues/366)) ([d3afda7](https://github.com/LexanderPL/AssetBoard/commit/d3afda716a5427be507b92b5c3d7ce629fabcd1a))
* **fire:** rework the FIRE projection and editor layout (F8.17) ([#361](https://github.com/LexanderPL/AssetBoard/issues/361)) ([b0edf7c](https://github.com/LexanderPL/AssetBoard/commit/b0edf7cb35bcc65d34e237dabcbe7792efd494fc))
* **fire:** split the FIRE plan into read-only view and editor (F8.10) ([#345](https://github.com/LexanderPL/AssetBoard/issues/345)) ([f48c97c](https://github.com/LexanderPL/AssetBoard/commit/f48c97cf081e636a29348ff73c1745e0a281c34a))
* **fire:** unify adjustments and add archived history (F8.11) ([#346](https://github.com/LexanderPL/AssetBoard/issues/346)) ([cd4c1d4](https://github.com/LexanderPL/AssetBoard/commit/cd4c1d4446eb4d5aa4e95ab2676afdeba87e095f))
* **fire:** use live loan schedules in the FIRE projection (F8.12) ([#349](https://github.com/LexanderPL/AssetBoard/issues/349)) ([27ac5ac](https://github.com/LexanderPL/AssetBoard/commit/27ac5ac598707ee6e38f6e56489aed4bbac67b7b))
* **fire:** use real-return coverage and exact compounding (F8.19) ([#368](https://github.com/LexanderPL/AssetBoard/issues/368)) ([9bd8a0b](https://github.com/LexanderPL/AssetBoard/commit/9bd8a0b926dd8d9e1b89f53db27b7cc83cfd7478))
* **home:** make month category widget totals prominent ([#429](https://github.com/LexanderPL/AssetBoard/issues/429)) ([f808d3a](https://github.com/LexanderPL/AssetBoard/commit/f808d3a2aa2f5cb34fb35dc6530c6a0d054be82a))
* import lone CSV files with category mapping (F4.3) ([#203](https://github.com/LexanderPL/AssetBoard/issues/203)) ([33d6456](https://github.com/LexanderPL/AssetBoard/commit/33d64566d6466e8b50d3314695f29ccd38ee97e0))
* **import:** add F4.2 upload and batch framework ([#201](https://github.com/LexanderPL/AssetBoard/issues/201)) ([abf09eb](https://github.com/LexanderPL/AssetBoard/commit/abf09eb475c0db82ad72d25435001c998ad3b4ae))
* **import:** polish CSV mapping and close imported months ([#258](https://github.com/LexanderPL/AssetBoard/issues/258)) ([da92f0a](https://github.com/LexanderPL/AssetBoard/commit/da92f0af71b704338aead203c5dd0a472775b7e3))
* **income:** add work-year totals and calendar click units (F3.9) ([#475](https://github.com/LexanderPL/AssetBoard/issues/475)) ([066b886](https://github.com/LexanderPL/AssetBoard/commit/066b88602732bc8934e226b87e37604d7bc0c07a))
* **income:** F3.4 income sources and work logs, with F3.5 month integration ([#149](https://github.com/LexanderPL/AssetBoard/issues/149)) ([ad1fc01](https://github.com/LexanderPL/AssetBoard/commit/ad1fc011c132b90c937ddf67a92032f37930e77f))
* **income:** F3.7 work calendar with derived month work logs ([#155](https://github.com/LexanderPL/AssetBoard/issues/155)) ([ced5b35](https://github.com/LexanderPL/AssetBoard/commit/ced5b35e9c284b615c9cc03fdccb5d677a6616a9))
* **income:** Income page cards and four-step Add income ([#176](https://github.com/LexanderPL/AssetBoard/issues/176)) ([c718d04](https://github.com/LexanderPL/AssetBoard/commit/c718d0432abd5cb77f7b1e3dbbc23f8348ebf368))
* **investments:** F6.1 asset classes and instruments ([#227](https://github.com/LexanderPL/AssetBoard/issues/227)) ([35d5ceb](https://github.com/LexanderPL/AssetBoard/commit/35d5ceb8f1fecb802673ffbe9d8af3b8c4d37d3e))
* **investments:** F6.10 dividends, interest and splits ([#254](https://github.com/LexanderPL/AssetBoard/issues/254)) ([6cb24bf](https://github.com/LexanderPL/AssetBoard/commit/6cb24bf0edc51a8093b6e32369e268e7ee06af5e))
* **investments:** F6.11 risk tiers and target allocation ([#251](https://github.com/LexanderPL/AssetBoard/issues/251)) ([9434ed7](https://github.com/LexanderPL/AssetBoard/commit/9434ed76e4384e308280df8b54e68304702617ca))
* **investments:** F6.2 transactions and holdings ([#232](https://github.com/LexanderPL/AssetBoard/issues/232)) ([fb6b067](https://github.com/LexanderPL/AssetBoard/commit/fb6b067b125b41363aea03842f360722b2da7477))
* **investments:** F6.2a base-currency settlement and bulk add of transactions ([#244](https://github.com/LexanderPL/AssetBoard/issues/244)) ([33bb52f](https://github.com/LexanderPL/AssetBoard/commit/33bb52f62c63b8df956594a06ef6a336ccef8c2e))
* **investments:** F6.3 prices, FX and manual price entry ([#233](https://github.com/LexanderPL/AssetBoard/issues/233)) ([3197ae5](https://github.com/LexanderPL/AssetBoard/commit/3197ae5bb382332886714657a0bf7459e3edebd4))
* **investments:** F6.5 bond model valuation ([#236](https://github.com/LexanderPL/AssetBoard/issues/236)) ([8ca38cb](https://github.com/LexanderPL/AssetBoard/commit/8ca38cb4b8ff6f34a045b8915e7f7ad0085c31e3))
* **investments:** F6.6 portfolio overview and allocation ([#240](https://github.com/LexanderPL/AssetBoard/issues/240)) ([c8f68e3](https://github.com/LexanderPL/AssetBoard/commit/c8f68e3f2455f7acc7569e4e53114e319a716296))
* **investments:** F6.7 performance over time and XIRR ([#247](https://github.com/LexanderPL/AssetBoard/issues/247)) ([2cccb2f](https://github.com/LexanderPL/AssetBoard/commit/2cccb2faecb5a0f9962b55d107766059a4001c7e))
* **investments:** F6.8 net-worth links ([#250](https://github.com/LexanderPL/AssetBoard/issues/250)) ([693ead9](https://github.com/LexanderPL/AssetBoard/commit/693ead99abe54f0ba67438645c873714d9b7c7e6))
* **investments:** F6.9 archive extension for investments ([#252](https://github.com/LexanderPL/AssetBoard/issues/252)) ([25fdc78](https://github.com/LexanderPL/AssetBoard/commit/25fdc782a4e28914a68fb734ccfad99a9989e6d1))
* **investments:** F6.9 standalone investment transaction import ([#253](https://github.com/LexanderPL/AssetBoard/issues/253)) ([ba2f06f](https://github.com/LexanderPL/AssetBoard/commit/ba2f06fe00f24fec6723787ff3afe8d64b7de887))
* **investments:** polish transaction, portfolio and risk UI ([#260](https://github.com/LexanderPL/AssetBoard/issues/260)) ([4a99797](https://github.com/LexanderPL/AssetBoard/commit/4a997972ee1e55e66e8b6fa2a2f737768ff8d0e6))
* **investments:** show the latest 10 price points and disclose older ones ([#447](https://github.com/LexanderPL/AssetBoard/issues/447)) ([ac9e3d5](https://github.com/LexanderPL/AssetBoard/commit/ac9e3d5ce04003831276455c94fe9ded1a7fad9e))
* **investments:** simplify instrument allocation and pricing form ([#527](https://github.com/LexanderPL/AssetBoard/issues/527)) ([431578c](https://github.com/LexanderPL/AssetBoard/commit/431578c26870595ddd9b461f4c008b980ff30780))
* **invitations:** require an email address for every new invitation ([#116](https://github.com/LexanderPL/AssetBoard/issues/116)) ([4d028ad](https://github.com/LexanderPL/AssetBoard/commit/4d028addd3c80ff64a0709f887af245394d2f86b))
* **ledger:** add an explicit plan or record choice ([#562](https://github.com/LexanderPL/AssetBoard/issues/562)) ([bdcdac7](https://github.com/LexanderPL/AssetBoard/commit/bdcdac7686a71ca8b77961502fb6b2ffdcf7d4a2))
* **ledger:** add budget lines (planned values), plan copy and the auto-copy setting (F2.3 part A) ([#117](https://github.com/LexanderPL/AssetBoard/issues/117)) ([d7f0ec9](https://github.com/LexanderPL/AssetBoard/commit/d7f0ec9947373f29491d4922a2c00e282d6e0ac3))
* **ledger:** add categories with inline edit, reorder, archive and seed set (F2.1) ([#108](https://github.com/LexanderPL/AssetBoard/issues/108)) ([166b010](https://github.com/LexanderPL/AssetBoard/commit/166b010ba6f3be7ac27cc9e01d3c695644498606))
* **ledger:** add month pages with navigation, closing and the closed-month guard (F2.5) ([#109](https://github.com/LexanderPL/AssetBoard/issues/109)) ([403ff2d](https://github.com/LexanderPL/AssetBoard/commit/403ff2d96014409abf0a05a29c0d5109110bc39a))
* **ledger:** add month-page transaction entry with fast keyboard entry, autocomplete and undo (F2.2 part B) ([#115](https://github.com/LexanderPL/AssetBoard/issues/115)) ([750c18b](https://github.com/LexanderPL/AssetBoard/commit/750c18b586b9b685fa099444f2b0878102c61419))
* **ledger:** add the transactions model and service, base-currency lock and closed-month warning (F2.2 part A) ([#113](https://github.com/LexanderPL/AssetBoard/issues/113)) ([f0339d1](https://github.com/LexanderPL/AssetBoard/commit/f0339d1b35306a59025e11263063e4eca3ea1ef6))
* **ledger:** edit planned values in the month summary, copy the plan, auto-copy on open (F2.3 part B) ([#121](https://github.com/LexanderPL/AssetBoard/issues/121)) ([e35b4f5](https://github.com/LexanderPL/AssetBoard/commit/e35b4f5425b0b5ec49f68d9d2ed49e99ef815717))
* **ledger:** filter the month's transactions by a summary category (F2.4 part B) ([#125](https://github.com/LexanderPL/AssetBoard/issues/125)) ([a8846df](https://github.com/LexanderPL/AssetBoard/commit/a8846dfecb5f837a6f52c613f2f20783e4c15960))
* **ledger:** month summary with actuals, differences and KPIs (F2.4 part A) ([#124](https://github.com/LexanderPL/AssetBoard/issues/124)) ([ad786a8](https://github.com/LexanderPL/AssetBoard/commit/ad786a8c8f44f310a6c9afacaa47570e3c44b775))
* **ledger:** transaction search, CSV export and bulk recategorize (F2.6) ([#126](https://github.com/LexanderPL/AssetBoard/issues/126)) ([0f8ce10](https://github.com/LexanderPL/AssetBoard/commit/0f8ce1089fa1e73dc621b8b3735fb983148f61eb))
* **loans:** add cost components to the loan wizard ([#299](https://github.com/LexanderPL/AssetBoard/issues/299)) ([5a5aceb](https://github.com/LexanderPL/AssetBoard/commit/5a5aceb05a580586dd2038646e8fe1c81916824e))
* **loans:** add F7.1 loan terms and configuration ([#288](https://github.com/LexanderPL/AssetBoard/issues/288)) ([7f2e03e](https://github.com/LexanderPL/AssetBoard/commit/7f2e03e5a0f3e666c03c3394139e61025885fe38))
* **loans:** add F7.5 actual payments and checkpoints ([#293](https://github.com/LexanderPL/AssetBoard/issues/293)) ([5c6f500](https://github.com/LexanderPL/AssetBoard/commit/5c6f500c45cfa4de02e5e0637cf01cb494fa86e7))
* **loans:** add F7.6 loan integrations ([#294](https://github.com/LexanderPL/AssetBoard/issues/294)) ([89ed3aa](https://github.com/LexanderPL/AssetBoard/commit/89ed3aad9ae625ea30be1561d1eb9b1f10af0fd3))
* **loans:** add F7.7 installment plans ([#295](https://github.com/LexanderPL/AssetBoard/issues/295)) ([30f6812](https://github.com/LexanderPL/AssetBoard/commit/30f6812376a3b30ac99a9cbd683abac0888e317a))
* **loans:** add the F7.2 schedule engine ([#290](https://github.com/LexanderPL/AssetBoard/issues/290)) ([0557716](https://github.com/LexanderPL/AssetBoard/commit/0557716863d81eedaf58b8f876abdb065b8539ab))
* **loans:** add the F7.3 loan page, schedule and charts ([#291](https://github.com/LexanderPL/AssetBoard/issues/291)) ([b128d53](https://github.com/LexanderPL/AssetBoard/commit/b128d53a01449d1fb00e0a48324514dd9a4134fd))
* **loans:** add the F7.4 what-if scenarios ([#292](https://github.com/LexanderPL/AssetBoard/issues/292)) ([df16ae0](https://github.com/LexanderPL/AssetBoard/commit/df16ae0aed12fb4410571aef9a4dbdbca2b5a812))
* **loans:** merge the overview and add a repayment progress bar ([#300](https://github.com/LexanderPL/AssetBoard/issues/300)) ([2dcbc02](https://github.com/LexanderPL/AssetBoard/commit/2dcbc02db44b61cade31006573d7a1790c62a327))
* **loans:** mix fixed and reference-rate timelines ([#313](https://github.com/LexanderPL/AssetBoard/issues/313)) ([94a8362](https://github.com/LexanderPL/AssetBoard/commit/94a8362e2a06078e73ddb1ff7a1b188c5c4e4e58))
* **loans:** partial transfers and the interest-only phase (F7.10) ([#331](https://github.com/LexanderPL/AssetBoard/issues/331)) ([1218974](https://github.com/LexanderPL/AssetBoard/commit/12189742bb556a90da257834ee51fe2b3c47d1ae))
* **loans:** payment variance and scenario cards ([#305](https://github.com/LexanderPL/AssetBoard/issues/305)) ([18c0b44](https://github.com/LexanderPL/AssetBoard/commit/18c0b4483e8b55e81f24eaaa2ea95e71d48ffb7d))
* **loans:** portfolio list and schedule controls ([#304](https://github.com/LexanderPL/AssetBoard/issues/304)) ([80c76a6](https://github.com/LexanderPL/AssetBoard/commit/80c76a6dba23c9a717048827f5ea6ae17a9e11d6))
* **loans:** split the loan overview and settings ([#302](https://github.com/LexanderPL/AssetBoard/issues/302)) ([6ee6d82](https://github.com/LexanderPL/AssetBoard/commit/6ee6d82b3843502c0c2997205f0a765402d65ee3))
* **loans:** wizard review, installment progress and reference-rate polish ([#306](https://github.com/LexanderPL/AssetBoard/issues/306)) ([c8b945b](https://github.com/LexanderPL/AssetBoard/commit/c8b945b533417870d01107e141506ea711c87ff6))
* **month:** complete F3.5 month integration (forecast toggle, overdue badge, tests) ([#153](https://github.com/LexanderPL/AssetBoard/issues/153)) ([e6c899c](https://github.com/LexanderPL/AssetBoard/commit/e6c899ca8308b394eceba6c0439c0283816a570f))
* **months:** In and Out on the Month page, tax names on tax payments ([#180](https://github.com/LexanderPL/AssetBoard/issues/180)) ([4df7a5a](https://github.com/LexanderPL/AssetBoard/commit/4df7a5aea66472cdb6702a285cb9f7eccfee2f39))
* **months:** Plan and Actual with pending on the Month page ([#177](https://github.com/LexanderPL/AssetBoard/issues/177)) ([3626aab](https://github.com/LexanderPL/AssetBoard/commit/3626aabb771bd4e05a3702db213d55f76a4b3cda))
* **networth:** derive net-worth history on read (F5.9) ([#356](https://github.com/LexanderPL/AssetBoard/issues/356)) ([aa51bc0](https://github.com/LexanderPL/AssetBoard/commit/aa51bc024c7ce27d10618ac08fff8e9e71c1bc6e))
* **networth:** edit value-history entries ([#327](https://github.com/LexanderPL/AssetBoard/issues/327)) ([a8236a2](https://github.com/LexanderPL/AssetBoard/commit/a8236a2c6bbee0dea97ff3104b6a8dacd2ad181c))
* **networth:** F5.1 categories and items ([#208](https://github.com/LexanderPL/AssetBoard/issues/208)) ([53a44d9](https://github.com/LexanderPL/AssetBoard/commit/53a44d919ef31e9e177a6c6565effd59823db954))
* **networth:** F5.2 summary and net worth ([#210](https://github.com/LexanderPL/AssetBoard/issues/210)) ([7b120ef](https://github.com/LexanderPL/AssetBoard/commit/7b120efddbc57f60047d7bebee18dcd8b9005d1c))
* **networth:** F5.3 snapshots and net-worth history ([#211](https://github.com/LexanderPL/AssetBoard/issues/211)) ([4c68d76](https://github.com/LexanderPL/AssetBoard/commit/4c68d7666ce4f791b08984cd04e0bf88e3b7ed08))
* **networth:** F5.4 linked values and resolver framework ([#212](https://github.com/LexanderPL/AssetBoard/issues/212)) ([94900b5](https://github.com/LexanderPL/AssetBoard/commit/94900b5d041848e9ef6c1373efaa9619c4be5fde))
* **networth:** F5.5 archive net worth and import valuations ([#213](https://github.com/LexanderPL/AssetBoard/issues/213)) ([8d97d33](https://github.com/LexanderPL/AssetBoard/commit/8d97d33bc4baa0787edad5e88245570b6113eabc))
* **networth:** F5.6 estimate values between entries ([#216](https://github.com/LexanderPL/AssetBoard/issues/216)) ([0b6d64e](https://github.com/LexanderPL/AssetBoard/commit/0b6d64ea93286d1f7c9467b9d7f1bc784a9c2e10))
* **networth:** F5.7 real estate in net worth and investment seed changes ([#248](https://github.com/LexanderPL/AssetBoard/issues/248)) ([eb7b355](https://github.com/LexanderPL/AssetBoard/commit/eb7b35549317c593d75406b5001172ad5bca50f2))
* **networth:** one combined summary donut and in-place category editing ([#269](https://github.com/LexanderPL/AssetBoard/issues/269)) ([7d8a1bf](https://github.com/LexanderPL/AssetBoard/commit/7d8a1bfc38ee52c55298e363de3454889a4ce3f7))
* **networth:** replace the summary donut with one assets-vs-liabilities bar ([#273](https://github.com/LexanderPL/AssetBoard/issues/273)) ([9d4844f](https://github.com/LexanderPL/AssetBoard/commit/9d4844f948ec2cb2e65ee3426cbda43d3c2c4177))
* **notifications:** deliver workspace reminders and price alerts by email ([#579](https://github.com/LexanderPL/AssetBoard/issues/579)) ([4d963b7](https://github.com/LexanderPL/AssetBoard/commit/4d963b7b1f920c3dbe64a23f4bb9b8b2bcebb8f0))
* **notifications:** F3.6 reminders through Apprise channels ([#154](https://github.com/LexanderPL/AssetBoard/issues/154)) ([7d3139b](https://github.com/LexanderPL/AssetBoard/commit/7d3139baeff162cddf6c5baabdd80f54a4665627))
* **providers:** F6.4a provider core, NBP/ECB, refresh and settings ([#234](https://github.com/LexanderPL/AssetBoard/issues/234)) ([90bf1a2](https://github.com/LexanderPL/AssetBoard/commit/90bf1a238342be235f7acf91c12754a83197a4ab))
* **providers:** F6.4b CoinGecko, EODHD, provider fields and quota ([#235](https://github.com/LexanderPL/AssetBoard/issues/235)) ([a9480a4](https://github.com/LexanderPL/AssetBoard/commit/a9480a4ab0fa8b98e5390f18b06beb3df40bdd03))
* **providers:** GoldAPI.io precious-metals provider ([#239](https://github.com/LexanderPL/AssetBoard/issues/239)) ([4f6b239](https://github.com/LexanderPL/AssetBoard/commit/4f6b239abc4ea7c49b76dfa5d604058876c6a078))
* **pwa:** add installable web app (F9.10) ([#389](https://github.com/LexanderPL/AssetBoard/issues/389)) ([78d9430](https://github.com/LexanderPL/AssetBoard/commit/78d9430d8feb42276e829e480e0935f4953aac51))
* **recurring:** add F3.2 upcoming inbox ([#137](https://github.com/LexanderPL/AssetBoard/issues/137)) ([a1dba50](https://github.com/LexanderPL/AssetBoard/commit/a1dba5013ef1b7fafbcf919667b3e464fa352284))
* **recurring:** add recurrence engine and scheduled items (F3.1), with review fixes ([#134](https://github.com/LexanderPL/AssetBoard/issues/134)) ([8da2f2c](https://github.com/LexanderPL/AssetBoard/commit/8da2f2c4bf53e2d49c37a6536d668f1471be3639))
* **recurring:** link to income sources and income taxes ([#456](https://github.com/LexanderPL/AssetBoard/issues/456)) ([7c985aa](https://github.com/LexanderPL/AssetBoard/commit/7c985aafcd024bc1a8562c06836507ffc7884da6))
* **recurring:** redesigned Recurring list and guided form with live next dates ([#184](https://github.com/LexanderPL/AssetBoard/issues/184)) ([6cdf3de](https://github.com/LexanderPL/AssetBoard/commit/6cdf3dea9b7ce71f8d9d6afee65ced1be43c82f6))
* **recurring:** show income sources and tax rules read-only ([#465](https://github.com/LexanderPL/AssetBoard/issues/465)) ([49e3ab4](https://github.com/LexanderPL/AssetBoard/commit/49e3ab40126bffe2f720723f40bbfec020bd1c6f))
* **release:** prepare v1.0 release checks and checklist (F9.8) ([#395](https://github.com/LexanderPL/AssetBoard/issues/395)) ([337a009](https://github.com/LexanderPL/AssetBoard/commit/337a009289bb79631048e6f41771cc37b5d5ea26))
* **reports:** add net worth and portfolio history (F10.4/F10.5) ([#402](https://github.com/LexanderPL/AssetBoard/issues/402)) ([b68cc3f](https://github.com/LexanderPL/AssetBoard/commit/b68cc3fd6d511823d27831a2127f1a0d6f971ccf))
* **reports:** add yearly overview, trends, YoY and plan accuracy (F9.2) ([#394](https://github.com/LexanderPL/AssetBoard/issues/394)) ([4bbf58b](https://github.com/LexanderPL/AssetBoard/commit/4bbf58ba7a8943d24801d8c5358db308bcc38571))
* **reports:** expenses by category over time (F10.3) ([#392](https://github.com/LexanderPL/AssetBoard/issues/392)) ([bf55b6b](https://github.com/LexanderPL/AssetBoard/commit/bf55b6baf2aa021199420f1159ab30cf0c112b96))
* **reports:** full-year year-over-year and planning accuracy ([#453](https://github.com/LexanderPL/AssetBoard/issues/453)) ([5448f78](https://github.com/LexanderPL/AssetBoard/commit/5448f78f7559df47bc9c3682ccaf1a168f7cd1d1))
* **reports:** income vs expenses report (F10.1) ([#390](https://github.com/LexanderPL/AssetBoard/issues/390)) ([a2cb51f](https://github.com/LexanderPL/AssetBoard/commit/a2cb51fb0dcb62048b77d3946eab46eb290b03be))
* **reports:** polish report filters, heat scale and trend window (WP1) ([#450](https://github.com/LexanderPL/AssetBoard/issues/450)) ([37bdf6b](https://github.com/LexanderPL/AssetBoard/commit/37bdf6b6b0b2342b19befe0a25e67b340f4162bb))
* **reports:** refine filters, year comparisons and period links ([#421](https://github.com/LexanderPL/AssetBoard/issues/421)) ([ed96c9a](https://github.com/LexanderPL/AssetBoard/commit/ed96c9abf770d4b160bd7eb6a4292a3132e22c21))
* **reports:** remember filters, wrap section nav and refine year heat ([#459](https://github.com/LexanderPL/AssetBoard/issues/459)) ([f5e443c](https://github.com/LexanderPL/AssetBoard/commit/f5e443c37a7aa82607d8d1625011f283617eadaa))
* **reports:** savings rate per month and year (F10.2) ([#391](https://github.com/LexanderPL/AssetBoard/issues/391)) ([d26ea8d](https://github.com/LexanderPL/AssetBoard/commit/d26ea8d923ea0f39912588d972876a6c2ebeb026))
* restore and merge workspace archives (F4.4) ([#204](https://github.com/LexanderPL/AssetBoard/issues/204)) ([592d3ed](https://github.com/LexanderPL/AssetBoard/commit/592d3ed5360901a2cf8181ce2ae0918aa9810787))
* **scheduled:** one-time planned items ([#158](https://github.com/LexanderPL/AssetBoard/issues/158)) ([ea19c0f](https://github.com/LexanderPL/AssetBoard/commit/ea19c0fc96d0da3e674cce17b8a50547b936ccca))
* **security:** complete F9.6 security hardening ([#388](https://github.com/LexanderPL/AssetBoard/issues/388)) ([0a410f1](https://github.com/LexanderPL/AssetBoard/commit/0a410f1d454d925b414d43abcd93be236785a1e6))
* **taxes:** add F3.3 tax rules and calculator ([#138](https://github.com/LexanderPL/AssetBoard/issues/138)) ([668affe](https://github.com/LexanderPL/AssetBoard/commit/668affe873b85b91097036efa7b68e79cb3b27b7))
* **taxes:** tax kinds, guided Taxes page, other taxes and a Taxes switch ([#175](https://github.com/LexanderPL/AssetBoard/issues/175)) ([5819188](https://github.com/LexanderPL/AssetBoard/commit/58191886a07bb26aafb73776adf3b75e605f5ddd))
* **transactions:** keep row actions and context visible on phones ([#530](https://github.com/LexanderPL/AssetBoard/issues/530)) ([6e6e60f](https://github.com/LexanderPL/AssetBoard/commit/6e6e60f4d46f196922dd7e5821d95d225a6e36b7))
* **transactions:** tint larger transactions (per-user setting) ([#171](https://github.com/LexanderPL/AssetBoard/issues/171)) ([6371bc8](https://github.com/LexanderPL/AssetBoard/commit/6371bc81465baa55bbcbec5d3eab1ce15609fd0c))
* **transactions:** tint only genuinely large entries (T-1) ([#449](https://github.com/LexanderPL/AssetBoard/issues/449)) ([6c144f1](https://github.com/LexanderPL/AssetBoard/commit/6c144f1755879f1b3e3370fe7e601aa9e7bf8983))
* **ui,auth:** neutral colour tokens, fixed select arrows, and enumeration-safe separate sign-in messages ([#114](https://github.com/LexanderPL/AssetBoard/issues/114)) ([fce2606](https://github.com/LexanderPL/AssetBoard/commit/fce260668ad2cbe88b719842b505b973b4a332eb))
* **ui:** align the FIRE wizard and polish portfolio tables (F8.20) ([#372](https://github.com/LexanderPL/AssetBoard/issues/372)) ([47bac94](https://github.com/LexanderPL/AssetBoard/commit/47bac94e75787107ef65c96b0f0697a0dbf94a86))
* **ui:** bulk add dialog and equal-height paired widgets ([#398](https://github.com/LexanderPL/AssetBoard/issues/398)) ([b18f98e](https://github.com/LexanderPL/AssetBoard/commit/b18f98ee80f58d16865dc912de90edb52d8fab90))
* **ui:** edit logged days, one-time payments on Upcoming, Skip and Undo in the ledger ([#181](https://github.com/LexanderPL/AssetBoard/issues/181)) ([320514f](https://github.com/LexanderPL/AssetBoard/commit/320514f3cd81c69f3e872008ebbdedd077513be4))
* **ui:** finish the component sweep and document the design system ([#285](https://github.com/LexanderPL/AssetBoard/issues/285)) ([c3d7d50](https://github.com/LexanderPL/AssetBoard/commit/c3d7d5004cd716c44586d655f32c531718c89059))
* **ui:** fit the summary and entry rows on a phone (F9.9) ([#384](https://github.com/LexanderPL/AssetBoard/issues/384)) ([94cb8d0](https://github.com/LexanderPL/AssetBoard/commit/94cb8d095fcae8fa6dcb8d1d400e907b54797218))
* **ui:** give pages one clear title and fix navigation labels ([#281](https://github.com/LexanderPL/AssetBoard/issues/281)) ([6b1ea34](https://github.com/LexanderPL/AssetBoard/commit/6b1ea34062b5e441fab754f8e7428e94c2308573))
* **ui:** income donut on Month, collapsed forms, editable tax attachments, month pickers ([#159](https://github.com/LexanderPL/AssetBoard/issues/159)) ([8a7369e](https://github.com/LexanderPL/AssetBoard/commit/8a7369ea1c2309d8161051ddb2592e9d02cfda93))
* **ui:** make tabs and filters work on phones ([#283](https://github.com/LexanderPL/AssetBoard/issues/283)) ([d4a1f39](https://github.com/LexanderPL/AssetBoard/commit/d4a1f39b9d9e7f25296aa80e3c117e0304ca54fb))
* **ui:** Month and ledger nits — no-plan rows, two summary tables, cell Add button, bigger donuts, grouped category selects ([#187](https://github.com/LexanderPL/AssetBoard/issues/187)) ([b4ca812](https://github.com/LexanderPL/AssetBoard/commit/b4ca812c771da5b251674109d4c62cac6d0d1234))
* **ui:** month flow bar, over-plan rows, export dialog, native money format and lighter navigation ([#144](https://github.com/LexanderPL/AssetBoard/issues/144)) ([96a59ee](https://github.com/LexanderPL/AssetBoard/commit/96a59ee49618bb8a13ae5db18dc2862e278ef00a))
* **ui:** open form entry points in dialogs and close menus on history ([#270](https://github.com/LexanderPL/AssetBoard/issues/270)) ([c461efb](https://github.com/LexanderPL/AssetBoard/commit/c461efba0386d66733082d189dafab8e6b0b7504))
* **ui:** phone menu, Hide pending, softer angled stripes, frameless tables, unified buttons ([#195](https://github.com/LexanderPL/AssetBoard/issues/195)) ([355c622](https://github.com/LexanderPL/AssetBoard/commit/355c622bb1cc402f0f6d3af1b188c3100a8c432f))
* **ui:** polish history, net-worth and settings pages ([#255](https://github.com/LexanderPL/AssetBoard/issues/255)) ([34ffa7b](https://github.com/LexanderPL/AssetBoard/commit/34ffa7b212ad8fba452485589c7fa71addd2e044))
* **ui:** polish portfolio scope, month hints and history pagination ([#363](https://github.com/LexanderPL/AssetBoard/issues/363)) ([7acb9ea](https://github.com/LexanderPL/AssetBoard/commit/7acb9ea17b83d2820eb1dba87563e84fd6c220e5))
* **ui:** put primary create actions at the top ([#278](https://github.com/LexanderPL/AssetBoard/issues/278)) ([0afaf06](https://github.com/LexanderPL/AssetBoard/commit/0afaf0684c125cbfdda23029573b57c49f88a8aa))
* **ui:** quick fixes batch 3 (shading, popovers, upcoming window, favicon) ([#179](https://github.com/LexanderPL/AssetBoard/issues/179)) ([122d4a0](https://github.com/LexanderPL/AssetBoard/commit/122d4a00d09dc1cc52fdbbd0f51b971a905ba109))
* **ui:** refine history actions, asset seeds and tax rates ([#217](https://github.com/LexanderPL/AssetBoard/issues/217)) ([81e3a56](https://github.com/LexanderPL/AssetBoard/commit/81e3a56c6da710fc591fccb31cb11780e63bdfe5))
* **ui:** refresh Home and Transactions visual style ([#535](https://github.com/LexanderPL/AssetBoard/issues/535)) ([249dd01](https://github.com/LexanderPL/AssetBoard/commit/249dd012b8e085a4c5e5ce817dcaf5d566ef2e8a))
* **ui:** reorganize the account menu ([#577](https://github.com/LexanderPL/AssetBoard/issues/577)) ([925c94e](https://github.com/LexanderPL/AssetBoard/commit/925c94e979562bbea53f3edef90989e51dbf2d28))
* **ui:** show visible results for writes and add busy states ([#277](https://github.com/LexanderPL/AssetBoard/issues/277)) ([c52229e](https://github.com/LexanderPL/AssetBoard/commit/c52229e8a034088d03e56e028bc162d52ad9b167))
* **ui:** simplify settings and unify page actions ([#207](https://github.com/LexanderPL/AssetBoard/issues/207)) ([909f8b3](https://github.com/LexanderPL/AssetBoard/commit/909f8b347871b065b97ead8c7aa1f083afe2496f))
* **ui:** simplify upcoming actions and phone filters ([#282](https://github.com/LexanderPL/AssetBoard/issues/282)) ([62c56c5](https://github.com/LexanderPL/AssetBoard/commit/62c56c5f0cec118e840d55d7060f51297cefe164))
* **ui:** spreadsheet look for the main content ([#185](https://github.com/LexanderPL/AssetBoard/issues/185)) ([a79d94c](https://github.com/LexanderPL/AssetBoard/commit/a79d94c22cec6c2cd2550396eec78e66b5e75feb))
* **ui:** standardise row actions and touch targets ([#280](https://github.com/LexanderPL/AssetBoard/issues/280)) ([3abca10](https://github.com/LexanderPL/AssetBoard/commit/3abca10ae4fc229d0b8325219fa27ecc75da70eb))
* **ui:** streamline month, history and recurring flows ([#166](https://github.com/LexanderPL/AssetBoard/issues/166)) ([25881cb](https://github.com/LexanderPL/AssetBoard/commit/25881cb39842bf1c200353891ef8a8013c3db118))
* **ui:** unify settings widths and use Heroicons sidebar icons ([#452](https://github.com/LexanderPL/AssetBoard/issues/452)) ([55a8405](https://github.com/LexanderPL/AssetBoard/commit/55a84050394cfa5051f9eaf0a79dd2492d7854cc))
* **ui:** workspace name in the header, top-right user menu, version and opt-in update check ([#182](https://github.com/LexanderPL/AssetBoard/issues/182)) ([785c236](https://github.com/LexanderPL/AssetBoard/commit/785c2361782dc27ef5026544803153a09bce00bf))
* **web:** F2.7 Home dashboard, Month summary, Transactions and History pages ([#150](https://github.com/LexanderPL/AssetBoard/issues/150)) ([8e1e5bf](https://github.com/LexanderPL/AssetBoard/commit/8e1e5bf2b59453446261131b17884aa4c4806418))
* **web:** implement F0.4 UI shell, i18n, and dev server ([e69e47c](https://github.com/LexanderPL/AssetBoard/commit/e69e47c87c334242275b656a92c7cd11ef127d87))
* **web:** unify successful write feedback as toasts ([#460](https://github.com/LexanderPL/AssetBoard/issues/460)) ([a36ba36](https://github.com/LexanderPL/AssetBoard/commit/a36ba36943e9416e7e5877af90736cc6cdccda06))
* **workspace:** country-first currency and time zone defaults ([#448](https://github.com/LexanderPL/AssetBoard/issues/448)) ([9c4e752](https://github.com/LexanderPL/AssetBoard/commit/9c4e752d0f45d31b1a8d003b54db7da6b213b2e0))
* **workspaces:** add customizable accent colors ([#543](https://github.com/LexanderPL/AssetBoard/issues/543)) ([9b881e4](https://github.com/LexanderPL/AssetBoard/commit/9b881e4b76efbbcf0956ed6626a8326b905dc3d0))
* **workspaces:** add ownership transfer and self-service departure ([444453b](https://github.com/LexanderPL/AssetBoard/commit/444453b062fcf4ca5b5196ce2199f49fff2fdb19)), refs [#557](https://github.com/LexanderPL/AssetBoard/issues/557)
* **workspaces:** add request Context, role guards, scoped repositories and tenant-isolation test (F1.2 part A) ([#90](https://github.com/LexanderPL/AssetBoard/issues/90)) ([6fbc55f](https://github.com/LexanderPL/AssetBoard/commit/6fbc55f763678b3d44e89f132590aa2638a550ff))
* **workspaces:** add single-use invitation links with email lock and invitation-only sign-up (F1.2 part B2) ([#92](https://github.com/LexanderPL/AssetBoard/issues/92)) ([9aff5f3](https://github.com/LexanderPL/AssetBoard/commit/9aff5f39802ef75721d6a17fc9eb38df6a9f75af))
* **workspaces:** add workspace switcher, settings and members pages with last-owner rule (F1.2 part B1) ([#91](https://github.com/LexanderPL/AssetBoard/issues/91)) ([bb1344f](https://github.com/LexanderPL/AssetBoard/commit/bb1344f182cafd4406d624409b91307403a429d1))
* **workspaces:** let owners delete a workspace and all its data ([#139](https://github.com/LexanderPL/AssetBoard/issues/139)) ([4349a00](https://github.com/LexanderPL/AssetBoard/commit/4349a00d435b8d0d348abc626d845bce04fa6a1f))
* **workspaces:** self-service workspace creation with an instance setting (pre-release A3) ([#123](https://github.com/LexanderPL/AssetBoard/issues/123)) ([0f9156a](https://github.com/LexanderPL/AssetBoard/commit/0f9156a09629d885780e59ecc97b20e42ae3fd8e))


### Bug Fixes

* **account:** reorder the sidebar locally until Save ([#379](https://github.com/LexanderPL/AssetBoard/issues/379)) ([e603cf5](https://github.com/LexanderPL/AssetBoard/commit/e603cf5ed7100a667b9c81566be1a0396648dd79))
* address final F0.5 Docker review feedback ([a82e87b](https://github.com/LexanderPL/AssetBoard/commit/a82e87b4e15ff185f5d5e6c1f48495d38f964791))
* **admin:** confirm and audit backup and demo actions ([#425](https://github.com/LexanderPL/AssetBoard/issues/425)) ([20db3c6](https://github.com/LexanderPL/AssetBoard/commit/20db3c67f303638687d7bbc45a3d2812e82c6302))
* apply the small correctness findings ([#432](https://github.com/LexanderPL/AssetBoard/issues/432)) ([2f2d33f](https://github.com/LexanderPL/AssetBoard/commit/2f2d33fb09099bd6228ac7f0057812c915922cbd))
* **auth:** harden sign-in, logging, sessions, imports and config (F11.11) ([#437](https://github.com/LexanderPL/AssetBoard/issues/437)) ([d9c95d7](https://github.com/LexanderPL/AssetBoard/commit/d9c95d792a86fbd059484e24f10c154922aed960))
* **auth:** keep email links strictly ordered so the oldest is dropped ([#261](https://github.com/LexanderPL/AssetBoard/issues/261)) ([4fa9fd2](https://github.com/LexanderPL/AssetBoard/commit/4fa9fd2f2c91b2b66a24f90f7d40422e28981c1c))
* **backups:** take the write lock for history rows ([#400](https://github.com/LexanderPL/AssetBoard/issues/400)) ([c5f9924](https://github.com/LexanderPL/AssetBoard/commit/c5f99245fcedf9c110c7126ba03fbb3befacf069))
* **demo:** keep the first build's import upload too ([#265](https://github.com/LexanderPL/AssetBoard/issues/265)) ([5274ec4](https://github.com/LexanderPL/AssetBoard/commit/5274ec453378a34dd7b5cf493e196969ee3995bc))
* **demo:** seed renovation loan starting rate ([#510](https://github.com/LexanderPL/AssetBoard/issues/510)) ([8bd2a8a](https://github.com/LexanderPL/AssetBoard/commit/8bd2a8ad08780c62723356634a7ef61fdb8289df))
* **deps:** update dependencies with known vulnerabilities ([#146](https://github.com/LexanderPL/AssetBoard/issues/146)) ([04284ce](https://github.com/LexanderPL/AssetBoard/commit/04284ced0c47bc7e95acbf1f9274d266db1c4934))
* deterministic throttled-wait test and one-query admin users list ([#147](https://github.com/LexanderPL/AssetBoard/issues/147)) ([4fed58e](https://github.com/LexanderPL/AssetBoard/commit/4fed58e4fbebe0d80d80535be0e7e637ffa6593c))
* **fire:** define plan progress against the FIRE threshold ([#511](https://github.com/LexanderPL/AssetBoard/issues/511)) ([a670c94](https://github.com/LexanderPL/AssetBoard/commit/a670c946bcc38fd50b781af893465ac48d77ffd6))
* **fire:** distinguish partial suggestion histories ([#526](https://github.com/LexanderPL/AssetBoard/issues/526)) ([4e44645](https://github.com/LexanderPL/AssetBoard/commit/4e44645d666d1fb537b4ee09f8ad89b4e9f9dafd))
* **fire:** exclude one-off loan amounts from recurring estimates ([#514](https://github.com/LexanderPL/AssetBoard/issues/514)) ([55e4276](https://github.com/LexanderPL/AssetBoard/commit/55e42761b84fd30887f937deaa2eb0a13daa5d8b))
* **fire:** include repayments from future tranche schedules ([#571](https://github.com/LexanderPL/AssetBoard/issues/571)) ([9a1ae2a](https://github.com/LexanderPL/AssetBoard/commit/9a1ae2a3c175b5e989f3251b154ca19ec19c8c25))
* **fire:** prorate the first projection year from today ([#539](https://github.com/LexanderPL/AssetBoard/issues/539)) ([b34438e](https://github.com/LexanderPL/AssetBoard/commit/b34438efc53cc0e9518150e51d5567ac5d1738f6))
* **fire:** separate fixed loan payments from inflation ([#528](https://github.com/LexanderPL/AssetBoard/issues/528)) ([948ca68](https://github.com/LexanderPL/AssetBoard/commit/948ca685ac636339ad4e6778e6940b999bd34e2f))
* **i18n:** keep the catalog header out of the Polish UI ([#422](https://github.com/LexanderPL/AssetBoard/issues/422)) ([9649144](https://github.com/LexanderPL/AssetBoard/commit/964914468c3dc73eb64291522222e392c9c1ab55))
* **income:** open the taxes settings in a new window ([#301](https://github.com/LexanderPL/AssetBoard/issues/301)) ([ac296be](https://github.com/LexanderPL/AssetBoard/commit/ac296be282cfae9a9bfa28352ec4514d3ee5bb91))
* **investments:** flag unavailable dated holding history ([#515](https://github.com/LexanderPL/AssetBoard/issues/515)) ([e978e8f](https://github.com/LexanderPL/AssetBoard/commit/e978e8fed8645f58d09929fbf4bc08b981850d6b))
* **investments:** handle cancelling cash flows and undefined XIRR ([#523](https://github.com/LexanderPL/AssetBoard/issues/523)) ([d01787b](https://github.com/LexanderPL/AssetBoard/commit/d01787b5c9887af69c5c89ad6a7eef23aa1ae2a7))
* **investments:** include January 1 activity in YTD performance ([#521](https://github.com/LexanderPL/AssetBoard/issues/521)) ([f9c2e5c](https://github.com/LexanderPL/AssetBoard/commit/f9c2e5c52d3686cef89ae9db0a0a397b4d30643a))
* **investments:** instrument form, FX error and average-cost display ([#243](https://github.com/LexanderPL/AssetBoard/issues/243)) ([e032393](https://github.com/LexanderPL/AssetBoard/commit/e0323939c3fa23439bd3d3821cb3dd3ec42804f7))
* **investments:** move the instrument transaction form into a dialog ([#464](https://github.com/LexanderPL/AssetBoard/issues/464)) ([41d0e27](https://github.com/LexanderPL/AssetBoard/commit/41d0e2787ad6d00d99a0af034909d1472e153c00))
* **investments:** remove the &lt;Macro 'error'&gt; page banner ([#237](https://github.com/LexanderPL/AssetBoard/issues/237)) ([a8f3166](https://github.com/LexanderPL/AssetBoard/commit/a8f3166fd4ea3333a6e9ea6a4bffdf082d4c80ad))
* **investments:** round displayed prices to the quote currency ([#325](https://github.com/LexanderPL/AssetBoard/issues/325)) ([12df38e](https://github.com/LexanderPL/AssetBoard/commit/12df38ed56e7dba430b716ad1d5392c05d65e8ad))
* **loans:** ask for high-rate confirmation only when needed ([#311](https://github.com/LexanderPL/AssetBoard/issues/311)) ([5edf128](https://github.com/LexanderPL/AssetBoard/commit/5edf1281282227fcd63bfc019b7b0366d831291b))
* **loans:** compare a property archive with the requested date ([#431](https://github.com/LexanderPL/AssetBoard/issues/431)) ([7cb9be7](https://github.com/LexanderPL/AssetBoard/commit/7cb9be70d341cc9c933f9c27edb019db1921b28f))
* **loans:** complete the installment-plan lifecycle ([#427](https://github.com/LexanderPL/AssetBoard/issues/427)) ([4147e1a](https://github.com/LexanderPL/AssetBoard/commit/4147e1a046d9f2618d5d862e43479c600f6133ca))
* **loans:** correct tranche balances, conversion and UI after review (F7.10) ([#332](https://github.com/LexanderPL/AssetBoard/issues/332)) ([b6a8077](https://github.com/LexanderPL/AssetBoard/commit/b6a807727d7151b9cf902cf8db75ee64d75478e7))
* **loans:** distinguish lifetime totals from checkpoint-forward estimates ([#522](https://github.com/LexanderPL/AssetBoard/issues/522)) ([a6800b0](https://github.com/LexanderPL/AssetBoard/commit/a6800b0791ca7cd25e528fcb2b692e34a89efb64))
* **loans:** hide the unused cost amount field and align the dates ([#308](https://github.com/LexanderPL/AssetBoard/issues/308)) ([e58d6fc](https://github.com/LexanderPL/AssetBoard/commit/e58d6fca208ffaf71061d8b7eeb0c1d2bf2ee8b6))
* **loans:** keep later checkpoints from breaking the schedule ([#426](https://github.com/LexanderPL/AssetBoard/issues/426)) ([2f9588f](https://github.com/LexanderPL/AssetBoard/commit/2f9588fead6b699c0a1d3e316e4448da26fd98a1))
* **loans:** make optional loan costs opt-in in the wizard ([#529](https://github.com/LexanderPL/AssetBoard/issues/529)) ([67e69d6](https://github.com/LexanderPL/AssetBoard/commit/67e69d685c565d2c83ec3d88f5c892ee09c8ce3f))
* **loans:** mark field errors on the remaining loan forms ([#307](https://github.com/LexanderPL/AssetBoard/issues/307)) ([029cbb6](https://github.com/LexanderPL/AssetBoard/commit/029cbb615b0c0c9bfc5afca6721404b2e2fa1705))
* **loans:** move the initial fixed rate with the loan start ([#550](https://github.com/LexanderPL/AssetBoard/issues/550)) ([3059590](https://github.com/LexanderPL/AssetBoard/commit/3059590eb4b54ac3edfcb4805f32dd28d082a113))
* **loans:** preserve repayment state at matching checkpoints ([#516](https://github.com/LexanderPL/AssetBoard/issues/516)) ([28db623](https://github.com/LexanderPL/AssetBoard/commit/28db62333e5a087b3df335526392094a89e0d387))
* **loans:** reconcile planned and recorded overpayments ([#507](https://github.com/LexanderPL/AssetBoard/issues/507)) ([7f6150b](https://github.com/LexanderPL/AssetBoard/commit/7f6150bb7d13cf4776e00ffd1db1b59e29c95993))
* **loans:** remove the schedule CSV download ([#552](https://github.com/LexanderPL/AssetBoard/issues/552)) ([cc16522](https://github.com/LexanderPL/AssetBoard/commit/cc16522e02d1f20a8c3cf8d204f94f6788386351))
* **loans:** separate the schedule page and restore the global tabs ([#310](https://github.com/LexanderPL/AssetBoard/issues/310)) ([e702fc5](https://github.com/LexanderPL/AssetBoard/commit/e702fc5a3320a8122f70fb6512d3b529d3fb9c3e))
* **loans:** support fixed and variable Actual/365 installments ([#540](https://github.com/LexanderPL/AssetBoard/issues/540)) ([cd43459](https://github.com/LexanderPL/AssetBoard/commit/cd43459a212c4aa673681616da4e2172168d8656))
* **loans:** tab spacing and target-total edit validation ([#297](https://github.com/LexanderPL/AssetBoard/issues/297)) ([f0496ce](https://github.com/LexanderPL/AssetBoard/commit/f0496ce70fef4e942df00d483680a507f6be9d8b))
* **networth:** clarify bulk-add category matching ([#428](https://github.com/LexanderPL/AssetBoard/issues/428)) ([770b6ef](https://github.com/LexanderPL/AssetBoard/commit/770b6efb693d99e87927fc530752165cda80738e))
* **networth:** let backfill rebuild automatic snapshots ([#218](https://github.com/LexanderPL/AssetBoard/issues/218)) ([00f5d9a](https://github.com/LexanderPL/AssetBoard/commit/00f5d9afdcf8e7658f8c79406355656b92377489))
* **performance:** stop missing chart points from dipping to zero ([#267](https://github.com/LexanderPL/AssetBoard/issues/267)) ([4d457f8](https://github.com/LexanderPL/AssetBoard/commit/4d457f8f5540f91353a2b8a65daa6bc2d91c91ce))
* pre-release polish ("no plan" bars, translated tax payments, prerelease installs, *_FILE secrets) ([#156](https://github.com/LexanderPL/AssetBoard/issues/156)) ([6c99491](https://github.com/LexanderPL/AssetBoard/commit/6c994919a9edf4ec281f7fbc6a4bfc11103e4f2c))
* **recurring:** guard closed months and inactive skips ([#434](https://github.com/LexanderPL/AssetBoard/issues/434)) ([d381866](https://github.com/LexanderPL/AssetBoard/commit/d3818662be5ad49003de5fa17116a3fcae4138e1))
* **recurring:** refuse future payment dates on mark paid ([#249](https://github.com/LexanderPL/AssetBoard/issues/249)) ([665ee05](https://github.com/LexanderPL/AssetBoard/commit/665ee052df7bcd0c977cfaa8b90af88ef29a650b))
* **recurring:** return a posted occurrence to pending when its transaction is deleted ([#148](https://github.com/LexanderPL/AssetBoard/issues/148)) ([b2c4885](https://github.com/LexanderPL/AssetBoard/commit/b2c488527f0dee70f5c27667bfa17e7c2080c19e))
* **release:** ignore additive columns in the upgrade check ([#478](https://github.com/LexanderPL/AssetBoard/issues/478)) ([82fbe4d](https://github.com/LexanderPL/AssetBoard/commit/82fbe4d52f967739de04ff0b586bc74de813ad09))
* **release:** rehearse the exact candidate before publishing ([#568](https://github.com/LexanderPL/AssetBoard/issues/568)) ([9b36e55](https://github.com/LexanderPL/AssetBoard/commit/9b36e552b467a4aca349253e6595ecffa05a93b4))
* **release:** stop duplicating the latest image tag ([#403](https://github.com/LexanderPL/AssetBoard/issues/403)) ([803dbea](https://github.com/LexanderPL/AssetBoard/commit/803dbea6d874fe9e94091b494fb35a742c4e106c))
* **reports:** close the filter follow-ups from [#459](https://github.com/LexanderPL/AssetBoard/issues/459) ([#462](https://github.com/LexanderPL/AssetBoard/issues/462)) ([d05b1e2](https://github.com/LexanderPL/AssetBoard/commit/d05b1e2e00f6b6ab9ff87185aa753593b2902c8d))
* **reports:** make the page readable on a phone and honest when empty ([#442](https://github.com/LexanderPL/AssetBoard/issues/442)) ([db434f1](https://github.com/LexanderPL/AssetBoard/commit/db434f17a0c52533ec745ba4caf1f12001ace903))
* **restore:** use the archive currency and clear empty-state rows ([#424](https://github.com/LexanderPL/AssetBoard/issues/424)) ([63b8057](https://github.com/LexanderPL/AssetBoard/commit/63b8057c76b7fa5924905ef0d34260e162b44bbb))
* **screenshots:** restore documented capture generator ([#518](https://github.com/LexanderPL/AssetBoard/issues/518)) ([902fb49](https://github.com/LexanderPL/AssetBoard/commit/902fb49011b69a37f0c8e2c551570caff64fdd00))
* **sidebar:** put Reports last in the default order ([#457](https://github.com/LexanderPL/AssetBoard/issues/457)) ([851a9a6](https://github.com/LexanderPL/AssetBoard/commit/851a9a68fc72507ebdd7b552a9b2b55eb924ce19))
* **summary:** clarify savings withdrawals in cash-flow summaries ([#520](https://github.com/LexanderPL/AssetBoard/issues/520)) ([da75836](https://github.com/LexanderPL/AssetBoard/commit/da758367e29205befcb78821e1cee6099a06996c))
* **transactions:** a future date is a plan on every path ([#164](https://github.com/LexanderPL/AssetBoard/issues/164)) ([#222](https://github.com/LexanderPL/AssetBoard/issues/222)) ([b584dfc](https://github.com/LexanderPL/AssetBoard/commit/b584dfc9ab6cbe14ce47a885cf5691eb66dcd767))
* **transactions:** refine the future-date refusal wording and coverage ([#226](https://github.com/LexanderPL/AssetBoard/issues/226)) ([493ff6d](https://github.com/LexanderPL/AssetBoard/commit/493ff6d484ba9a99fcb93c45121e7ef1f24d2d79))
* **ui:** align the FIRE progress bar segments ([#547](https://github.com/LexanderPL/AssetBoard/issues/547)) ([bfe5f6b](https://github.com/LexanderPL/AssetBoard/commit/bfe5f6b99bf8b68f65441558a6c44dcf8f3aa527))
* **ui:** apply the approved visual style across the app ([#545](https://github.com/LexanderPL/AssetBoard/issues/545)) ([5ba22fa](https://github.com/LexanderPL/AssetBoard/commit/5ba22fa6dae0ff2be7a5c3652b15b349c15b65a1))
* **ui:** fix chart labels, demo consistency and long tables ([#439](https://github.com/LexanderPL/AssetBoard/issues/439)) ([0bc7554](https://github.com/LexanderPL/AssetBoard/commit/0bc7554132a323d81116701e772ed477788099bf))
* **ui:** frame portfolio tables like transactions ([#430](https://github.com/LexanderPL/AssetBoard/issues/430)) ([1b0c92d](https://github.com/LexanderPL/AssetBoard/commit/1b0c92dd29861ca4b7cd7134485afca4145f23b1))
* **ui:** make the core pages work on a phone ([#440](https://github.com/LexanderPL/AssetBoard/issues/440)) ([f91e50e](https://github.com/LexanderPL/AssetBoard/commit/f91e50e185589fd4f29881605f4ec722518389e2))
* **ui:** refine page actions, filters and entry-row order ([#286](https://github.com/LexanderPL/AssetBoard/issues/286)) ([4f02d35](https://github.com/LexanderPL/AssetBoard/commit/4f02d353b4b145290086cf7a82dffc1af976302a))
* **ui:** settle HTMX swaps at once so new rows are wired and focused before input ([#119](https://github.com/LexanderPL/AssetBoard/issues/119)) ([8c59902](https://github.com/LexanderPL/AssetBoard/commit/8c59902418eebb901de9c52f08475055ac311eeb))
* **ui:** simplify the net-worth add form and conditional fields ([#433](https://github.com/LexanderPL/AssetBoard/issues/433)) ([9cd6bdb](https://github.com/LexanderPL/AssetBoard/commit/9cd6bdbfe467aab97ab2979e5c7e2089670cf9db))
* **ui:** soften workspace accents and separate chart colors ([#549](https://github.com/LexanderPL/AssetBoard/issues/549)) ([9940f30](https://github.com/LexanderPL/AssetBoard/commit/9940f30e76c684ac027d971478449d3b52151c3a))
* **ui:** use one max-w-4xl frame for user-menu pages ([#458](https://github.com/LexanderPL/AssetBoard/issues/458)) ([7f31cd4](https://github.com/LexanderPL/AssetBoard/commit/7f31cd49dc3c807dc882107275b4607e410eb32c))
* **web:** full workspace sidebar on every signed-in page, sticky on desktop ([#131](https://github.com/LexanderPL/AssetBoard/issues/131)) ([963f0c1](https://github.com/LexanderPL/AssetBoard/commit/963f0c16ab800b674e3888f82ed2f53d4500cead))
* **web:** send no Referer on subresources of pages that can carry an invitation token ([10a844d](https://github.com/LexanderPL/AssetBoard/commit/10a844dd744111d68253942916dd2d4e227ab04f))


### Performance Improvements

* bound Home widget and Phase B report reads, tighten benchmarks (F11.12) ([#436](https://github.com/LexanderPL/AssetBoard/issues/436)) ([7ef3f2c](https://github.com/LexanderPL/AssetBoard/commit/7ef3f2c97c51c2571169269e035e1c1d9918d45c))
* **loans:** keep mixed-rate schedules linear ([#315](https://github.com/LexanderPL/AssetBoard/issues/315)) ([50f9705](https://github.com/LexanderPL/AssetBoard/commit/50f9705f42ba0e07608b745210aa5c5c2ab2e910))


### Documentation

* add repeatable recovery drill ([#519](https://github.com/LexanderPL/AssetBoard/issues/519)) ([2958126](https://github.com/LexanderPL/AssetBoard/commit/295812624d1a1f41434808c1d955d20498ca3a3a))
* Add specs ([956dd24](https://github.com/LexanderPL/AssetBoard/commit/956dd24420046207c00488b0b5d029b2679eee71))
* add the 0.1.0 to 0.2.0 upgrade guide ([#102](https://github.com/LexanderPL/AssetBoard/issues/102)) ([13353f9](https://github.com/LexanderPL/AssetBoard/commit/13353f9bcaf43a95dd74e35e6e925bf20fe43ac5))
* add the M11 audit hardening plan ([#420](https://github.com/LexanderPL/AssetBoard/issues/420)) ([33c1267](https://github.com/LexanderPL/AssetBoard/commit/33c1267cc0e7fd5ff11a7f72658b82fc62fc50e7))
* add verification and release maintenance guide ([#517](https://github.com/LexanderPL/AssetBoard/issues/517)) ([36ff646](https://github.com/LexanderPL/AssetBoard/commit/36ff646ca378a02ecd41e5aa93302cc330d0bf52))
* **adr:** approve price and FX providers (F6.3 step 0) ([#220](https://github.com/LexanderPL/AssetBoard/issues/220)) ([e47574b](https://github.com/LexanderPL/AssetBoard/commit/e47574b8218f2e63a4642cae71411e1371f94f9d))
* **adr:** mark accepted decisions whose features shipped ([#225](https://github.com/LexanderPL/AssetBoard/issues/225)) ([c4e7d53](https://github.com/LexanderPL/AssetBoard/commit/c4e7d537d18f2465f399707c19dd13cbfcf214a2))
* archive format reference and import and export guide (F4.5) ([#206](https://github.com/LexanderPL/AssetBoard/issues/206)) ([4d98f4b](https://github.com/LexanderPL/AssetBoard/commit/4d98f4b85aca6a1f1fad14c49f8333ad18be5196))
* describe AssetBoard as a public beta ([#551](https://github.com/LexanderPL/AssetBoard/issues/551)) ([644767c](https://github.com/LexanderPL/AssetBoard/commit/644767c43fbee0f5500afd89f2654e725c47ffc6))
* **fire:** explain first-year horizon timing ([#536](https://github.com/LexanderPL/AssetBoard/issues/536)) ([2303146](https://github.com/LexanderPL/AssetBoard/commit/2303146e533158b8576f39a2e392c2806dbee789))
* **fire:** specify the FIRE planner v2 rework ([#335](https://github.com/LexanderPL/AssetBoard/issues/335)) ([c366c31](https://github.com/LexanderPL/AssetBoard/commit/c366c314f70b709e2467b67811f7c376f92317bb))
* **loans:** explain Actual/365 annuity allocation ([#537](https://github.com/LexanderPL/AssetBoard/issues/537)) ([34caa29](https://github.com/LexanderPL/AssetBoard/commit/34caa294a4a943a9dc5239be44bc61b3d98ac3ba))
* plan the UI improvements ([#438](https://github.com/LexanderPL/AssetBoard/issues/438)) ([6b97147](https://github.com/LexanderPL/AssetBoard/commit/6b971473e816751da632a2b0702bb6653caf7516))
* reconcile release docs with the 2026-11-20 audit (F11.13) ([#435](https://github.com/LexanderPL/AssetBoard/issues/435)) ([2db5f8a](https://github.com/LexanderPL/AssetBoard/commit/2db5f8a740138fc3bbb3513a37f7579761efa359))
* record the shipped UI improvement plan ([#454](https://github.com/LexanderPL/AssetBoard/issues/454)) ([e15aafe](https://github.com/LexanderPL/AssetBoard/commit/e15aafe8d99ebcd228eeaeff291cc460e1e14cea))
* record the stable 1.0.0 release ([#555](https://github.com/LexanderPL/AssetBoard/issues/555)) ([1f5302b](https://github.com/LexanderPL/AssetBoard/commit/1f5302b6127566cf94d1407156c35825d269485e))
* refine F0.6 governance and deployment documentation ([ef1336e](https://github.com/LexanderPL/AssetBoard/commit/ef1336e8a48466dd81860bd9e3530600cba09d26))
* refresh pre-alpha intro and release instructions ([#512](https://github.com/LexanderPL/AssetBoard/issues/512)) ([fc26212](https://github.com/LexanderPL/AssetBoard/commit/fc2621207952d603f7d9bc8f215b28e9bd352c3b))
* **security:** review account protection defaults for public self-hosting ([#524](https://github.com/LexanderPL/AssetBoard/issues/524)) ([df90da7](https://github.com/LexanderPL/AssetBoard/commit/df90da7bb05c3811be33c44dd5c9c5414ae3c4c1))
* **spec:** F6.2a base-currency settlement and bulk add of transactions ([#241](https://github.com/LexanderPL/AssetBoard/issues/241)) ([c97ec7b](https://github.com/LexanderPL/AssetBoard/commit/c97ec7be0cfd27a27839903a6523dc6be807592f))
* **spec:** F9.11 demo data builder and demo mode before M7 ([#256](https://github.com/LexanderPL/AssetBoard/issues/256)) ([86817d4](https://github.com/LexanderPL/AssetBoard/commit/86817d4935cf8f6fbc0d518756755325303a87aa))
* **spec:** move property to net worth (F5.7) and adjust M6/M7 ([#245](https://github.com/LexanderPL/AssetBoard/issues/245)) ([f8a7227](https://github.com/LexanderPL/AssetBoard/commit/f8a722740e9de57096aed244233899eea97d6c1a))
* **specs:** add F5.6 estimated values between entries for backfill ([#215](https://github.com/LexanderPL/AssetBoard/issues/215)) ([1699491](https://github.com/LexanderPL/AssetBoard/commit/16994914849ee8327a3f2716cc15081652273d95))
* **specs:** add F6.11 risk tiers and target allocation ([#132](https://github.com/LexanderPL/AssetBoard/issues/132)) ([c84eeb6](https://github.com/LexanderPL/AssetBoard/commit/c84eeb6bc622f3fcacf2468cf5ef8fadc28c548b))
* **specs:** add F9.9 phone layout pass and F9.10 installable web app (pre-1.0) ([#199](https://github.com/LexanderPL/AssetBoard/issues/199)) ([b8d7a77](https://github.com/LexanderPL/AssetBoard/commit/b8d7a77e749a23761739e4307877915c52bb2abf))
* **specs:** make the F9.1 Home page configurable with widgets (pre-1.0) ([#205](https://github.com/LexanderPL/AssetBoard/issues/205)) ([3fb431b](https://github.com/LexanderPL/AssetBoard/commit/3fb431be01a0e34db2444e030b24f07e111b4ce1))
* **specs:** move F1.6 TOTP to the post-1.0 backlog ([a06b74b](https://github.com/LexanderPL/AssetBoard/commit/a06b74bc5b41d22309bb7fe85003f5356b4362ac))
* **specs:** navigation restructure (F2.7), Reports milestone (M10) and demo account ([#145](https://github.com/LexanderPL/AssetBoard/issues/145)) ([9cbd724](https://github.com/LexanderPL/AssetBoard/commit/9cbd7246feab30b08f8917258503c7cb38abcdb7))
* **specs:** replace the Excel importer with a workspace archive for export, import and restore (M4) ([#120](https://github.com/LexanderPL/AssetBoard/issues/120)) ([e4cbebe](https://github.com/LexanderPL/AssetBoard/commit/e4cbebe2ba2ea8b0ea93c31318a531450cc0692e))
* write up the post-1.0 backlog and reword the published-image intro ([#105](https://github.com/LexanderPL/AssetBoard/issues/105)) ([d7413f4](https://github.com/LexanderPL/AssetBoard/commit/d7413f440022f4f43a4ff123a5465662dd8d1c07))


### Miscellaneous Chores

* prepare the 1.0.0 release ([1cc762f](https://github.com/LexanderPL/AssetBoard/commit/1cc762fe65c1e8433d5d4ca9e7bd1ba80db4c208))


### Tests

* **auth:** freeze clocks for exact Retry-After assertions ([#276](https://github.com/LexanderPL/AssetBoard/issues/276)) ([a3f3526](https://github.com/LexanderPL/AssetBoard/commit/a3f35263f7107f0a7c07f176ad430fe6dc7f646a))

## [1.2.0](https://github.com/LexanderPL/AssetBoard/compare/v1.1.1...v1.2.0) (2027-01-01)


### Features

* **notifications:** deliver workspace reminders and price alerts by email ([#579](https://github.com/LexanderPL/AssetBoard/issues/579)) ([4d963b7](https://github.com/LexanderPL/AssetBoard/commit/4d963b7b1f920c3dbe64a23f4bb9b8b2bcebb8f0))
* **ui:** reorganize the account menu ([#577](https://github.com/LexanderPL/AssetBoard/issues/577)) ([925c94e](https://github.com/LexanderPL/AssetBoard/commit/925c94e979562bbea53f3edef90989e51dbf2d28))

## [1.1.1](https://github.com/LexanderPL/AssetBoard/compare/v1.1.0...v1.1.1) (2026-12-25)


### Bug Fixes

* **fire:** include repayments from future tranche schedules ([#571](https://github.com/LexanderPL/AssetBoard/issues/571)) ([9a1ae2a](https://github.com/LexanderPL/AssetBoard/commit/9a1ae2a3c175b5e989f3251b154ca19ec19c8c25))

## [1.1.0](https://github.com/LexanderPL/AssetBoard/compare/v1.0.0...v1.1.0) (2026-12-24)


### Features

* **admin:** reset account passwords from the Users page ([#563](https://github.com/LexanderPL/AssetBoard/issues/563)) ([41033b3](https://github.com/LexanderPL/AssetBoard/commit/41033b31b4a46cf4cc9ab0bc1afaf3fa0fc3d2df))
* **api:** add workspace-scoped REST API v1 ([b434ef9](https://github.com/LexanderPL/AssetBoard/commit/b434ef97d46d470c65693914896fec313a704222)), refs [#80](https://github.com/LexanderPL/AssetBoard/issues/80)
* **ledger:** add an explicit plan or record choice ([#562](https://github.com/LexanderPL/AssetBoard/issues/562)) ([bdcdac7](https://github.com/LexanderPL/AssetBoard/commit/bdcdac7686a71ca8b77961502fb6b2ffdcf7d4a2))
* **workspaces:** add ownership transfer and self-service departure ([444453b](https://github.com/LexanderPL/AssetBoard/commit/444453b062fcf4ca5b5196ce2199f49fff2fdb19)), refs [#557](https://github.com/LexanderPL/AssetBoard/issues/557)


### Bug Fixes

* **release:** rehearse the exact candidate before publishing ([#568](https://github.com/LexanderPL/AssetBoard/issues/568)) ([9b36e55](https://github.com/LexanderPL/AssetBoard/commit/9b36e552b467a4aca349253e6595ecffa05a93b4))


### Documentation

* record the stable 1.0.0 release ([#555](https://github.com/LexanderPL/AssetBoard/issues/555)) ([1f5302b](https://github.com/LexanderPL/AssetBoard/commit/1f5302b6127566cf94d1407156c35825d269485e))

## [1.0.0](https://github.com/LexanderPL/AssetBoard/compare/v0.9.4...v1.0.0) (2026-12-24)


### Miscellaneous Chores

* prepare the 1.0.0 release ([1cc762f](https://github.com/LexanderPL/AssetBoard/commit/1cc762fe65c1e8433d5d4ca9e7bd1ba80db4c208))

## [0.9.4](https://github.com/LexanderPL/AssetBoard/compare/v0.9.3...v0.9.4) (2026-12-23)


### Bug Fixes

* **loans:** move the initial fixed rate with the loan start ([#550](https://github.com/LexanderPL/AssetBoard/issues/550)) ([3059590](https://github.com/LexanderPL/AssetBoard/commit/3059590eb4b54ac3edfcb4805f32dd28d082a113))
* **loans:** remove the schedule CSV download ([#552](https://github.com/LexanderPL/AssetBoard/issues/552)) ([cc16522](https://github.com/LexanderPL/AssetBoard/commit/cc16522e02d1f20a8c3cf8d204f94f6788386351))
* **ui:** align the FIRE progress bar segments ([#547](https://github.com/LexanderPL/AssetBoard/issues/547)) ([bfe5f6b](https://github.com/LexanderPL/AssetBoard/commit/bfe5f6b99bf8b68f65441558a6c44dcf8f3aa527))
* **ui:** soften workspace accents and separate chart colors ([#549](https://github.com/LexanderPL/AssetBoard/issues/549)) ([9940f30](https://github.com/LexanderPL/AssetBoard/commit/9940f30e76c684ac027d971478449d3b52151c3a))


### Documentation

* describe AssetBoard as a public beta ([#551](https://github.com/LexanderPL/AssetBoard/issues/551)) ([644767c](https://github.com/LexanderPL/AssetBoard/commit/644767c43fbee0f5500afd89f2654e725c47ffc6))

## [0.9.3](https://github.com/LexanderPL/AssetBoard/compare/v0.9.2...v0.9.3) (2026-12-21)


### Bug Fixes

* **ui:** apply the approved visual style across the app ([#545](https://github.com/LexanderPL/AssetBoard/issues/545)) ([5ba22fa](https://github.com/LexanderPL/AssetBoard/commit/5ba22fa6dae0ff2be7a5c3652b15b349c15b65a1))

## [0.9.2](https://github.com/LexanderPL/AssetBoard/compare/v0.9.1...v0.9.2) (2026-12-21)


### Features

* **ui:** refresh Home and Transactions visual style ([#535](https://github.com/LexanderPL/AssetBoard/issues/535)) ([249dd01](https://github.com/LexanderPL/AssetBoard/commit/249dd012b8e085a4c5e5ce817dcaf5d566ef2e8a))
* **workspaces:** add customizable accent colors ([#543](https://github.com/LexanderPL/AssetBoard/issues/543)) ([9b881e4](https://github.com/LexanderPL/AssetBoard/commit/9b881e4b76efbbcf0956ed6626a8326b905dc3d0))


### Bug Fixes

* **fire:** prorate the first projection year from today ([#539](https://github.com/LexanderPL/AssetBoard/issues/539)) ([b34438e](https://github.com/LexanderPL/AssetBoard/commit/b34438efc53cc0e9518150e51d5567ac5d1738f6))
* **loans:** support fixed and variable Actual/365 installments ([#540](https://github.com/LexanderPL/AssetBoard/issues/540)) ([cd43459](https://github.com/LexanderPL/AssetBoard/commit/cd43459a212c4aa673681616da4e2172168d8656))

## [0.9.1](https://github.com/LexanderPL/AssetBoard/compare/v0.9.0...v0.9.1) (2026-12-19)


### Documentation

* **fire:** explain first-year horizon timing ([#536](https://github.com/LexanderPL/AssetBoard/issues/536)) ([2303146](https://github.com/LexanderPL/AssetBoard/commit/2303146e533158b8576f39a2e392c2806dbee789))
* **loans:** explain Actual/365 annuity allocation ([#537](https://github.com/LexanderPL/AssetBoard/issues/537)) ([34caa29](https://github.com/LexanderPL/AssetBoard/commit/34caa294a4a943a9dc5239be44bc61b3d98ac3ba))

## [0.9.0](https://github.com/LexanderPL/AssetBoard/compare/v0.8.11...v0.9.0) (2026-12-19)


### Features

* **investments:** simplify instrument allocation and pricing form ([#527](https://github.com/LexanderPL/AssetBoard/issues/527)) ([431578c](https://github.com/LexanderPL/AssetBoard/commit/431578c26870595ddd9b461f4c008b980ff30780))
* **transactions:** keep row actions and context visible on phones ([#530](https://github.com/LexanderPL/AssetBoard/issues/530)) ([6e6e60f](https://github.com/LexanderPL/AssetBoard/commit/6e6e60f4d46f196922dd7e5821d95d225a6e36b7))


### Bug Fixes

* **demo:** seed renovation loan starting rate ([#510](https://github.com/LexanderPL/AssetBoard/issues/510)) ([8bd2a8a](https://github.com/LexanderPL/AssetBoard/commit/8bd2a8ad08780c62723356634a7ef61fdb8289df))
* **fire:** define plan progress against the FIRE threshold ([#511](https://github.com/LexanderPL/AssetBoard/issues/511)) ([a670c94](https://github.com/LexanderPL/AssetBoard/commit/a670c946bcc38fd50b781af893465ac48d77ffd6))
* **fire:** distinguish partial suggestion histories ([#526](https://github.com/LexanderPL/AssetBoard/issues/526)) ([4e44645](https://github.com/LexanderPL/AssetBoard/commit/4e44645d666d1fb537b4ee09f8ad89b4e9f9dafd))
* **fire:** exclude one-off loan amounts from recurring estimates ([#514](https://github.com/LexanderPL/AssetBoard/issues/514)) ([55e4276](https://github.com/LexanderPL/AssetBoard/commit/55e42761b84fd30887f937deaa2eb0a13daa5d8b))
* **fire:** separate fixed loan payments from inflation ([#528](https://github.com/LexanderPL/AssetBoard/issues/528)) ([948ca68](https://github.com/LexanderPL/AssetBoard/commit/948ca685ac636339ad4e6778e6940b999bd34e2f))
* **investments:** flag unavailable dated holding history ([#515](https://github.com/LexanderPL/AssetBoard/issues/515)) ([e978e8f](https://github.com/LexanderPL/AssetBoard/commit/e978e8fed8645f58d09929fbf4bc08b981850d6b))
* **investments:** handle cancelling cash flows and undefined XIRR ([#523](https://github.com/LexanderPL/AssetBoard/issues/523)) ([d01787b](https://github.com/LexanderPL/AssetBoard/commit/d01787b5c9887af69c5c89ad6a7eef23aa1ae2a7))
* **investments:** include January 1 activity in YTD performance ([#521](https://github.com/LexanderPL/AssetBoard/issues/521)) ([f9c2e5c](https://github.com/LexanderPL/AssetBoard/commit/f9c2e5c52d3686cef89ae9db0a0a397b4d30643a))
* **loans:** distinguish lifetime totals from checkpoint-forward estimates ([#522](https://github.com/LexanderPL/AssetBoard/issues/522)) ([a6800b0](https://github.com/LexanderPL/AssetBoard/commit/a6800b0791ca7cd25e528fcb2b692e34a89efb64))
* **loans:** make optional loan costs opt-in in the wizard ([#529](https://github.com/LexanderPL/AssetBoard/issues/529)) ([67e69d6](https://github.com/LexanderPL/AssetBoard/commit/67e69d685c565d2c83ec3d88f5c892ee09c8ce3f))
* **loans:** preserve repayment state at matching checkpoints ([#516](https://github.com/LexanderPL/AssetBoard/issues/516)) ([28db623](https://github.com/LexanderPL/AssetBoard/commit/28db62333e5a087b3df335526392094a89e0d387))
* **loans:** reconcile planned and recorded overpayments ([#507](https://github.com/LexanderPL/AssetBoard/issues/507)) ([7f6150b](https://github.com/LexanderPL/AssetBoard/commit/7f6150bb7d13cf4776e00ffd1db1b59e29c95993))
* **screenshots:** restore documented capture generator ([#518](https://github.com/LexanderPL/AssetBoard/issues/518)) ([902fb49](https://github.com/LexanderPL/AssetBoard/commit/902fb49011b69a37f0c8e2c551570caff64fdd00))
* **summary:** clarify savings withdrawals in cash-flow summaries ([#520](https://github.com/LexanderPL/AssetBoard/issues/520)) ([da75836](https://github.com/LexanderPL/AssetBoard/commit/da758367e29205befcb78821e1cee6099a06996c))


### Documentation

* add repeatable recovery drill ([#519](https://github.com/LexanderPL/AssetBoard/issues/519)) ([2958126](https://github.com/LexanderPL/AssetBoard/commit/295812624d1a1f41434808c1d955d20498ca3a3a))
* add verification and release maintenance guide ([#517](https://github.com/LexanderPL/AssetBoard/issues/517)) ([36ff646](https://github.com/LexanderPL/AssetBoard/commit/36ff646ca378a02ecd41e5aa93302cc330d0bf52))
* refresh pre-alpha intro and release instructions ([#512](https://github.com/LexanderPL/AssetBoard/issues/512)) ([fc26212](https://github.com/LexanderPL/AssetBoard/commit/fc2621207952d603f7d9bc8f215b28e9bd352c3b))
* **security:** review account protection defaults for public self-hosting ([#524](https://github.com/LexanderPL/AssetBoard/issues/524)) ([df90da7](https://github.com/LexanderPL/AssetBoard/commit/df90da7bb05c3811be33c44dd5c9c5414ae3c4c1))

## [0.8.11](https://github.com/LexanderPL/AssetBoard/compare/v0.8.10...v0.8.11) (2026-12-06)


### Bug Fixes

* **release:** ignore additive columns in the upgrade check ([#478](https://github.com/LexanderPL/AssetBoard/issues/478)) ([82fbe4d](https://github.com/LexanderPL/AssetBoard/commit/82fbe4d52f967739de04ff0b586bc74de813ad09))

## [0.8.10](https://github.com/LexanderPL/AssetBoard/compare/v0.8.9...v0.8.10) (2026-12-06)


### Features

* **income:** add work-year totals and calendar click units (F3.9) ([#475](https://github.com/LexanderPL/AssetBoard/issues/475)) ([066b886](https://github.com/LexanderPL/AssetBoard/commit/066b88602732bc8934e226b87e37604d7bc0c07a))

## [0.8.9](https://github.com/LexanderPL/AssetBoard/compare/v0.8.8...v0.8.9) (2026-11-22)


### Features

* **recurring:** show income sources and tax rules read-only ([#465](https://github.com/LexanderPL/AssetBoard/issues/465)) ([49e3ab4](https://github.com/LexanderPL/AssetBoard/commit/49e3ab40126bffe2f720723f40bbfec020bd1c6f))


### Bug Fixes

* **investments:** move the instrument transaction form into a dialog ([#464](https://github.com/LexanderPL/AssetBoard/issues/464)) ([41d0e27](https://github.com/LexanderPL/AssetBoard/commit/41d0e2787ad6d00d99a0af034909d1472e153c00))
* **reports:** close the filter follow-ups from [#459](https://github.com/LexanderPL/AssetBoard/issues/459) ([#462](https://github.com/LexanderPL/AssetBoard/issues/462)) ([d05b1e2](https://github.com/LexanderPL/AssetBoard/commit/d05b1e2e00f6b6ab9ff87185aa753593b2902c8d))

## [0.8.8](https://github.com/LexanderPL/AssetBoard/compare/v0.8.7...v0.8.8) (2026-11-21)


### Features

* **recurring:** link to income sources and income taxes ([#456](https://github.com/LexanderPL/AssetBoard/issues/456)) ([7c985aa](https://github.com/LexanderPL/AssetBoard/commit/7c985aafcd024bc1a8562c06836507ffc7884da6))
* **reports:** remember filters, wrap section nav and refine year heat ([#459](https://github.com/LexanderPL/AssetBoard/issues/459)) ([f5e443c](https://github.com/LexanderPL/AssetBoard/commit/f5e443c37a7aa82607d8d1625011f283617eadaa))
* **web:** unify successful write feedback as toasts ([#460](https://github.com/LexanderPL/AssetBoard/issues/460)) ([a36ba36](https://github.com/LexanderPL/AssetBoard/commit/a36ba36943e9416e7e5877af90736cc6cdccda06))


### Bug Fixes

* **sidebar:** put Reports last in the default order ([#457](https://github.com/LexanderPL/AssetBoard/issues/457)) ([851a9a6](https://github.com/LexanderPL/AssetBoard/commit/851a9a68fc72507ebdd7b552a9b2b55eb924ce19))
* **ui:** use one max-w-4xl frame for user-menu pages ([#458](https://github.com/LexanderPL/AssetBoard/issues/458)) ([7f31cd4](https://github.com/LexanderPL/AssetBoard/commit/7f31cd49dc3c807dc882107275b4607e410eb32c))


### Documentation

* record the shipped UI improvement plan ([#454](https://github.com/LexanderPL/AssetBoard/issues/454)) ([e15aafe](https://github.com/LexanderPL/AssetBoard/commit/e15aafe8d99ebcd228eeaeff291cc460e1e14cea))

## [0.8.7](https://github.com/LexanderPL/AssetBoard/compare/v0.8.6...v0.8.7) (2026-11-21)


### Features

* **admin:** delete deactivated users and clarify workspace members ([#451](https://github.com/LexanderPL/AssetBoard/issues/451)) ([bb5d4ec](https://github.com/LexanderPL/AssetBoard/commit/bb5d4ec5a656692207bb7e6cd14db966f471940a))
* **investments:** show the latest 10 price points and disclose older ones ([#447](https://github.com/LexanderPL/AssetBoard/issues/447)) ([ac9e3d5](https://github.com/LexanderPL/AssetBoard/commit/ac9e3d5ce04003831276455c94fe9ded1a7fad9e))
* **reports:** full-year year-over-year and planning accuracy ([#453](https://github.com/LexanderPL/AssetBoard/issues/453)) ([5448f78](https://github.com/LexanderPL/AssetBoard/commit/5448f78f7559df47bc9c3682ccaf1a168f7cd1d1))
* **reports:** polish report filters, heat scale and trend window (WP1) ([#450](https://github.com/LexanderPL/AssetBoard/issues/450)) ([37bdf6b](https://github.com/LexanderPL/AssetBoard/commit/37bdf6b6b0b2342b19befe0a25e67b340f4162bb))
* **transactions:** tint only genuinely large entries (T-1) ([#449](https://github.com/LexanderPL/AssetBoard/issues/449)) ([6c144f1](https://github.com/LexanderPL/AssetBoard/commit/6c144f1755879f1b3e3370fe7e601aa9e7bf8983))
* **ui:** unify settings widths and use Heroicons sidebar icons ([#452](https://github.com/LexanderPL/AssetBoard/issues/452)) ([55a8405](https://github.com/LexanderPL/AssetBoard/commit/55a84050394cfa5051f9eaf0a79dd2492d7854cc))
* **workspace:** country-first currency and time zone defaults ([#448](https://github.com/LexanderPL/AssetBoard/issues/448)) ([9c4e752](https://github.com/LexanderPL/AssetBoard/commit/9c4e752d0f45d31b1a8d003b54db7da6b213b2e0))


### Bug Fixes

* **reports:** make the page readable on a phone and honest when empty ([#442](https://github.com/LexanderPL/AssetBoard/issues/442)) ([db434f1](https://github.com/LexanderPL/AssetBoard/commit/db434f17a0c52533ec745ba4caf1f12001ace903))
* **ui:** fix chart labels, demo consistency and long tables ([#439](https://github.com/LexanderPL/AssetBoard/issues/439)) ([0bc7554](https://github.com/LexanderPL/AssetBoard/commit/0bc7554132a323d81116701e772ed477788099bf))
* **ui:** make the core pages work on a phone ([#440](https://github.com/LexanderPL/AssetBoard/issues/440)) ([f91e50e](https://github.com/LexanderPL/AssetBoard/commit/f91e50e185589fd4f29881605f4ec722518389e2))


### Documentation

* plan the UI improvements ([#438](https://github.com/LexanderPL/AssetBoard/issues/438)) ([6b97147](https://github.com/LexanderPL/AssetBoard/commit/6b971473e816751da632a2b0702bb6653caf7516))

## [0.8.6](https://github.com/LexanderPL/AssetBoard/compare/v0.8.5...v0.8.6) (2026-11-20)


### Features

* **home:** make month category widget totals prominent ([#429](https://github.com/LexanderPL/AssetBoard/issues/429)) ([f808d3a](https://github.com/LexanderPL/AssetBoard/commit/f808d3a2aa2f5cb34fb35dc6530c6a0d054be82a))
* **reports:** refine filters, year comparisons and period links ([#421](https://github.com/LexanderPL/AssetBoard/issues/421)) ([ed96c9a](https://github.com/LexanderPL/AssetBoard/commit/ed96c9abf770d4b160bd7eb6a4292a3132e22c21))


### Bug Fixes

* **admin:** confirm and audit backup and demo actions ([#425](https://github.com/LexanderPL/AssetBoard/issues/425)) ([20db3c6](https://github.com/LexanderPL/AssetBoard/commit/20db3c67f303638687d7bbc45a3d2812e82c6302))
* apply the small correctness findings ([#432](https://github.com/LexanderPL/AssetBoard/issues/432)) ([2f2d33f](https://github.com/LexanderPL/AssetBoard/commit/2f2d33fb09099bd6228ac7f0057812c915922cbd))
* **auth:** harden sign-in, logging, sessions, imports and config (F11.11) ([#437](https://github.com/LexanderPL/AssetBoard/issues/437)) ([d9c95d7](https://github.com/LexanderPL/AssetBoard/commit/d9c95d792a86fbd059484e24f10c154922aed960))
* **i18n:** keep the catalog header out of the Polish UI ([#422](https://github.com/LexanderPL/AssetBoard/issues/422)) ([9649144](https://github.com/LexanderPL/AssetBoard/commit/964914468c3dc73eb64291522222e392c9c1ab55))
* **loans:** compare a property archive with the requested date ([#431](https://github.com/LexanderPL/AssetBoard/issues/431)) ([7cb9be7](https://github.com/LexanderPL/AssetBoard/commit/7cb9be70d341cc9c933f9c27edb019db1921b28f))
* **loans:** complete the installment-plan lifecycle ([#427](https://github.com/LexanderPL/AssetBoard/issues/427)) ([4147e1a](https://github.com/LexanderPL/AssetBoard/commit/4147e1a046d9f2618d5d862e43479c600f6133ca))
* **loans:** keep later checkpoints from breaking the schedule ([#426](https://github.com/LexanderPL/AssetBoard/issues/426)) ([2f9588f](https://github.com/LexanderPL/AssetBoard/commit/2f9588fead6b699c0a1d3e316e4448da26fd98a1))
* **networth:** clarify bulk-add category matching ([#428](https://github.com/LexanderPL/AssetBoard/issues/428)) ([770b6ef](https://github.com/LexanderPL/AssetBoard/commit/770b6efb693d99e87927fc530752165cda80738e))
* **recurring:** guard closed months and inactive skips ([#434](https://github.com/LexanderPL/AssetBoard/issues/434)) ([d381866](https://github.com/LexanderPL/AssetBoard/commit/d3818662be5ad49003de5fa17116a3fcae4138e1))
* **release:** stop duplicating the latest image tag ([#403](https://github.com/LexanderPL/AssetBoard/issues/403)) ([803dbea](https://github.com/LexanderPL/AssetBoard/commit/803dbea6d874fe9e94091b494fb35a742c4e106c))
* **restore:** use the archive currency and clear empty-state rows ([#424](https://github.com/LexanderPL/AssetBoard/issues/424)) ([63b8057](https://github.com/LexanderPL/AssetBoard/commit/63b8057c76b7fa5924905ef0d34260e162b44bbb))
* **ui:** frame portfolio tables like transactions ([#430](https://github.com/LexanderPL/AssetBoard/issues/430)) ([1b0c92d](https://github.com/LexanderPL/AssetBoard/commit/1b0c92dd29861ca4b7cd7134485afca4145f23b1))
* **ui:** simplify the net-worth add form and conditional fields ([#433](https://github.com/LexanderPL/AssetBoard/issues/433)) ([9cd6bdb](https://github.com/LexanderPL/AssetBoard/commit/9cd6bdbfe467aab97ab2979e5c7e2089670cf9db))


### Performance Improvements

* bound Home widget and Phase B report reads, tighten benchmarks (F11.12) ([#436](https://github.com/LexanderPL/AssetBoard/issues/436)) ([7ef3f2c](https://github.com/LexanderPL/AssetBoard/commit/7ef3f2c97c51c2571169269e035e1c1d9918d45c))


### Documentation

* add the M11 audit hardening plan ([#420](https://github.com/LexanderPL/AssetBoard/issues/420)) ([33c1267](https://github.com/LexanderPL/AssetBoard/commit/33c1267cc0e7fd5ff11a7f72658b82fc62fc50e7))
* reconcile release docs with the 2026-11-20 audit (F11.13) ([#435](https://github.com/LexanderPL/AssetBoard/issues/435)) ([2db5f8a](https://github.com/LexanderPL/AssetBoard/commit/2db5f8a740138fc3bbb3513a37f7579761efa359))

## [0.8.5](https://github.com/LexanderPL/AssetBoard/compare/v0.8.4...v0.8.5) (2026-11-19)


### Features

* **reports:** add net worth and portfolio history (F10.4/F10.5) ([#402](https://github.com/LexanderPL/AssetBoard/issues/402)) ([b68cc3f](https://github.com/LexanderPL/AssetBoard/commit/b68cc3fd6d511823d27831a2127f1a0d6f971ccf))
* **ui:** bulk add dialog and equal-height paired widgets ([#398](https://github.com/LexanderPL/AssetBoard/issues/398)) ([b18f98e](https://github.com/LexanderPL/AssetBoard/commit/b18f98ee80f58d16865dc912de90edb52d8fab90))


### Bug Fixes

* **backups:** take the write lock for history rows ([#400](https://github.com/LexanderPL/AssetBoard/issues/400)) ([c5f9924](https://github.com/LexanderPL/AssetBoard/commit/c5f99245fcedf9c110c7126ba03fbb3befacf069))

## [0.8.4](https://github.com/LexanderPL/AssetBoard/compare/v0.8.3...v0.8.4) (2026-11-19)


### Features

* **docs:** complete F9.7 docs, demo data, screenshots and i18n gate ([#396](https://github.com/LexanderPL/AssetBoard/issues/396)) ([27c0b6b](https://github.com/LexanderPL/AssetBoard/commit/27c0b6b48ca5cf6a1574aaddced616290be2085b))
* **release:** prepare v1.0 release checks and checklist (F9.8) ([#395](https://github.com/LexanderPL/AssetBoard/issues/395)) ([337a009](https://github.com/LexanderPL/AssetBoard/commit/337a009289bb79631048e6f41771cc37b5d5ea26))
* **reports:** add yearly overview, trends, YoY and plan accuracy (F9.2) ([#394](https://github.com/LexanderPL/AssetBoard/issues/394)) ([4bbf58b](https://github.com/LexanderPL/AssetBoard/commit/4bbf58ba7a8943d24801d8c5358db308bcc38571))
* **reports:** expenses by category over time (F10.3) ([#392](https://github.com/LexanderPL/AssetBoard/issues/392)) ([bf55b6b](https://github.com/LexanderPL/AssetBoard/commit/bf55b6baf2aa021199420f1159ab30cf0c112b96))

## [0.8.3](https://github.com/LexanderPL/AssetBoard/compare/v0.8.2...v0.8.3) (2026-11-18)


### Features

* **dashboard:** split portfolio history and add net worth range (F9.1) ([#386](https://github.com/LexanderPL/AssetBoard/issues/386)) ([b13d91d](https://github.com/LexanderPL/AssetBoard/commit/b13d91da82266bec4e2f2087161c769906beaef2))
* **pwa:** add installable web app (F9.10) ([#389](https://github.com/LexanderPL/AssetBoard/issues/389)) ([78d9430](https://github.com/LexanderPL/AssetBoard/commit/78d9430d8feb42276e829e480e0935f4953aac51))
* **reports:** income vs expenses report (F10.1) ([#390](https://github.com/LexanderPL/AssetBoard/issues/390)) ([a2cb51f](https://github.com/LexanderPL/AssetBoard/commit/a2cb51fb0dcb62048b77d3946eab46eb290b03be))
* **reports:** savings rate per month and year (F10.2) ([#391](https://github.com/LexanderPL/AssetBoard/issues/391)) ([d26ea8d](https://github.com/LexanderPL/AssetBoard/commit/d26ea8d923ea0f39912588d972876a6c2ebeb026))
* **security:** complete F9.6 security hardening ([#388](https://github.com/LexanderPL/AssetBoard/issues/388)) ([0a410f1](https://github.com/LexanderPL/AssetBoard/commit/0a410f1d454d925b414d43abcd93be236785a1e6))

## [0.8.2](https://github.com/LexanderPL/AssetBoard/compare/v0.8.1...v0.8.2) (2026-11-17)


### Features

* **archive:** add encrypted secrets and archive completeness (F9.3) ([#382](https://github.com/LexanderPL/AssetBoard/issues/382)) ([3396af9](https://github.com/LexanderPL/AssetBoard/commit/3396af9baf1dabe2f91e9e15d0d2516796367bbc))
* **backups:** scheduled SQLite backups and restore (F9.4) ([#381](https://github.com/LexanderPL/AssetBoard/issues/381)) ([e184b9f](https://github.com/LexanderPL/AssetBoard/commit/e184b9f70057e13c07c444abcb0288d871c40c40))
* **dashboard:** polish Home widgets and Customise (F9.1) ([#383](https://github.com/LexanderPL/AssetBoard/issues/383)) ([671673b](https://github.com/LexanderPL/AssetBoard/commit/671673b65868f5f9883673f93772a8f94fad9ca5))
* **ui:** fit the summary and entry rows on a phone (F9.9) ([#384](https://github.com/LexanderPL/AssetBoard/issues/384)) ([94cb8d0](https://github.com/LexanderPL/AssetBoard/commit/94cb8d095fcae8fa6dcb8d1d400e907b54797218))

## [0.8.1](https://github.com/LexanderPL/AssetBoard/compare/v0.8.0...v0.8.1) (2026-11-17)


### Features

* **archive:** archive recurring, income, tax and work data (F3.8) ([#380](https://github.com/LexanderPL/AssetBoard/issues/380)) ([f4866db](https://github.com/LexanderPL/AssetBoard/commit/f4866db504a64fa173e6f5cabe77d48717cf5c68))
* **dashboard:** add configurable Home widgets (F9.1) ([#376](https://github.com/LexanderPL/AssetBoard/issues/376)) ([027d9db](https://github.com/LexanderPL/AssetBoard/commit/027d9dbc6648b60e51e38b1e2513ae1d7981ea15))


### Bug Fixes

* **account:** reorder the sidebar locally until Save ([#379](https://github.com/LexanderPL/AssetBoard/issues/379)) ([e603cf5](https://github.com/LexanderPL/AssetBoard/commit/e603cf5ed7100a667b9c81566be1a0396648dd79))

## [0.8.0](https://github.com/LexanderPL/AssetBoard/compare/v0.7.10...v0.8.0) (2026-11-17)


### Features

* **account:** personal sidebar customization (F9.12) ([#374](https://github.com/LexanderPL/AssetBoard/issues/374)) ([f88894d](https://github.com/LexanderPL/AssetBoard/commit/f88894df81205f3a88f7f22242f97f448f59548e))
* **fire:** add the optional horizon independence rule (F8.21) ([#375](https://github.com/LexanderPL/AssetBoard/issues/375)) ([8985f3a](https://github.com/LexanderPL/AssetBoard/commit/8985f3a65b693447d4d0e61cb65fe59ce3f17cc6))
* **ui:** align the FIRE wizard and polish portfolio tables (F8.20) ([#372](https://github.com/LexanderPL/AssetBoard/issues/372)) ([47bac94](https://github.com/LexanderPL/AssetBoard/commit/47bac94e75787107ef65c96b0f0697a0dbf94a86))

## [0.7.10](https://github.com/LexanderPL/AssetBoard/compare/v0.7.9...v0.7.10) (2026-11-16)


### Features

* **fire:** polish the FIRE display and input layout (F8.18) ([#366](https://github.com/LexanderPL/AssetBoard/issues/366)) ([d3afda7](https://github.com/LexanderPL/AssetBoard/commit/d3afda716a5427be507b92b5c3d7ce629fabcd1a))
* **fire:** use real-return coverage and exact compounding (F8.19) ([#368](https://github.com/LexanderPL/AssetBoard/issues/368)) ([9bd8a0b](https://github.com/LexanderPL/AssetBoard/commit/9bd8a0b926dd8d9e1b89f53db27b7cc83cfd7478))

## [0.7.9](https://github.com/LexanderPL/AssetBoard/compare/v0.7.8...v0.7.9) (2026-11-16)


### Features

* **fire:** add the living-plan year review (F8.16) ([#358](https://github.com/LexanderPL/AssetBoard/issues/358)) ([8a00b6b](https://github.com/LexanderPL/AssetBoard/commit/8a00b6bc21e21038039de1fa2dbdf5f19134fcf3))
* **fire:** rework the FIRE projection and editor layout (F8.17) ([#361](https://github.com/LexanderPL/AssetBoard/issues/361)) ([b0edf7c](https://github.com/LexanderPL/AssetBoard/commit/b0edf7cb35bcc65d34e237dabcbe7792efd494fc))
* **ui:** polish portfolio scope, month hints and history pagination ([#363](https://github.com/LexanderPL/AssetBoard/issues/363)) ([7acb9ea](https://github.com/LexanderPL/AssetBoard/commit/7acb9ea17b83d2820eb1dba87563e84fd6c220e5))

## [0.7.8](https://github.com/LexanderPL/AssetBoard/compare/v0.7.7...v0.7.8) (2026-11-16)


### Features

* **fire:** clean up FIRE results and the editor (F8.15) ([#354](https://github.com/LexanderPL/AssetBoard/issues/354)) ([43e4f26](https://github.com/LexanderPL/AssetBoard/commit/43e4f26a6a05b855c87267b907deef60e9310845))
* **networth:** derive net-worth history on read (F5.9) ([#356](https://github.com/LexanderPL/AssetBoard/issues/356)) ([aa51bc0](https://github.com/LexanderPL/AssetBoard/commit/aa51bc024c7ce27d10618ac08fff8e9e71c1bc6e))

## [0.7.7](https://github.com/LexanderPL/AssetBoard/compare/v0.7.6...v0.7.7) (2026-11-15)


### Features

* **fire:** polish FIRE setup and inputs (F8.14) ([#351](https://github.com/LexanderPL/AssetBoard/issues/351)) ([061ca00](https://github.com/LexanderPL/AssetBoard/commit/061ca004e540ee2e46410825a77e8900e69b413f))
* **fire:** unify adjustments and add archived history (F8.11) ([#346](https://github.com/LexanderPL/AssetBoard/issues/346)) ([cd4c1d4](https://github.com/LexanderPL/AssetBoard/commit/cd4c1d4446eb4d5aa4e95ab2676afdeba87e095f))
* **fire:** use live loan schedules in the FIRE projection (F8.12) ([#349](https://github.com/LexanderPL/AssetBoard/issues/349)) ([27ac5ac](https://github.com/LexanderPL/AssetBoard/commit/27ac5ac598707ee6e38f6e56489aed4bbac67b7b))

## [0.7.6](https://github.com/LexanderPL/AssetBoard/compare/v0.7.5...v0.7.6) (2026-11-15)


### Features

* **fire:** add the one-plan view and setup wizard (F8.9) ([#344](https://github.com/LexanderPL/AssetBoard/issues/344)) ([0212261](https://github.com/LexanderPL/AssetBoard/commit/021226109143c6d8362415b63cb4ebaf7626723f))
* **fire:** make FIRE one plan per workspace and archive 2.0 (F8.8) ([#343](https://github.com/LexanderPL/AssetBoard/issues/343)) ([9bca02b](https://github.com/LexanderPL/AssetBoard/commit/9bca02b93f2c3319f858ef79f060dfc9e74cf8eb))
* **fire:** split the FIRE plan into read-only view and editor (F8.10) ([#345](https://github.com/LexanderPL/AssetBoard/issues/345)) ([f48c97c](https://github.com/LexanderPL/AssetBoard/commit/f48c97cf081e636a29348ff73c1745e0a281c34a))


### Documentation

* **fire:** specify the FIRE planner v2 rework ([#335](https://github.com/LexanderPL/AssetBoard/issues/335)) ([c366c31](https://github.com/LexanderPL/AssetBoard/commit/c366c314f70b709e2467b67811f7c376f92317bb))

## [0.7.5](https://github.com/LexanderPL/AssetBoard/compare/v0.7.4...v0.7.5) (2026-11-14)


### Features

* **archive:** add FIRE scenarios to the workspace archive (F8.6) ([#333](https://github.com/LexanderPL/AssetBoard/issues/333)) ([4974106](https://github.com/LexanderPL/AssetBoard/commit/49741062e7cbd0efdca238b40559861d7cf78841))


### Bug Fixes

* **loans:** correct tranche balances, conversion and UI after review (F7.10) ([#332](https://github.com/LexanderPL/AssetBoard/issues/332)) ([b6a8077](https://github.com/LexanderPL/AssetBoard/commit/b6a807727d7151b9cf902cf8db75ee64d75478e7))

## [0.7.4](https://github.com/LexanderPL/AssetBoard/compare/v0.7.3...v0.7.4) (2026-11-14)


### Features

* **fire:** add scenario comparison and sensitivity (F8.5) ([#329](https://github.com/LexanderPL/AssetBoard/issues/329)) ([f5b39ed](https://github.com/LexanderPL/AssetBoard/commit/f5b39edd62cb7cd0086f86fe98f6cd3a0aaeb3a9))
* **loans:** partial transfers and the interest-only phase (F7.10) ([#331](https://github.com/LexanderPL/AssetBoard/issues/331)) ([1218974](https://github.com/LexanderPL/AssetBoard/commit/12189742bb556a90da257834ee51fe2b3c47d1ae))

## [0.7.3](https://github.com/LexanderPL/AssetBoard/compare/v0.7.2...v0.7.3) (2026-11-14)


### Features

* **networth:** edit value-history entries ([#327](https://github.com/LexanderPL/AssetBoard/issues/327)) ([a8236a2](https://github.com/LexanderPL/AssetBoard/commit/a8236a2c6bbee0dea97ff3104b6a8dacd2ad181c))

## [0.7.2](https://github.com/LexanderPL/AssetBoard/compare/v0.7.1...v0.7.2) (2026-11-14)


### Bug Fixes

* **investments:** round displayed prices to the quote currency ([#325](https://github.com/LexanderPL/AssetBoard/issues/325)) ([12df38e](https://github.com/LexanderPL/AssetBoard/commit/12df38ed56e7dba430b716ad1d5392c05d65e8ad))

## [0.7.1](https://github.com/LexanderPL/AssetBoard/compare/v0.7.0...v0.7.1) (2026-11-14)


### Features

* **fire:** add FIRE planner scenarios and settings (F8.1) ([#317](https://github.com/LexanderPL/AssetBoard/issues/317)) ([b612394](https://github.com/LexanderPL/AssetBoard/commit/b61239424ba998ad5db3793b97a561b6b5176666))
* **fire:** add the pure FIRE projection engine (F8.2) ([#319](https://github.com/LexanderPL/AssetBoard/issues/319)) ([77b8c3e](https://github.com/LexanderPL/AssetBoard/commit/77b8c3e0921d9c3a69592f014023414272a0c013))
* **fire:** add the scenario results page, charts and CSV (F8.3) ([#320](https://github.com/LexanderPL/AssetBoard/issues/320)) ([7b1addf](https://github.com/LexanderPL/AssetBoard/commit/7b1addff0da44941cb9b656be7661cdf08f6c8dd))
* **fire:** link FIRE inputs to real data and add loan payoff events (F8.4) ([#324](https://github.com/LexanderPL/AssetBoard/issues/324)) ([d312db2](https://github.com/LexanderPL/AssetBoard/commit/d312db247d59fb2e82949454b1bbbb5593f1dc86))

## [0.7.0](https://github.com/LexanderPL/AssetBoard/compare/v0.6.7...v0.7.0) (2026-11-13)


### Features

* **loans:** mix fixed and reference-rate timelines ([#313](https://github.com/LexanderPL/AssetBoard/issues/313)) ([94a8362](https://github.com/LexanderPL/AssetBoard/commit/94a8362e2a06078e73ddb1ff7a1b188c5c4e4e58))


### Performance Improvements

* **loans:** keep mixed-rate schedules linear ([#315](https://github.com/LexanderPL/AssetBoard/issues/315)) ([50f9705](https://github.com/LexanderPL/AssetBoard/commit/50f9705f42ba0e07608b745210aa5c5c2ab2e910))

## [0.6.7](https://github.com/LexanderPL/AssetBoard/compare/v0.6.6...v0.6.7) (2026-11-13)


### Bug Fixes

* **loans:** ask for high-rate confirmation only when needed ([#311](https://github.com/LexanderPL/AssetBoard/issues/311)) ([5edf128](https://github.com/LexanderPL/AssetBoard/commit/5edf1281282227fcd63bfc019b7b0366d831291b))

## [0.6.6](https://github.com/LexanderPL/AssetBoard/compare/v0.6.5...v0.6.6) (2026-11-13)


### Bug Fixes

* **loans:** hide the unused cost amount field and align the dates ([#308](https://github.com/LexanderPL/AssetBoard/issues/308)) ([e58d6fc](https://github.com/LexanderPL/AssetBoard/commit/e58d6fca208ffaf71061d8b7eeb0c1d2bf2ee8b6))
* **loans:** separate the schedule page and restore the global tabs ([#310](https://github.com/LexanderPL/AssetBoard/issues/310)) ([e702fc5](https://github.com/LexanderPL/AssetBoard/commit/e702fc5a3320a8122f70fb6512d3b529d3fb9c3e))

## [0.6.5](https://github.com/LexanderPL/AssetBoard/compare/v0.6.4...v0.6.5) (2026-11-13)


### Features

* **loans:** payment variance and scenario cards ([#305](https://github.com/LexanderPL/AssetBoard/issues/305)) ([18c0b44](https://github.com/LexanderPL/AssetBoard/commit/18c0b4483e8b55e81f24eaaa2ea95e71d48ffb7d))
* **loans:** portfolio list and schedule controls ([#304](https://github.com/LexanderPL/AssetBoard/issues/304)) ([80c76a6](https://github.com/LexanderPL/AssetBoard/commit/80c76a6dba23c9a717048827f5ea6ae17a9e11d6))
* **loans:** split the loan overview and settings ([#302](https://github.com/LexanderPL/AssetBoard/issues/302)) ([6ee6d82](https://github.com/LexanderPL/AssetBoard/commit/6ee6d82b3843502c0c2997205f0a765402d65ee3))
* **loans:** wizard review, installment progress and reference-rate polish ([#306](https://github.com/LexanderPL/AssetBoard/issues/306)) ([c8b945b](https://github.com/LexanderPL/AssetBoard/commit/c8b945b533417870d01107e141506ea711c87ff6))


### Bug Fixes

* **income:** open the taxes settings in a new window ([#301](https://github.com/LexanderPL/AssetBoard/issues/301)) ([ac296be](https://github.com/LexanderPL/AssetBoard/commit/ac296be282cfae9a9bfa28352ec4514d3ee5bb91))
* **loans:** mark field errors on the remaining loan forms ([#307](https://github.com/LexanderPL/AssetBoard/issues/307)) ([029cbb6](https://github.com/LexanderPL/AssetBoard/commit/029cbb615b0c0c9bfc5afca6721404b2e2fa1705))

## [0.6.4](https://github.com/LexanderPL/AssetBoard/compare/v0.6.3...v0.6.4) (2026-11-12)


### Features

* **loans:** add cost components to the loan wizard ([#299](https://github.com/LexanderPL/AssetBoard/issues/299)) ([5a5aceb](https://github.com/LexanderPL/AssetBoard/commit/5a5aceb05a580586dd2038646e8fe1c81916824e))
* **loans:** merge the overview and add a repayment progress bar ([#300](https://github.com/LexanderPL/AssetBoard/issues/300)) ([2dcbc02](https://github.com/LexanderPL/AssetBoard/commit/2dcbc02db44b61cade31006573d7a1790c62a327))


### Bug Fixes

* **loans:** tab spacing and target-total edit validation ([#297](https://github.com/LexanderPL/AssetBoard/issues/297)) ([f0496ce](https://github.com/LexanderPL/AssetBoard/commit/f0496ce70fef4e942df00d483680a507f6be9d8b))

## [0.6.3](https://github.com/LexanderPL/AssetBoard/compare/v0.6.2...v0.6.3) (2026-11-12)


### Features

* **archive:** extend the workspace archive to loans (F7.8) ([#296](https://github.com/LexanderPL/AssetBoard/issues/296)) ([3d2095c](https://github.com/LexanderPL/AssetBoard/commit/3d2095c5b5bc7e727d97b2213a4fa9fbde2a960c))
* **loans:** add F7.1 loan terms and configuration ([#288](https://github.com/LexanderPL/AssetBoard/issues/288)) ([7f2e03e](https://github.com/LexanderPL/AssetBoard/commit/7f2e03e5a0f3e666c03c3394139e61025885fe38))
* **loans:** add F7.5 actual payments and checkpoints ([#293](https://github.com/LexanderPL/AssetBoard/issues/293)) ([5c6f500](https://github.com/LexanderPL/AssetBoard/commit/5c6f500c45cfa4de02e5e0637cf01cb494fa86e7))
* **loans:** add F7.6 loan integrations ([#294](https://github.com/LexanderPL/AssetBoard/issues/294)) ([89ed3aa](https://github.com/LexanderPL/AssetBoard/commit/89ed3aad9ae625ea30be1561d1eb9b1f10af0fd3))
* **loans:** add F7.7 installment plans ([#295](https://github.com/LexanderPL/AssetBoard/issues/295)) ([30f6812](https://github.com/LexanderPL/AssetBoard/commit/30f6812376a3b30ac99a9cbd683abac0888e317a))
* **loans:** add the F7.2 schedule engine ([#290](https://github.com/LexanderPL/AssetBoard/issues/290)) ([0557716](https://github.com/LexanderPL/AssetBoard/commit/0557716863d81eedaf58b8f876abdb065b8539ab))
* **loans:** add the F7.3 loan page, schedule and charts ([#291](https://github.com/LexanderPL/AssetBoard/issues/291)) ([b128d53](https://github.com/LexanderPL/AssetBoard/commit/b128d53a01449d1fb00e0a48324514dd9a4134fd))
* **loans:** add the F7.4 what-if scenarios ([#292](https://github.com/LexanderPL/AssetBoard/issues/292)) ([df16ae0](https://github.com/LexanderPL/AssetBoard/commit/df16ae0aed12fb4410571aef9a4dbdbca2b5a812))

## [0.6.2](https://github.com/LexanderPL/AssetBoard/compare/v0.6.1...v0.6.2) (2026-11-11)


### Bug Fixes

* **ui:** refine page actions, filters and entry-row order ([#286](https://github.com/LexanderPL/AssetBoard/issues/286)) ([4f02d35](https://github.com/LexanderPL/AssetBoard/commit/4f02d353b4b145290086cf7a82dffc1af976302a))

## [0.6.1](https://github.com/LexanderPL/AssetBoard/compare/v0.6.0...v0.6.1) (2026-11-11)


### Features

* **ui:** finish the component sweep and document the design system ([#285](https://github.com/LexanderPL/AssetBoard/issues/285)) ([c3d7d50](https://github.com/LexanderPL/AssetBoard/commit/c3d7d5004cd716c44586d655f32c531718c89059))
* **ui:** give pages one clear title and fix navigation labels ([#281](https://github.com/LexanderPL/AssetBoard/issues/281)) ([6b1ea34](https://github.com/LexanderPL/AssetBoard/commit/6b1ea34062b5e441fab754f8e7428e94c2308573))
* **ui:** make tabs and filters work on phones ([#283](https://github.com/LexanderPL/AssetBoard/issues/283)) ([d4a1f39](https://github.com/LexanderPL/AssetBoard/commit/d4a1f39b9d9e7f25296aa80e3c117e0304ca54fb))
* **ui:** put primary create actions at the top ([#278](https://github.com/LexanderPL/AssetBoard/issues/278)) ([0afaf06](https://github.com/LexanderPL/AssetBoard/commit/0afaf0684c125cbfdda23029573b57c49f88a8aa))
* **ui:** show visible results for writes and add busy states ([#277](https://github.com/LexanderPL/AssetBoard/issues/277)) ([c52229e](https://github.com/LexanderPL/AssetBoard/commit/c52229e8a034088d03e56e028bc162d52ad9b167))
* **ui:** simplify upcoming actions and phone filters ([#282](https://github.com/LexanderPL/AssetBoard/issues/282)) ([62c56c5](https://github.com/LexanderPL/AssetBoard/commit/62c56c5f0cec118e840d55d7060f51297cefe164))
* **ui:** standardise row actions and touch targets ([#280](https://github.com/LexanderPL/AssetBoard/issues/280)) ([3abca10](https://github.com/LexanderPL/AssetBoard/commit/3abca10ae4fc229d0b8325219fa27ecc75da70eb))

## [0.6.0](https://github.com/LexanderPL/AssetBoard/compare/v0.5.7...v0.6.0) (2026-11-10)


### Features

* **networth:** replace the summary donut with one assets-vs-liabilities bar ([#273](https://github.com/LexanderPL/AssetBoard/issues/273)) ([9d4844f](https://github.com/LexanderPL/AssetBoard/commit/9d4844f948ec2cb2e65ee3426cbda43d3c2c4177))


### Tests

* **auth:** freeze clocks for exact Retry-After assertions ([#276](https://github.com/LexanderPL/AssetBoard/issues/276)) ([a3f3526](https://github.com/LexanderPL/AssetBoard/commit/a3f35263f7107f0a7c07f176ad430fe6dc7f646a))

## [0.5.7](https://github.com/LexanderPL/AssetBoard/compare/v0.5.6...v0.5.7) (2026-11-10)


### Features

* **networth:** one combined summary donut and in-place category editing ([#269](https://github.com/LexanderPL/AssetBoard/issues/269)) ([7d8a1bf](https://github.com/LexanderPL/AssetBoard/commit/7d8a1bfc38ee52c55298e363de3454889a4ce3f7))
* **ui:** open form entry points in dialogs and close menus on history ([#270](https://github.com/LexanderPL/AssetBoard/issues/270)) ([c461efb](https://github.com/LexanderPL/AssetBoard/commit/c461efba0386d66733082d189dafab8e6b0b7504))


### Bug Fixes

* **demo:** keep the first build's import upload too ([#265](https://github.com/LexanderPL/AssetBoard/issues/265)) ([5274ec4](https://github.com/LexanderPL/AssetBoard/commit/5274ec453378a34dd7b5cf493e196969ee3995bc))
* **performance:** stop missing chart points from dipping to zero ([#267](https://github.com/LexanderPL/AssetBoard/issues/267)) ([4d457f8](https://github.com/LexanderPL/AssetBoard/commit/4d457f8f5540f91353a2b8a65daa6bc2d91c91ce))

## [0.5.6](https://github.com/LexanderPL/AssetBoard/compare/v0.5.5...v0.5.6) (2026-11-10)


### Features

* bridge performance gaps and auto-link portfolio net worth ([#259](https://github.com/LexanderPL/AssetBoard/issues/259)) ([1d632a1](https://github.com/LexanderPL/AssetBoard/commit/1d632a1d82d0a03fe68309e0d2fe0cdf623caa3e))
* **demo:** add deterministic demo workspace builder (F9.11a) ([#262](https://github.com/LexanderPL/AssetBoard/issues/262)) ([dc002a9](https://github.com/LexanderPL/AssetBoard/commit/dc002a9605bcd1126c717cc0ae4dab591a60483e))
* **demo:** add public demo mode with daily reset and restrictions (F9.11b) ([#263](https://github.com/LexanderPL/AssetBoard/issues/263)) ([fc4e57c](https://github.com/LexanderPL/AssetBoard/commit/fc4e57c306fe38ae02d20544944512d68cfe5f61))
* **import:** polish CSV mapping and close imported months ([#258](https://github.com/LexanderPL/AssetBoard/issues/258)) ([da92f0a](https://github.com/LexanderPL/AssetBoard/commit/da92f0af71b704338aead203c5dd0a472775b7e3))
* **investments:** polish transaction, portfolio and risk UI ([#260](https://github.com/LexanderPL/AssetBoard/issues/260)) ([4a99797](https://github.com/LexanderPL/AssetBoard/commit/4a997972ee1e55e66e8b6fa2a2f737768ff8d0e6))
* **ui:** polish history, net-worth and settings pages ([#255](https://github.com/LexanderPL/AssetBoard/issues/255)) ([34ffa7b](https://github.com/LexanderPL/AssetBoard/commit/34ffa7b212ad8fba452485589c7fa71addd2e044))


### Bug Fixes

* **auth:** keep email links strictly ordered so the oldest is dropped ([#261](https://github.com/LexanderPL/AssetBoard/issues/261)) ([4fa9fd2](https://github.com/LexanderPL/AssetBoard/commit/4fa9fd2f2c91b2b66a24f90f7d40422e28981c1c))


### Documentation

* **spec:** F9.11 demo data builder and demo mode before M7 ([#256](https://github.com/LexanderPL/AssetBoard/issues/256)) ([86817d4](https://github.com/LexanderPL/AssetBoard/commit/86817d4935cf8f6fbc0d518756755325303a87aa))

## [0.5.5](https://github.com/LexanderPL/AssetBoard/compare/v0.5.4...v0.5.5) (2026-11-09)


### Features

* **investments:** F6.10 dividends, interest and splits ([#254](https://github.com/LexanderPL/AssetBoard/issues/254)) ([6cb24bf](https://github.com/LexanderPL/AssetBoard/commit/6cb24bf0edc51a8093b6e32369e268e7ee06af5e))
* **investments:** F6.11 risk tiers and target allocation ([#251](https://github.com/LexanderPL/AssetBoard/issues/251)) ([9434ed7](https://github.com/LexanderPL/AssetBoard/commit/9434ed76e4384e308280df8b54e68304702617ca))
* **investments:** F6.7 performance over time and XIRR ([#247](https://github.com/LexanderPL/AssetBoard/issues/247)) ([2cccb2f](https://github.com/LexanderPL/AssetBoard/commit/2cccb2faecb5a0f9962b55d107766059a4001c7e))
* **investments:** F6.8 net-worth links ([#250](https://github.com/LexanderPL/AssetBoard/issues/250)) ([693ead9](https://github.com/LexanderPL/AssetBoard/commit/693ead99abe54f0ba67438645c873714d9b7c7e6))
* **investments:** F6.9 archive extension for investments ([#252](https://github.com/LexanderPL/AssetBoard/issues/252)) ([25fdc78](https://github.com/LexanderPL/AssetBoard/commit/25fdc782a4e28914a68fb734ccfad99a9989e6d1))
* **investments:** F6.9 standalone investment transaction import ([#253](https://github.com/LexanderPL/AssetBoard/issues/253)) ([ba2f06f](https://github.com/LexanderPL/AssetBoard/commit/ba2f06fe00f24fec6723787ff3afe8d64b7de887))
* **networth:** F5.7 real estate in net worth and investment seed changes ([#248](https://github.com/LexanderPL/AssetBoard/issues/248)) ([eb7b355](https://github.com/LexanderPL/AssetBoard/commit/eb7b35549317c593d75406b5001172ad5bca50f2))


### Bug Fixes

* **recurring:** refuse future payment dates on mark paid ([#249](https://github.com/LexanderPL/AssetBoard/issues/249)) ([665ee05](https://github.com/LexanderPL/AssetBoard/commit/665ee052df7bcd0c977cfaa8b90af88ef29a650b))


### Documentation

* **spec:** move property to net worth (F5.7) and adjust M6/M7 ([#245](https://github.com/LexanderPL/AssetBoard/issues/245)) ([f8a7227](https://github.com/LexanderPL/AssetBoard/commit/f8a722740e9de57096aed244233899eea97d6c1a))

## [0.5.4](https://github.com/LexanderPL/AssetBoard/compare/v0.5.3...v0.5.4) (2026-11-08)


### Features

* **investments:** F6.2a base-currency settlement and bulk add of transactions ([#244](https://github.com/LexanderPL/AssetBoard/issues/244)) ([33bb52f](https://github.com/LexanderPL/AssetBoard/commit/33bb52f62c63b8df956594a06ef6a336ccef8c2e))


### Bug Fixes

* **investments:** instrument form, FX error and average-cost display ([#243](https://github.com/LexanderPL/AssetBoard/issues/243)) ([e032393](https://github.com/LexanderPL/AssetBoard/commit/e0323939c3fa23439bd3d3821cb3dd3ec42804f7))


### Documentation

* **spec:** F6.2a base-currency settlement and bulk add of transactions ([#241](https://github.com/LexanderPL/AssetBoard/issues/241)) ([c97ec7b](https://github.com/LexanderPL/AssetBoard/commit/c97ec7be0cfd27a27839903a6523dc6be807592f))

## [0.5.3](https://github.com/LexanderPL/AssetBoard/compare/v0.5.2...v0.5.3) (2026-11-08)


### Features

* **investments:** F6.6 portfolio overview and allocation ([#240](https://github.com/LexanderPL/AssetBoard/issues/240)) ([c8f68e3](https://github.com/LexanderPL/AssetBoard/commit/c8f68e3f2455f7acc7569e4e53114e319a716296))
* **providers:** GoldAPI.io precious-metals provider ([#239](https://github.com/LexanderPL/AssetBoard/issues/239)) ([4f6b239](https://github.com/LexanderPL/AssetBoard/commit/4f6b239abc4ea7c49b76dfa5d604058876c6a078))


### Bug Fixes

* **investments:** remove the &lt;Macro 'error'&gt; page banner ([#237](https://github.com/LexanderPL/AssetBoard/issues/237)) ([a8f3166](https://github.com/LexanderPL/AssetBoard/commit/a8f3166fd4ea3333a6e9ea6a4bffdf082d4c80ad))

## [0.5.2](https://github.com/LexanderPL/AssetBoard/compare/v0.5.1...v0.5.2) (2026-11-08)


### Features

* **investments:** F6.1 asset classes and instruments ([#227](https://github.com/LexanderPL/AssetBoard/issues/227)) ([35d5ceb](https://github.com/LexanderPL/AssetBoard/commit/35d5ceb8f1fecb802673ffbe9d8af3b8c4d37d3e))
* **investments:** F6.2 transactions and holdings ([#232](https://github.com/LexanderPL/AssetBoard/issues/232)) ([fb6b067](https://github.com/LexanderPL/AssetBoard/commit/fb6b067b125b41363aea03842f360722b2da7477))
* **investments:** F6.3 prices, FX and manual price entry ([#233](https://github.com/LexanderPL/AssetBoard/issues/233)) ([3197ae5](https://github.com/LexanderPL/AssetBoard/commit/3197ae5bb382332886714657a0bf7459e3edebd4))
* **investments:** F6.5 bond model valuation ([#236](https://github.com/LexanderPL/AssetBoard/issues/236)) ([8ca38cb](https://github.com/LexanderPL/AssetBoard/commit/8ca38cb4b8ff6f34a045b8915e7f7ad0085c31e3))
* **providers:** F6.4a provider core, NBP/ECB, refresh and settings ([#234](https://github.com/LexanderPL/AssetBoard/issues/234)) ([90bf1a2](https://github.com/LexanderPL/AssetBoard/commit/90bf1a238342be235f7acf91c12754a83197a4ab))
* **providers:** F6.4b CoinGecko, EODHD, provider fields and quota ([#235](https://github.com/LexanderPL/AssetBoard/issues/235)) ([a9480a4](https://github.com/LexanderPL/AssetBoard/commit/a9480a4ab0fa8b98e5390f18b06beb3df40bdd03))


### Bug Fixes

* **transactions:** a future date is a plan on every path ([#164](https://github.com/LexanderPL/AssetBoard/issues/164)) ([#222](https://github.com/LexanderPL/AssetBoard/issues/222)) ([b584dfc](https://github.com/LexanderPL/AssetBoard/commit/b584dfc9ab6cbe14ce47a885cf5691eb66dcd767))
* **transactions:** refine the future-date refusal wording and coverage ([#226](https://github.com/LexanderPL/AssetBoard/issues/226)) ([493ff6d](https://github.com/LexanderPL/AssetBoard/commit/493ff6d484ba9a99fcb93c45121e7ef1f24d2d79))


### Documentation

* **adr:** approve price and FX providers (F6.3 step 0) ([#220](https://github.com/LexanderPL/AssetBoard/issues/220)) ([e47574b](https://github.com/LexanderPL/AssetBoard/commit/e47574b8218f2e63a4642cae71411e1371f94f9d))
* **adr:** mark accepted decisions whose features shipped ([#225](https://github.com/LexanderPL/AssetBoard/issues/225)) ([c4e7d53](https://github.com/LexanderPL/AssetBoard/commit/c4e7d537d18f2465f399707c19dd13cbfcf214a2))

## [0.5.1](https://github.com/LexanderPL/AssetBoard/compare/v0.5.0...v0.5.1) (2026-11-04)


### Bug Fixes

* **networth:** let backfill rebuild automatic snapshots ([#218](https://github.com/LexanderPL/AssetBoard/issues/218)) ([00f5d9a](https://github.com/LexanderPL/AssetBoard/commit/00f5d9afdcf8e7658f8c79406355656b92377489))

## [0.5.0](https://github.com/LexanderPL/AssetBoard/compare/v0.4.1...v0.5.0) (2026-11-03)


### Features

* **networth:** F5.5 archive net worth and import valuations ([#213](https://github.com/LexanderPL/AssetBoard/issues/213)) ([8d97d33](https://github.com/LexanderPL/AssetBoard/commit/8d97d33bc4baa0787edad5e88245570b6113eabc))
* **networth:** F5.6 estimate values between entries ([#216](https://github.com/LexanderPL/AssetBoard/issues/216)) ([0b6d64e](https://github.com/LexanderPL/AssetBoard/commit/0b6d64ea93286d1f7c9467b9d7f1bc784a9c2e10))
* **ui:** refine history actions, asset seeds and tax rates ([#217](https://github.com/LexanderPL/AssetBoard/issues/217)) ([81e3a56](https://github.com/LexanderPL/AssetBoard/commit/81e3a56c6da710fc591fccb31cb11780e63bdfe5))


### Documentation

* **specs:** add F5.6 estimated values between entries for backfill ([#215](https://github.com/LexanderPL/AssetBoard/issues/215)) ([1699491](https://github.com/LexanderPL/AssetBoard/commit/16994914849ee8327a3f2716cc15081652273d95))

## [0.4.1](https://github.com/LexanderPL/AssetBoard/compare/v0.4.0...v0.4.1) (2026-11-02)


### Features

* **networth:** F5.1 categories and items ([#208](https://github.com/LexanderPL/AssetBoard/issues/208)) ([53a44d9](https://github.com/LexanderPL/AssetBoard/commit/53a44d919ef31e9e177a6c6565effd59823db954))
* **networth:** F5.2 summary and net worth ([#210](https://github.com/LexanderPL/AssetBoard/issues/210)) ([7b120ef](https://github.com/LexanderPL/AssetBoard/commit/7b120efddbc57f60047d7bebee18dcd8b9005d1c))
* **networth:** F5.3 snapshots and net-worth history ([#211](https://github.com/LexanderPL/AssetBoard/issues/211)) ([4c68d76](https://github.com/LexanderPL/AssetBoard/commit/4c68d7666ce4f791b08984cd04e0bf88e3b7ed08))
* **networth:** F5.4 linked values and resolver framework ([#212](https://github.com/LexanderPL/AssetBoard/issues/212)) ([94900b5](https://github.com/LexanderPL/AssetBoard/commit/94900b5d041848e9ef6c1373efaa9619c4be5fde))

## [0.4.0](https://github.com/LexanderPL/AssetBoard/compare/v0.3.8...v0.4.0) (2026-11-02)


### Features

* import lone CSV files with category mapping (F4.3) ([#203](https://github.com/LexanderPL/AssetBoard/issues/203)) ([33d6456](https://github.com/LexanderPL/AssetBoard/commit/33d64566d6466e8b50d3314695f29ccd38ee97e0))
* **import:** add F4.2 upload and batch framework ([#201](https://github.com/LexanderPL/AssetBoard/issues/201)) ([abf09eb](https://github.com/LexanderPL/AssetBoard/commit/abf09eb475c0db82ad72d25435001c998ad3b4ae))
* restore and merge workspace archives (F4.4) ([#204](https://github.com/LexanderPL/AssetBoard/issues/204)) ([592d3ed](https://github.com/LexanderPL/AssetBoard/commit/592d3ed5360901a2cf8181ce2ae0918aa9810787))
* **ui:** simplify settings and unify page actions ([#207](https://github.com/LexanderPL/AssetBoard/issues/207)) ([909f8b3](https://github.com/LexanderPL/AssetBoard/commit/909f8b347871b065b97ead8c7aa1f083afe2496f))


### Documentation

* archive format reference and import and export guide (F4.5) ([#206](https://github.com/LexanderPL/AssetBoard/issues/206)) ([4d98f4b](https://github.com/LexanderPL/AssetBoard/commit/4d98f4b85aca6a1f1fad14c49f8333ad18be5196))
* **specs:** add F9.9 phone layout pass and F9.10 installable web app (pre-1.0) ([#199](https://github.com/LexanderPL/AssetBoard/issues/199)) ([b8d7a77](https://github.com/LexanderPL/AssetBoard/commit/b8d7a77e749a23761739e4307877915c52bb2abf))
* **specs:** make the F9.1 Home page configurable with widgets (pre-1.0) ([#205](https://github.com/LexanderPL/AssetBoard/issues/205)) ([3fb431b](https://github.com/LexanderPL/AssetBoard/commit/3fb431be01a0e34db2444e030b24f07e111b4ce1))

## [0.3.8](https://github.com/LexanderPL/AssetBoard/compare/v0.3.7...v0.3.8) (2026-11-01)


### Features

* **ui:** phone menu, Hide pending, softer angled stripes, frameless tables, unified buttons ([#195](https://github.com/LexanderPL/AssetBoard/issues/195)) ([355c622](https://github.com/LexanderPL/AssetBoard/commit/355c622bb1cc402f0f6d3af1b188c3100a8c432f))

## [0.3.7](https://github.com/LexanderPL/AssetBoard/compare/v0.3.6...v0.3.7) (2026-11-01)


### Features

* export the Taxes switch, lock received work months with Edit anyway, square popups ([#186](https://github.com/LexanderPL/AssetBoard/issues/186)) ([3cfecb5](https://github.com/LexanderPL/AssetBoard/commit/3cfecb545527d7371b2d1c6688b4f1fed91b859d))
* **months:** In and Out on the Month page, tax names on tax payments ([#180](https://github.com/LexanderPL/AssetBoard/issues/180)) ([4df7a5a](https://github.com/LexanderPL/AssetBoard/commit/4df7a5aea66472cdb6702a285cb9f7eccfee2f39))
* **recurring:** redesigned Recurring list and guided form with live next dates ([#184](https://github.com/LexanderPL/AssetBoard/issues/184)) ([6cdf3de](https://github.com/LexanderPL/AssetBoard/commit/6cdf3dea9b7ce71f8d9d6afee65ced1be43c82f6))
* **ui:** edit logged days, one-time payments on Upcoming, Skip and Undo in the ledger ([#181](https://github.com/LexanderPL/AssetBoard/issues/181)) ([320514f](https://github.com/LexanderPL/AssetBoard/commit/320514f3cd81c69f3e872008ebbdedd077513be4))
* **ui:** Month and ledger nits — no-plan rows, two summary tables, cell Add button, bigger donuts, grouped category selects ([#187](https://github.com/LexanderPL/AssetBoard/issues/187)) ([b4ca812](https://github.com/LexanderPL/AssetBoard/commit/b4ca812c771da5b251674109d4c62cac6d0d1234))
* **ui:** spreadsheet look for the main content ([#185](https://github.com/LexanderPL/AssetBoard/issues/185)) ([a79d94c](https://github.com/LexanderPL/AssetBoard/commit/a79d94c22cec6c2cd2550396eec78e66b5e75feb))
* **ui:** workspace name in the header, top-right user menu, version and opt-in update check ([#182](https://github.com/LexanderPL/AssetBoard/issues/182)) ([785c236](https://github.com/LexanderPL/AssetBoard/commit/785c2361782dc27ef5026544803153a09bce00bf))

## [0.3.6](https://github.com/LexanderPL/AssetBoard/compare/v0.3.5...v0.3.6) (2026-10-31)


### Features

* **months:** Plan and Actual with pending on the Month page ([#177](https://github.com/LexanderPL/AssetBoard/issues/177)) ([3626aab](https://github.com/LexanderPL/AssetBoard/commit/3626aabb771bd4e05a3702db213d55f76a4b3cda))
* **ui:** quick fixes batch 3 (shading, popovers, upcoming window, favicon) ([#179](https://github.com/LexanderPL/AssetBoard/issues/179)) ([122d4a0](https://github.com/LexanderPL/AssetBoard/commit/122d4a00d09dc1cc52fdbbd0f51b971a905ba109))

## [0.3.5](https://github.com/LexanderPL/AssetBoard/compare/v0.3.4...v0.3.5) (2026-10-31)


### Features

* **archive:** add full workspace ledger export (F4.1) ([#174](https://github.com/LexanderPL/AssetBoard/issues/174)) ([1e15ba3](https://github.com/LexanderPL/AssetBoard/commit/1e15ba3a7c2da4bb2aa4d39b84c4cea5e032b297))
* **auth:** two-step TOTP sign-in ([#173](https://github.com/LexanderPL/AssetBoard/issues/173)) ([5d6af55](https://github.com/LexanderPL/AssetBoard/commit/5d6af55229ee71f5e7cf680c7d06c09b8eb63af7))
* **income:** Income page cards and four-step Add income ([#176](https://github.com/LexanderPL/AssetBoard/issues/176)) ([c718d04](https://github.com/LexanderPL/AssetBoard/commit/c718d0432abd5cb77f7b1e3dbbc23f8348ebf368))
* **taxes:** tax kinds, guided Taxes page, other taxes and a Taxes switch ([#175](https://github.com/LexanderPL/AssetBoard/issues/175)) ([5819188](https://github.com/LexanderPL/AssetBoard/commit/58191886a07bb26aafb73776adf3b75e605f5ddd))
* **transactions:** tint larger transactions (per-user setting) ([#171](https://github.com/LexanderPL/AssetBoard/issues/171)) ([6371bc8](https://github.com/LexanderPL/AssetBoard/commit/6371bc81465baa55bbcbec5d3eab1ce15609fd0c))

## [0.3.4](https://github.com/LexanderPL/AssetBoard/compare/v0.3.3...v0.3.4) (2026-10-28)


### Features

* **ui:** streamline month, history and recurring flows ([#166](https://github.com/LexanderPL/AssetBoard/issues/166)) ([25881cb](https://github.com/LexanderPL/AssetBoard/commit/25881cb39842bf1c200353891ef8a8013c3db118))

## [0.3.3](https://github.com/LexanderPL/AssetBoard/compare/v0.3.2...v0.3.3) (2026-10-26)


### Features

* **scheduled:** one-time planned items ([#158](https://github.com/LexanderPL/AssetBoard/issues/158)) ([ea19c0f](https://github.com/LexanderPL/AssetBoard/commit/ea19c0fc96d0da3e674cce17b8a50547b936ccca))
* **ui:** income donut on Month, collapsed forms, editable tax attachments, month pickers ([#159](https://github.com/LexanderPL/AssetBoard/issues/159)) ([8a7369e](https://github.com/LexanderPL/AssetBoard/commit/8a7369ea1c2309d8161051ddb2592e9d02cfda93))

## [0.3.2](https://github.com/LexanderPL/AssetBoard/compare/v0.3.1...v0.3.2) (2026-10-26)


### Features

* **income:** F3.4 income sources and work logs, with F3.5 month integration ([#149](https://github.com/LexanderPL/AssetBoard/issues/149)) ([ad1fc01](https://github.com/LexanderPL/AssetBoard/commit/ad1fc011c132b90c937ddf67a92032f37930e77f))
* **income:** F3.7 work calendar with derived month work logs ([#155](https://github.com/LexanderPL/AssetBoard/issues/155)) ([ced5b35](https://github.com/LexanderPL/AssetBoard/commit/ced5b35e9c284b615c9cc03fdccb5d677a6616a9))
* **month:** complete F3.5 month integration (forecast toggle, overdue badge, tests) ([#153](https://github.com/LexanderPL/AssetBoard/issues/153)) ([e6c899c](https://github.com/LexanderPL/AssetBoard/commit/e6c899ca8308b394eceba6c0439c0283816a570f))
* **notifications:** F3.6 reminders through Apprise channels ([#154](https://github.com/LexanderPL/AssetBoard/issues/154)) ([7d3139b](https://github.com/LexanderPL/AssetBoard/commit/7d3139baeff162cddf6c5baabdd80f54a4665627))


### Bug Fixes

* pre-release polish ("no plan" bars, translated tax payments, prerelease installs, *_FILE secrets) ([#156](https://github.com/LexanderPL/AssetBoard/issues/156)) ([6c99491](https://github.com/LexanderPL/AssetBoard/commit/6c994919a9edf4ec281f7fbc6a4bfc11103e4f2c))

## [0.3.1](https://github.com/LexanderPL/AssetBoard/compare/v0.3.0...v0.3.1) (2026-10-25)


### Features

* **deploy:** native systemd install, Proxmox LXC and Podman guides, release install assets ([#151](https://github.com/LexanderPL/AssetBoard/issues/151)) ([4ad4f10](https://github.com/LexanderPL/AssetBoard/commit/4ad4f1002deabb79469c54450356ce38a2b53940))
* **recurring:** add F3.2 upcoming inbox ([#137](https://github.com/LexanderPL/AssetBoard/issues/137)) ([a1dba50](https://github.com/LexanderPL/AssetBoard/commit/a1dba5013ef1b7fafbcf919667b3e464fa352284))
* **taxes:** add F3.3 tax rules and calculator ([#138](https://github.com/LexanderPL/AssetBoard/issues/138)) ([668affe](https://github.com/LexanderPL/AssetBoard/commit/668affe873b85b91097036efa7b68e79cb3b27b7))
* **ui:** month flow bar, over-plan rows, export dialog, native money format and lighter navigation ([#144](https://github.com/LexanderPL/AssetBoard/issues/144)) ([96a59ee](https://github.com/LexanderPL/AssetBoard/commit/96a59ee49618bb8a13ae5db18dc2862e278ef00a))
* **web:** F2.7 Home dashboard, Month summary, Transactions and History pages ([#150](https://github.com/LexanderPL/AssetBoard/issues/150)) ([8e1e5bf](https://github.com/LexanderPL/AssetBoard/commit/8e1e5bf2b59453446261131b17884aa4c4806418))
* **workspaces:** let owners delete a workspace and all its data ([#139](https://github.com/LexanderPL/AssetBoard/issues/139)) ([4349a00](https://github.com/LexanderPL/AssetBoard/commit/4349a00d435b8d0d348abc626d845bce04fa6a1f))


### Bug Fixes

* **deps:** update dependencies with known vulnerabilities ([#146](https://github.com/LexanderPL/AssetBoard/issues/146)) ([04284ce](https://github.com/LexanderPL/AssetBoard/commit/04284ced0c47bc7e95acbf1f9274d266db1c4934))
* deterministic throttled-wait test and one-query admin users list ([#147](https://github.com/LexanderPL/AssetBoard/issues/147)) ([4fed58e](https://github.com/LexanderPL/AssetBoard/commit/4fed58e4fbebe0d80d80535be0e7e637ffa6593c))
* **recurring:** return a posted occurrence to pending when its transaction is deleted ([#148](https://github.com/LexanderPL/AssetBoard/issues/148)) ([b2c4885](https://github.com/LexanderPL/AssetBoard/commit/b2c488527f0dee70f5c27667bfa17e7c2080c19e))


### Documentation

* **specs:** navigation restructure (F2.7), Reports milestone (M10) and demo account ([#145](https://github.com/LexanderPL/AssetBoard/issues/145)) ([9cbd724](https://github.com/LexanderPL/AssetBoard/commit/9cbd7246feab30b08f8917258503c7cb38abcdb7))

## [0.3.0](https://github.com/LexanderPL/AssetBoard/compare/v0.2.1...v0.3.0) (2026-10-24)


### Features

* **auth:** add TOTP two-factor authentication (F1.6), with review fixes ([#136](https://github.com/LexanderPL/AssetBoard/issues/136)) ([1e03d02](https://github.com/LexanderPL/AssetBoard/commit/1e03d023dc68e6b7ec659a6c5e368f992cb56bd5))
* **auth:** verified open registration and password reset by email (pre-release B) ([#133](https://github.com/LexanderPL/AssetBoard/issues/133)) ([e8bc9fc](https://github.com/LexanderPL/AssetBoard/commit/e8bc9fc84052112bb1b6da4206959dc2d78c6566))
* **recurring:** add recurrence engine and scheduled items (F3.1), with review fixes ([#134](https://github.com/LexanderPL/AssetBoard/issues/134)) ([8da2f2c](https://github.com/LexanderPL/AssetBoard/commit/8da2f2c4bf53e2d49c37a6536d668f1471be3639))


### Bug Fixes

* **web:** full workspace sidebar on every signed-in page, sticky on desktop ([#131](https://github.com/LexanderPL/AssetBoard/issues/131)) ([963f0c1](https://github.com/LexanderPL/AssetBoard/commit/963f0c16ab800b674e3888f82ed2f53d4500cead))


### Documentation

* **specs:** add F6.11 risk tiers and target allocation ([#132](https://github.com/LexanderPL/AssetBoard/issues/132)) ([c84eeb6](https://github.com/LexanderPL/AssetBoard/commit/c84eeb6bc622f3fcacf2468cf5ef8fadc28c548b))

## [0.2.1](https://github.com/LexanderPL/AssetBoard/compare/v0.2.0...v0.2.1) (2026-10-19)


### Features

* **auth:** lower the minimum password length to 8 ([#107](https://github.com/LexanderPL/AssetBoard/issues/107)) ([d83de3d](https://github.com/LexanderPL/AssetBoard/commit/d83de3d9d69a33cbd66b1a198a8e47adf901f198))
* **categories:** give every new workspace the suggested categories automatically ([#118](https://github.com/LexanderPL/AssetBoard/issues/118)) ([eb82693](https://github.com/LexanderPL/AssetBoard/commit/eb82693aeac70e309cdb322574293d3bb34aa568))
* **db:** log one line when startup migrations apply ([#104](https://github.com/LexanderPL/AssetBoard/issues/104)) ([1b3407c](https://github.com/LexanderPL/AssetBoard/commit/1b3407cd2802c309f5e790a99135759e131cd73d))
* **invitations:** require an email address for every new invitation ([#116](https://github.com/LexanderPL/AssetBoard/issues/116)) ([4d028ad](https://github.com/LexanderPL/AssetBoard/commit/4d028addd3c80ff64a0709f887af245394d2f86b))
* **ledger:** add budget lines (planned values), plan copy and the auto-copy setting (F2.3 part A) ([#117](https://github.com/LexanderPL/AssetBoard/issues/117)) ([d7f0ec9](https://github.com/LexanderPL/AssetBoard/commit/d7f0ec9947373f29491d4922a2c00e282d6e0ac3))
* **ledger:** add categories with inline edit, reorder, archive and seed set (F2.1) ([#108](https://github.com/LexanderPL/AssetBoard/issues/108)) ([166b010](https://github.com/LexanderPL/AssetBoard/commit/166b010ba6f3be7ac27cc9e01d3c695644498606))
* **ledger:** add month pages with navigation, closing and the closed-month guard (F2.5) ([#109](https://github.com/LexanderPL/AssetBoard/issues/109)) ([403ff2d](https://github.com/LexanderPL/AssetBoard/commit/403ff2d96014409abf0a05a29c0d5109110bc39a))
* **ledger:** add month-page transaction entry with fast keyboard entry, autocomplete and undo (F2.2 part B) ([#115](https://github.com/LexanderPL/AssetBoard/issues/115)) ([750c18b](https://github.com/LexanderPL/AssetBoard/commit/750c18b586b9b685fa099444f2b0878102c61419))
* **ledger:** add the transactions model and service, base-currency lock and closed-month warning (F2.2 part A) ([#113](https://github.com/LexanderPL/AssetBoard/issues/113)) ([f0339d1](https://github.com/LexanderPL/AssetBoard/commit/f0339d1b35306a59025e11263063e4eca3ea1ef6))
* **ledger:** edit planned values in the month summary, copy the plan, auto-copy on open (F2.3 part B) ([#121](https://github.com/LexanderPL/AssetBoard/issues/121)) ([e35b4f5](https://github.com/LexanderPL/AssetBoard/commit/e35b4f5425b0b5ec49f68d9d2ed49e99ef815717))
* **ledger:** filter the month's transactions by a summary category (F2.4 part B) ([#125](https://github.com/LexanderPL/AssetBoard/issues/125)) ([a8846df](https://github.com/LexanderPL/AssetBoard/commit/a8846dfecb5f837a6f52c613f2f20783e4c15960))
* **ledger:** month summary with actuals, differences and KPIs (F2.4 part A) ([#124](https://github.com/LexanderPL/AssetBoard/issues/124)) ([ad786a8](https://github.com/LexanderPL/AssetBoard/commit/ad786a8c8f44f310a6c9afacaa47570e3c44b775))
* **ledger:** transaction search, CSV export and bulk recategorize (F2.6) ([#126](https://github.com/LexanderPL/AssetBoard/issues/126)) ([0f8ce10](https://github.com/LexanderPL/AssetBoard/commit/0f8ce1089fa1e73dc621b8b3735fb983148f61eb))
* **ui,auth:** neutral colour tokens, fixed select arrows, and enumeration-safe separate sign-in messages ([#114](https://github.com/LexanderPL/AssetBoard/issues/114)) ([fce2606](https://github.com/LexanderPL/AssetBoard/commit/fce260668ad2cbe88b719842b505b973b4a332eb))
* **workspaces:** self-service workspace creation with an instance setting (pre-release A3) ([#123](https://github.com/LexanderPL/AssetBoard/issues/123)) ([0f9156a](https://github.com/LexanderPL/AssetBoard/commit/0f9156a09629d885780e59ecc97b20e42ae3fd8e))


### Bug Fixes

* **ui:** settle HTMX swaps at once so new rows are wired and focused before input ([#119](https://github.com/LexanderPL/AssetBoard/issues/119)) ([8c59902](https://github.com/LexanderPL/AssetBoard/commit/8c59902418eebb901de9c52f08475055ac311eeb))


### Documentation

* **specs:** replace the Excel importer with a workspace archive for export, import and restore (M4) ([#120](https://github.com/LexanderPL/AssetBoard/issues/120)) ([e4cbebe](https://github.com/LexanderPL/AssetBoard/commit/e4cbebe2ba2ea8b0ea93c31318a531450cc0692e))
* write up the post-1.0 backlog and reword the published-image intro ([#105](https://github.com/LexanderPL/AssetBoard/issues/105)) ([d7413f4](https://github.com/LexanderPL/AssetBoard/commit/d7413f440022f4f43a4ff123a5465662dd8d1c07))

## [0.2.0](https://github.com/LexanderPL/AssetBoard/compare/v0.1.0...v0.2.0) (2026-10-14)


### Features

* **auth:** add instance administration of user accounts (F1.5 part B) ([#100](https://github.com/LexanderPL/AssetBoard/issues/100)) ([0593062](https://github.com/LexanderPL/AssetBoard/commit/05930624e7beb0037c2ec323fbd057bf1d6da8d3))
* **auth:** add OIDC client, account mapping and password-confirmed linking (F1.3 part A) ([785e15e](https://github.com/LexanderPL/AssetBoard/commit/785e15e9e58a94618323c8c003c6750c97166c3b))
* **auth:** add OIDC sign-in pages, break-glass login and provider logout (F1.3 part B) ([#96](https://github.com/LexanderPL/AssetBoard/issues/96)) ([634593f](https://github.com/LexanderPL/AssetBoard/commit/634593f9919b5c0826b0dccb59305d4b31182d01))
* **auth:** add proxy auth settings, TCP peer capture and shared account mapping (F1.4 part A) ([#97](https://github.com/LexanderPL/AssetBoard/issues/97)) ([3b12b56](https://github.com/LexanderPL/AssetBoard/commit/3b12b56f1aac9fb1c350a318a128d7a19979fe26))
* **auth:** add proxy sign-in routes, proxy-bound sessions and proxy-auth guide (F1.4 part B) ([#98](https://github.com/LexanderPL/AssetBoard/issues/98)) ([3fcb2e8](https://github.com/LexanderPL/AssetBoard/commit/3fcb2e85e8a863499f3a177a16f3b2dd618a660a))
* **auth:** add setup, sign-in and account pages with CSRF and access gate (F1.1 part B2) ([fcf6814](https://github.com/LexanderPL/AssetBoard/commit/fcf6814c1f4ee663d998a48df9f9cab5b3a63b87))
* **auth:** add the audit log page (F1.5 part C) ([#101](https://github.com/LexanderPL/AssetBoard/issues/101)) ([05cf5dc](https://github.com/LexanderPL/AssetBoard/commit/05cf5dca492b54c05672287e87e18e57e124e8ae))
* **auth:** add the profile page with linked sign-in methods (F1.5 part A) ([#99](https://github.com/LexanderPL/AssetBoard/issues/99)) ([d09a700](https://github.com/LexanderPL/AssetBoard/commit/d09a700dc8f8645e5a2a756dc3b38700cf03867c))
* **auth:** add throttle reservations, hash concurrency cap and CSRF primitives (F1.1 part B1) ([2b79af5](https://github.com/LexanderPL/AssetBoard/commit/2b79af5338122d5ba8698dde7b6174d0f41961f8))
* **auth:** F1.1 PR A — identity models, local auth services and admin CLI ([698ee69](https://github.com/LexanderPL/AssetBoard/commit/698ee69654c2ca265803c36a2192a1250ec691fd))
* **workspaces:** add request Context, role guards, scoped repositories and tenant-isolation test (F1.2 part A) ([#90](https://github.com/LexanderPL/AssetBoard/issues/90)) ([6fbc55f](https://github.com/LexanderPL/AssetBoard/commit/6fbc55f763678b3d44e89f132590aa2638a550ff))
* **workspaces:** add single-use invitation links with email lock and invitation-only sign-up (F1.2 part B2) ([#92](https://github.com/LexanderPL/AssetBoard/issues/92)) ([9aff5f3](https://github.com/LexanderPL/AssetBoard/commit/9aff5f39802ef75721d6a17fc9eb38df6a9f75af))
* **workspaces:** add workspace switcher, settings and members pages with last-owner rule (F1.2 part B1) ([#91](https://github.com/LexanderPL/AssetBoard/issues/91)) ([bb1344f](https://github.com/LexanderPL/AssetBoard/commit/bb1344f182cafd4406d624409b91307403a429d1))


### Bug Fixes

* **web:** send no Referer on subresources of pages that can carry an invitation token ([10a844d](https://github.com/LexanderPL/AssetBoard/commit/10a844dd744111d68253942916dd2d4e227ab04f))


### Documentation

* add the 0.1.0 to 0.2.0 upgrade guide ([#102](https://github.com/LexanderPL/AssetBoard/issues/102)) ([13353f9](https://github.com/LexanderPL/AssetBoard/commit/13353f9bcaf43a95dd74e35e6e925bf20fe43ac5))
* **specs:** move F1.6 TOTP to the post-1.0 backlog ([a06b74b](https://github.com/LexanderPL/AssetBoard/commit/a06b74bc5b41d22309bb7fe85003f5356b4362ac))

## 0.1.0 (2026-10-10)


### Features

* add application foundation and configuration ([54c1276](https://github.com/LexanderPL/AssetBoard/commit/54c12769619be59910f98ad3ba992c0a80f792cf))
* add database foundation and money types ([a126310](https://github.com/LexanderPL/AssetBoard/commit/a12631057086bda5d529049c541c33e1433c9e8f))
* add Docker deployment and release automation ([#6](https://github.com/LexanderPL/AssetBoard/issues/6)) ([d2ecb13](https://github.com/LexanderPL/AssetBoard/commit/d2ecb13f63016980427ca579f0a5c193a59d6071))
* add repository scaffold and tooling ([#1](https://github.com/LexanderPL/AssetBoard/issues/1)) ([a7894f0](https://github.com/LexanderPL/AssetBoard/commit/a7894f024476067e376239920138fa4b3172911b))
* **web:** implement F0.4 UI shell, i18n, and dev server ([e69e47c](https://github.com/LexanderPL/AssetBoard/commit/e69e47c87c334242275b656a92c7cd11ef127d87))


### Documentation

* Add specs ([956dd24](https://github.com/LexanderPL/AssetBoard/commit/956dd24420046207c00488b0b5d029b2679eee71))
* refine F0.6 governance and deployment documentation ([ef1336e](https://github.com/LexanderPL/AssetBoard/commit/ef1336e8a48466dd81860bd9e3530600cba09d26))
