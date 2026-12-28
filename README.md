# board-sync

Keeps the GitHub Project **Arbeit** (users/MihaelaAghirculesei/projects/2) in sync with my repositories every two hours during the day (05:41–21:41 Berlin) and once at night, or on demand via *Run workflow*:

- adds PRs and issues that are not on the board yet: every open one, whatever its age (read
  from each repository, because the search index lags behind), and everything closed in the
  last 7 days,
- adds one draft item per open problem and closes it once it is gone:
  Dependabot and code-scanning alerts, failing CI on the default branch,
  workflows disabled for inactivity,
- fills Projekt, Typ, Offen, Abgeschlossen and Anmerkung,
- moves closed items to *Erledigt* (bots: *Erledigt – Updates*) with the closing date,
- renumbers *Reihenfolge* (done groups newest first),
- checks at the end that every open PR and issue is on the board; if one is missing the run
  fails, so GitHub sends a failed-workflow email.

### What is new

Everything a run adds gets the flag **Eingang: Neu**; the view **Neu** shows exactly those items.
Status always holds the real state (open PRs/issues: *Kann warten*; high/critical alerts and red
CI: *Sofort*; other alerts: *Kann warten*; closed: *Erledigt* / *Erledigt – Updates*), so new
items also show up in *Offen*, *Sofort* and *Erledigt*. The next run that adds something clears
the flag of the previous batch first; a run that adds nothing leaves it.

The problem scan covers every repository I own that is not archived (forks only when mapped in `PROJEKT`); repositories not mapped there are filed under *allgemein*. Repositories are scanned in parallel.

Superseded bot PRs (closed without merge) are skipped. *Review* is never filled in automatically.

### Logs

On GitHub Actions the run logs counts only ("12 new, 340 field writes"), never item titles,
repository paths or API errors: the logs of a public repository are public, and the board also
tracks private repositories. Run it locally to see every line.

## Setup

Secret `BOARD_TOKEN`: classic personal access token with the `project` and `repo` scopes
(fine-grained tokens cannot access user-owned projects).

## Run by hand

The board's README links here. Open
[Actions → Sync board](https://github.com/MihaelaAghirculesei/board-sync/actions/workflows/sync.yml),
click *Run workflow* → *Run workflow*. The board is up to date after 1–4 minutes. Or locally:

```sh
python sync.py --since 2026-11-01 --dry-run
```
