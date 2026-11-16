# board-sync

Keeps the GitHub Project **Lavoro** (users/MihaelaAghirculesei/projects/2) in sync with my repositories, every hour:

- adds PRs and issues that are not on the board yet (open ones go to *Kann warten*),
- fills Status, Projekt, Typ, Offen, Abgeschlossen and Anmerkung,
- moves closed items to *Erledigt* (bots: *Erledigt – Updates*) with the closing date,
- renumbers *Reihenfolge* (done groups newest first).

Superseded bot PRs (closed without merge) are skipped. *Review* is never filled in automatically.

## Setup

Secret `BOARD_TOKEN`: classic personal access token with the `project` and `repo` scopes
(fine-grained tokens cannot access user-owned projects).

## Run by hand

Actions → *Sync board* → *Run workflow* (optional `since` date), or locally:

```sh
python sync.py --since 2026-11-01 --dry-run
```
