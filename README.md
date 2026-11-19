# board-sync

Keeps the GitHub Project **Lavoro** (users/MihaelaAghirculesei/projects/2) in sync with my repositories, every hour:

- adds PRs and issues that are not on the board yet,
- adds one draft item per open problem and closes it once it is gone:
  Dependabot and code-scanning alerts, failing CI on the default branch,
  workflows disabled for inactivity,
- fills Projekt, Typ, Offen, Abgeschlossen and Anmerkung,
- moves closed items to *Erledigt* (bots: *Erledigt – Updates*) with the closing date,
- renumbers *Reihenfolge* (done groups newest first).

### Neu eingegangen

Everything a run adds lands in the status *Neu eingegangen* (view **Neu**), so the latest
additions are always visible in one place. The next run that adds something first moves the
previous batch to its real status: open PRs/issues to *Kann warten*, problems to *Sofort*
(high/critical alerts, red CI) or *Kann warten*, closed items to *Erledigt* / *Erledigt – Updates*.
A run that adds nothing leaves the group as it is. Inside the group, urgent items come first.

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
