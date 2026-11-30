# MeritX Tender Desk

Live at **https://tenders.meritxsc.com/**. Official notices replaced the fictional prototype on 17 November 2026. The main-domain `/tenders` and `/tenders/` routes remain retired and return 404.

**Prepared on development, not deployed:** individual team login and an automatic seven-day Dawn/Jang/Express newspaper pilot. No uploads, paid subscriptions or AI APIs. See [the pilot runbook](../../docs/tender-newspaper-pilot.txt) for provisioning, access checks, free OCR setup, scheduling and the measured limitations. The deployed release described below remains unchanged until the required production release. The new API fails closed without its private team store; its catalog and evidence require sign-in. Use `node --test api/*.test.cjs` for all API/access tests and install `engine/newspaper-requirements.txt` for the newspaper parser suite.

## Coverage and matching

The daily collector also checks Federal PPRA's public tender listings and selects up to 120 active detail pages, prioritizing Lahore and MeritX service keywords. Official advertisement PDFs are linked from the issuing agency's PPRA record. These can include newspaper clippings and publication-ready ad copies. The dashboard's advertisement filter shows this evidence. Exact EPADS references are merged when deadlines agree. Conflicting deadlines keep both records and display a warning. Failed checks retain previously collected evidence.

This connector scans up to 40 listing pages and reports its detail-check limit in Sources. Full newspaper/edition coverage requires publisher or aggregator access. Direct e-paper scans, OCR and comprehensive Punjab newspaper coverage are still pending. Existing Punjab departmental notices remain available. No publisher name or edition is inferred from an advertisement filename.

Federal EPADS public open procurement listings and recent Punjab Information Technology Board notices are connected. Punjab's central procurement portal is currently unreachable from hosting; its availability is checked, but its notices are not represented as collected. PITB coverage is limited to recent departmental notices, up to 20 pages, stopping after three wholly expired pages. Older long-running opportunities can require a source check. Newspapers are not connected yet. Source status, last success and record provenance are visible in the dashboard.

On development, the daily collector also reads Pakistan procurement listings from Islamic Relief Pakistan, Shifa Foundation and IOM Pakistan. The **Buyer type** filter selects Government, NGOs or UN agencies. Select **All collected notices** to include notices outside MeritX service areas. Open a notice to see its issuer and official links, and select **Pursue** to start a bid review. UN coverage is limited to IOM Pakistan's country-office notices. Islamic Relief's table does not publish closing dates, so verify them in the tender packs. Source errors retain the last successful records.

The **Private sector** filter includes K-Electric's public supplier tenders, LUMS tender notices and the University of Lahore's IT vendor registration invitation. Sort by deadline, newest publication or buyer type. Where available, notice details show the original documents, procurement contact and its source, and supplier portal. **Track buyer** opens an account form prefilled from that evidence or opens the existing account. The Sources view also links to buyer directories and vendor portals for manual research.

The BrightSpyre connector checks the first page of its public Tender category. It requires procurement wording as well as the category label and links to the original post. Use **All collected notices** to see categories beyond MeritX service areas. Posts with unclear buyer types remain under **All buyer types**.

LUMS collection checks up to 16 public tender PDFs for publication and submission dates, using up to three pages per document. A failed document check retains the last verified dates for the same linked file. K-Electric publishes expiry dates without times on its supplier listing. University of Lahore records are labeled as vendor registration. Install the updated Python requirements before deploying this collector.

Service matches use explainable title keywords for equipment, networking, CCTV, software and IT support. Electricity-grid networks and railway computer-based interlocking are excluded from these ordinary IT rules. A match is not an eligibility decision or a win prediction. Lahore in the title is distinguished from a buyer located in Lahore; buyer location does not establish the delivery site. Missing deadline times are not guessed.

Company details, tenant accounts, shared shortlists, subscriptions and eligibility checks are deferred. The current shortlist stays in each browser. The catalog is publicly readable; search-indexing exclusions are not access controls. See `docs/tender-platform-plan.txt` for newspaper intake and the commercial product plan.

## Shared bid reviews

On development, select **Pursue** in a tender’s details to create a shared review. **Pursuits** reopens reviews even after a notice leaves the feed. The signed-in teammate who first pursues a tender is its recorded owner. Members can record requirements with page or clause references, add evidence notes and follow-up actions, and save a Bid, Hold or No bid decision with a reason. If the feed still carries the notice, the drawer displays its current deadline and source links.

The app creates `pursuits/reviews.sqlite3` next to the private team-store file on first use. Keep the directory writable by the app account and outside document roots. Retain and back up this database independently of the feed. The Node 22 runtime needs built-in `node:sqlite` support. For the container, persist the writable `/private` directory containing `team.json` and the pursuit store.

## Buyer accounts

On development, **Accounts → Add account** creates a shared private record for a company, NGO or UN agency. Record the procurement contact, vendor portal and registration status, then add the next action and follow-up date. Accounts are sorted by follow-up date. **Follow-ups due** includes dates through today in Pakistan time. The signed-in teammate who creates an account is recorded as its owner.

The app creates `accounts/accounts.sqlite3` next to the private team store on first use. Persist and back up this database alongside bid reviews. The app's authenticated Node release includes `api/accounts.cjs`, `api/private-db.cjs` and `assets/accounts.js`. The three new notice sources run through the existing Python collector and use its existing schedule.

## Buyer Directory

Search for a company, alias, sector or listed location and filter by sector, company type and procurement access. Each profile links to a source confirming Pakistan operations and the company's published supplier route. Pakistan procurement, group-wide supplier resources and general company contacts have distinct labels. **Track buyer** opens the existing account or prefills a new shared account for registration and follow-up.

The inaugural directory is a manually verified snapshot in `data/buyers.json`. Add or update entries there after checking the Pakistan operation and supplier links. Update `verifiedOn` when rechecking the directory. Include `data/buyers.json` in the private Node application root alongside `api/` and `assets/`. The read-only `/api/buyers` endpoint requires a team session.

## Public application and private collector

The current live release serves `index.html`, `assets/` and `/api/tenders` from the private Node application root at `~/meritx-tender-web/releases/9d5ac48/`. The subdomain document root contains routing/security configuration only. `/api/tenders.php` is retired. Fonts and Lucide, including their licenses, are self-hosted. The browser loads the snapshot on opening and refreshes it every five minutes while visible; it never launches a crawl.

Install `engine/collector.py` outside the document root at `~/.meritx-tender-engine/collector.py`, using the Python 3.13 virtual environment at `~/.meritx-tender-engine/venv/` with `engine/requirements.txt`. Private state lives under `~/.meritx-tender-engine/data/`: `tenders.sqlite3` holds stable IDs, first/last seen dates, source health and observed amendments; `feed.json` is the atomically published public snapshot; `raw/` holds source responses for 14 days. Project credentials, collector code, databases, raw responses and documentation must never be uploaded into the public document root.

Crawler policies are checked, requests are paced and bounded, and TLS verification stays enabled. There is no login, paywall bypass or search-engine scrape. Failed source collection retains previous records. Exact deadlines are read from source dates, bidding documents or the official EPADS countdown Unix timestamp without executing source JavaScript. Date-only notices keep their time unknown.

## Daily schedule and checks

The hourly Spaceship job invokes the official collector with `--scheduled`. The collector runs at **06:00 Asia/Karachi**. The [pilot runbook](../../docs/tender-newspaper-pilot.txt) describes the hourly trigger and Pakistan-time checks for official and newspaper collection.

Administrators can use **Collect now** to launch the same Python collector against the live feed directory without the cron invocation’s `--scheduled` time gate. The collector’s existing file lock prevents overlapping runs. The dashboard reports progress and reloads the published feed when the run completes. **Refresh feed** reloads the current snapshot.

The Node process uses `~/.meritx-tender-engine/venv/bin/python` and `~/.meritx-tender-engine/collector.py` by default. Set `MERITX_COLLECTOR_PYTHON` and `MERITX_COLLECTOR_SCRIPT` to the cron executable and script if they live elsewhere. The feed path must end in `feed.json`, and the collector account needs write access to that directory. The Collect now control is unavailable when its interpreter or script is missing.

```sh
# Hosting: run manually
~/.meritx-tender-engine/venv/bin/python ~/.meritx-tender-engine/collector.py --data-dir ~/.meritx-tender-engine/data

# Local: after installing the pinned dependencies in a private environment
python3 -m unittest discover -s prototypes/tender-desk/engine -p 'test_*.py' -v
node --check prototypes/tender-desk/assets/dashboard.js
```

Nine tests cover source parsing, relative versus exact deadlines, official countdown timestamps, date-only notices, location provenance, false-positive contexts, untrusted URLs, stable IDs, amendments and last-good retention. Browser checks cover actual official records, Punjab filtering, saving, source health, empty results and 320px/1024px layouts.

## Node.js application

The application runs the dashboard and `/api/tenders` on one origin with Node.js 22, using built-in HTTP, filesystem and compression libraries with no npm runtime dependencies. The CommonJS startup file `app.cjs` calls `listen()` once for the host's reverse port binding. Marketing-site enquiry PHP is a separate application. API startup never starts the collector. Collection continues as a separate daily Python process, publishing an atomic snapshot.

The API caches the public projection and its gzip representation until the snapshot changes, supports GET/HEAD and conditional ETags, and marks data stale after 36 hours even if the file is unchanged. Weak ETags identify equivalent JSON across encodings because LiteSpeed can transform upstream gzip into identity responses. Missing or corrupt snapshots return 503 without exposing paths. `/healthz` checks process liveness; `/readyz` checks the snapshot and reports staleness. Only the dashboard and `assets/` are served as files. Collector code, databases and raw source material are not public routes.

Use Node.js 22 or newer. From the repository root:

```sh
npm ci --prefix prototypes/tender-desk
npm run build --prefix prototypes/tender-desk
# Set this to an existing public snapshot; a page visit does not create one.
MERITX_FEED_PATH=/absolute/private/path/feed.json node prototypes/tender-desk/app.cjs
```

The frontend build creates `assets/tender-details.bundle.js` for the HeroUI
detail drawer and `assets/heroui.bundle.css` for its component styles. Include
both generated assets when packaging a release. Node serves them directly.

Open `http://127.0.0.1:8053/`. To collect locally, install `engine/requirements.txt` in a private Python environment and run `engine/collector.py --data-dir /absolute/private/path`, following the source-access policies above. Tests use synthetic fixtures and make no external collection requests:

```sh
node --test prototypes/tender-desk/api/server.test.cjs
.private/tender-api-venv/bin/python -m unittest discover -s prototypes/tender-desk/engine -p 'test_*.py' -v
```

Ten API tests cover projection, compression, conditional responses, atomic refresh, stale transitions, invalid feeds, private paths, symlinks and concurrent requests. CI runs these and the nine collector tests.

## Deployment requirements and cutover

Verified on 17 November 2026 through read-only account queries: CloudLinux Python Selector and Node Selector both report `selector_enabled: true` and `passenger_active: true`. Python 3.13.18 and Node 22.23.5 are enabled; a short-lived Node 22 HTTP server returned 200 on loopback and exited. cPanel's separate `passengerapps` feature is disabled, which does not disable the CloudLinux selectors. The account has limits of one CPU equivalent, 2 GiB RAM, 20 entry processes and 200 total processes at inspection. The live subdomain returns HTTPS 200 with a valid certificate.

The Node app passed all ten API tests in a temporary private directory on this hosting account. Its startup file served the live 1,157-record snapshot over loopback. The app was then registered on the existing subdomain with no DNS change, and public health, readiness and API requests returned 200. The host runs the app as an account-owned `lsnode` process. The selector's restart action touches `tmp/restart.txt`; at inspection it did not replace the running PID. Controlled SIGTERM of the single process verified by account UID and full application path caused LiteSpeed to spawn a new PID, with readiness restored. Never stop unrelated Node processes or the shared web server. Future releases must verify actual process replacement rather than relying solely on the selector's success message.

The supported current-host path is **Node.js via CloudLinux/Passenger + the existing Python collector**. Spaceship documents Node app registration, version selection, custom subdomains, environment variables and restart controls: https://www.spaceship.com/knowledgebase/setup-nodejs-application-spaceship-hosting/. Passenger owns the public socket; do not expose port 8053, add a port to DNS, or start an unmanaged background server. CommonJS avoids Passenger's module-loader compatibility constraints.

Python Selector's ordinary hosting interface is WSGI, whereas FastAPI/Uvicorn requires ASGI. Installing Uvicorn alone does not add domain routing or restart supervision. Native Uvicorn hosting on this shared plan is not established. References: https://docs.cloudlinux.com/cloudlinuxos/cloudlinux_os_components/#python-selector and https://fastapi.tiangolo.com/deployment/manually/. FastAPI would need a provider-approved ASGI route or another host. Hyperlift supports containers and custom domains, but its published terms currently reserve persistent storage for OpenClaw templates; it is not a drop-in persistent SQLite/worker home. Reference: https://www.spaceship.com/legal/vps-and-hyperlift-terms-of-service/.

After an explicit production release request:

1. Follow the repository's development-to-main release rule, with passing validation. The marketing workflow excludes tenders and does not perform this subdomain cutover.
2. Stage the authenticated app files listed in the pilot runbook in a private versioned application directory outside all document roots. Include `api/collection.cjs` with the Node runtime. No runtime npm install is needed. Keep collector state and the team store in the private engine directory.
3. Back up the current subdomain files and configuration privately. Record the old app mapping for rollback. Keep SQLite and collector backups separate.
4. In **Setup Node.js App**, use Node 22 in Production mode, application root pointing at that private release, URL `tenders.meritxsc.com` with root URI `/`, startup file `app.cjs`. Set the full environment from the pilot runbook, including `MERITX_TEAM_PATH` and `MERITX_PUBLIC_ORIGIN`. Use the same account UID and bootstrap the administrator before starting the app.
5. Preserve the subdomain's existing DNS and TLS. Preserve HTTPS redirect and public security headers, but retain the app manager's generated Passenger directives. Move the obsolete public index/assets/PHP files to the private release backup so stale static files cannot shadow the Node routes. The private app serves the new UI and assets. Verify manager registration on this specific subdomain; that public mapping has not been exercised by the loopback tests.
6. Restart through the app manager. Check public `/healthz`, the redirect to `/login` and anonymous API denial. Check authenticated `/readyz`, catalog GET/HEAD, gzip, conditional ETags, actual source data and browser filters. Verify that private paths and the old PHP endpoint stay inaccessible, and `/tenders/` on the main domain returns 404. Confirm actual process replacement. If checks fail, follow the pilot rollback guidance before restoring the previous app mapping.
7. Follow the pilot runbook for replacing the official cron entry, starting newspaper collection after login is verified, and confirming natural scheduled firings.

The optional Dockerfile is a portable web-only candidate, not locally Docker-tested or needed for Spaceship shared hosting. Build its context from this directory. It uses Node 22 and port 8080 as the unprivileged `node` user (UID 1000). Mount only a public `feed.json` read-only at `/data/feed.json`, with suitable ownership. A separate Python worker must publish updates; this image does not contain Python or worker state. Cross-host deployment needs an explicit snapshot transfer mechanism and durable storage, not just a local bind mount.

## Recovery

The pre-Node public files, original configuration and consistent SQLite backup are at `~/.meritx-tender-releases/before-node-9d5ac48-20261117T164300Z/`; code snapshot `f835bcf392fb14427827159e1d16854b5c84102a`. The displaced public directory is `~/.meritx-tender-releases/node-docroot-9d5ac48/`, but its configuration already contains Node routing. For a full PHP rollback, unregister the Node app mapping and restore the original `public/` backup, including its `.htaccess`. Keep the Python collector job running. Do not overwrite current SQLite state with the older backup unless deliberately rolling back data.

The pre-live UI snapshot is `b5ec971af0dd74bd7ee0dc8462364e1e8df88f37`. The previous public directory is retained privately at `~/.meritx-tender-releases/before-live-feed-20261117/`. Restoring public files does not restore SQLite data or disable the separate collector job; handle those separately if rolling back the integration. The marketing site's release workflow does not deploy this subdomain.

The original subdomain was connected through Spaceship Hosting Manager using the existing hosting slot and included FreeSSL; Spaceship added its A record. Direct cPanel subdomain creation is disabled by the platform. HTTP redirects to HTTPS. Keep this application separate from the main website.
