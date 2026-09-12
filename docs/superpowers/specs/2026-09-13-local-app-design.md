# The local app: a private front end for the export and the analysis

Status: design. Citation source for the `runner_app` package — the launcher's
loopback refusal, the session guard, the credential custody rule, and the
job model that carries the multi-factor prompt into a web page.

Parent specs:

- `2026-07-12-garmin-data-export-design.md` (what the export fetches and where
  it puts it)
- `2026-09-03-report-and-insights-design.md` (the self-contained report this
  app serves)

## The problem

Both packages ship as command-line tools. To use them a runner has to install a
Python toolchain, create a virtualenv, write a `.env` file containing their
Garmin password in plain text, and remember four subcommands with eleven flags
between them. The reports they produce are good; almost nobody will get far
enough to read one.

The obvious fix is "make it an app". The question this spec answers is *which
kind of app*, because the honest answer is constrained almost entirely by one
fact about Garmin.

## Finding 1: Garmin has no consumer authorisation flow, and that decides the
architecture

Garmin Connect has no OAuth for individual users. `garminconnect==0.2.25`
signs in the way a browser does: e-mail, password, and an MFA code when the
account asks for one. There is no scoped token a user could grant to a third
party and revoke afterwards, and no way to read one person's history without
holding the credential that also lets you change their account.

That rules out the hosted option on its own. A website doing this work would
have to:

1. collect the user's **Garmin account password** — the credential, not a
   delegated token — and keep it long enough to sync on a schedule;
2. store the exported data, which is heart rate, heart-rate variability, sleep,
   stress and GPS traces. Under the GDPR that is Article 9 special-category
   data; under Singapore's PDPA it is the kind of personal data whose breach is
   notifiable. Both frameworks apply to a hobby project exactly as they apply
   to a company;
3. become a single target holding many runners' credentials and locations —
   a home address is legible from the start point of a month of morning runs.

None of those three is solvable by being careful. They are properties of the
shape, so the shape is wrong.

**Decision: the app is local.** It runs on the user's machine, talks to Garmin
as the user, writes to the user's disk, and has no server component at all.

## Finding 2: "local" does not have to mean "native", and should not here

The analysis is numpy, scipy, scikit-learn, pandas and matplotlib, and the
report is already a single self-contained HTML file with inline CSS and inline
SVG. A native UI would mean reimplementing the report in a widget toolkit and
shipping a Python scientific stack inside an app bundle, for no gain.

**Decision: a local web app.** A server bound to the loopback interface, a
single page, and the existing report opened as a page of its own. The user
experience is a browser tab; the trust boundary is the machine.

Rejected alternatives:

| Option | Why not |
|---|---|
| Hosted multi-tenant website | Finding 1 |
| Electron / Tauri shell | Adds a second runtime and a packaging story to gain a window frame. A `pywebview` wrapper can be added later without touching anything below it. |
| Notebook / Streamlit | Both bind `0.0.0.0` by default, neither authenticates, and Streamlit reruns the whole script on every interaction — which here means re-reading 176 stream files. |
| A static page reading local files | Cannot make the Garmin request, cannot run the analysis. |

## Finding 3: binding to loopback is necessary and not sufficient

A server on `127.0.0.1` is unreachable from the network, which handles the
obvious threat and none of the interesting ones. Three remain:

**Any page the user has open can make requests to it.** `http://127.0.0.1:8765`
is a perfectly ordinary origin to a browser. A page on a hostile site can
`fetch` it, submit a form to it, or load it in an image tag. Same-origin policy
stops the attacker *reading* a cross-origin response, but a state-changing
request — "erase everything", "sync now" — needs no response to be read.

**DNS rebinding defeats the origin check.** An attacker points
`rebind.attacker.test` at their own server, serves a page, then re-answers the
DNS query with `127.0.0.1`. The browser now treats requests to the local app as
*same-origin with the attacker's page*, and can read the responses. The packets
arrive at the local server looking legitimate. The defence is not at the socket
layer: it is that the request carries `Host: rebind.attacker.test`, and the
server refuses any `Host` that is not a loopback name.

**Another local process can guess the port.** There are about twenty plausible
ports and a loop finds the right one immediately.

**Decision: four defences, in `runner_app.security`.**

1. **A session token**, minted fresh at every start, delivered once in the URL
   the launcher prints, then moved into an `HttpOnly`, `SameSite=strict`
   cookie and stripped from the address bar by a redirect. Regenerating per
   start means a token left in shell history opens nothing later.
2. **A `Host` allow-list** — `127.0.0.1`, `localhost`, `::1`, with or without a
   port, and nothing else. This is the rebinding defence, and it is checked
   before authentication so it cannot be bypassed by a stolen cookie.
3. **A token header on every mutating request.** `SameSite=strict` already
   withholds the cookie cross-site, so this is belt and braces — but it is the
   defence that does not depend on the browser implementing SameSite the way we
   expect. A cross-site form can forge a cookie-bearing POST; it cannot set
   `X-Session-Token`.
4. **A content-security policy of `default-src 'none'`**, widened only to
   `'self'` plus inline *styles* — which the self-contained report needs and
   inline script does not. The report therefore cannot make a network request
   even if a future chart gained one.

The token is compiled into `/app.js` rather than read from the cookie, because
the cookie is `HttpOnly` and should stay that way. That route is itself
cookie-gated, and `SameSite=strict` means a cross-site `<script src>` arrives
without the cookie and is refused — so the token cannot be harvested by
including the script.

## Finding 4: the password must not live in a file this app controls

The CLI reads `GARMIN_EMAIL` / `GARMIN_PASSWORD` from a `.env` file. That is
a plaintext password on disk, readable by every process running as the user,
and easy to commit by accident.

**Decision: `runner_app.credentials` writes to the OS keychain** — Keychain
Access, Secret Service or Credential Locker, via `keyring` — and nowhere else.
If no keychain backend exists, the app **refuses to store the password** rather
than falling back to a file of its own; the user is told to use the
environment, which at least is their own decision rather than ours.

The environment remains a *read* fallback, because that is what the CLI has
always used and breaking it would strand existing users. It is reported to the
UI as the weaker source, by name, so the page can say so.

Garmin's OAuth tokens continue to be cached in `~/.garmin_export` by the export
package. That is deliberate: a cached session means the password is read
rarely, which is the point of storing it well.

## Finding 5: the multi-factor prompt is the only thing that does not port

`garmin_export.auth.get_client` takes `mfa_prompt`, defaulting to `input`. On a
command line that blocks the process until the user types. In a web app there
is no process to block — the request that started the sync returned long ago.

**Decision: one background job at a time, and the prompt is a gate on it.**
`runner_app.jobs.JobRunner` runs the task on a worker thread;
`JobRunner.request_mfa` is passed in place of `input`, moves the job to the
`awaiting_mfa` state and parks the worker on a `threading.Event` with a
five-minute timeout. The page polls, sees the state, shows a field, and
`submit_mfa` releases the worker. A timeout fails the job with a sentence
rather than hanging a thread forever.

Polling, not server-sent events: there is exactly one client, on the same
machine, and a poll every 900 ms removes an entire class of
connection-lifecycle bugs for a latency cost nobody can perceive.

One job at a time is a correctness requirement, not a simplification. Two
concurrent syncs would race on the watermark file; a sync and an analysis would
race on the CSVs the analysis is reading.

## Finding 6: erasure has to be real, and has to be one operation

An app that holds special-category data must be able to give it back and
destroy it. That is only auditable if everything the app writes is in places
the app can enumerate.

**Decision: three locations, all removable.** The data directory (the export,
the reports and the companion CSVs), the sync watermarks, and the cached Garmin
tokens — plus the keychain entry, on request. `tasks.erase` deletes all four
and returns what it removed and what it could not; `tasks.archive` zips the
first for the user to keep. Nothing is retained, and there is no telemetry to
retain it in.

## What this layer must not do

- **It must not import the science.** `runner_app.tasks` calls
  `garmin_export.cli.run_pull`, `running_analysis.cli.run_analysis` and
  `running_analysis.cli.run_race`, and nothing else. No thresholds, no
  formatting, no metric decisions. If a number needs deciding, it is decided in
  the package that owns it.
- **It must not change either package's output.** The app is a second way to
  invoke the same functions with the same arguments; the reports it produces
  are byte-identical to the CLI's.
- **It must not grow a hosted mode.** Finding 1 does not expire. The launcher
  refuses a non-loopback `--host` and returns exit status 2.
