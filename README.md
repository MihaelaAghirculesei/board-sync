# board-sync

Keeps the GitHub Project **Lavoro** (users/MihaelaAghirculesei/projects/2) in sync with my repositories, every hour:

- adds PRs and issues that are not on the board yet (open ones go to *Kann warten*),
- fills Status, Projekt, Typ, Offen, Abgeschlossen and Anmerkung,
- moves closed items to *Erledigt* (bots: *Erledigt – Updates*) with the closing date,
- adds one draft item per open problem and closes it once it is gone:
  Dependabot and code-scanning alerts, failing CI on the default branch,
  workflows disabled for inactivity (high/critical alerts and red CI go to *Sofort*),
- renumbers *Reihenfolge* (done groups newest first).

Superseded bot PRs (closed without merge) are skipped. *Review* is never filled in automatically.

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
