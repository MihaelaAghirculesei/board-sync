"""Keep GitHub Project 2 "Lavoro" in sync with the owner's repositories.

Runs hourly from GitHub Actions. It
  1. adds PRs and issues updated since --since that are not on the board yet,
  2. fills Status, Projekt, Typ, Offen, Abgeschlossen and Anmerkung,
  3. moves closed items to "Erledigt" (bots: "Erledigt - Updates") with a closing date,
  4. renumbers Reihenfolge (done groups newest first; open items without a number go last).

Closed-but-unmerged PRs opened by bots (superseded Dependabot PRs) are not added.
Review is never written: it needs a human-written text.

Usage: python sync.py [--since YYYY-MM-DD] [--dry-run]
Needs the gh CLI and a token with the `project` and `repo` scopes (GH_TOKEN).
"""
import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import time

OWNER = "MihaelaAghirculesei"
PROJECT_NUMBER = 2
DONE, DONE_BOT = "Erledigt", "Erledigt – Updates"
OPEN_STATUSES = ["Sofort", "In Arbeit", "Kann warten", "Blockiert"]

PROJEKT = {
    "alina-moments-photography-2026": "alina", "bfsg-scanner": "bfsg-scanner",
    "birthday-reminder-pro": "birthday-reminder", "chargehub-csms": "chargehub",
    "ChargeHub": "ChargeHub-nuxt", "join-kanban-board": "join-kanban", "n8n-probe": "n8n-probe",
    "normeon-german-technical-rag": "normeon", "Pokedex": "Pokedex", "Portfolio": "Portfolio",
    "El-Pollo-Loco": "El-Pollo-Loco", "MihaelaAghirculesei": "profile", "dineos": "dineos",
    "intelligent-family-calendar": "family-calendar", "secure-notes-lab": "secure-notes-lab",
    "Tic-Tac-Toe": "Tic-Tac-Toe", "todo-api": "todo-api",
}

DRY = False


def gql(query, **variables):
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for k, v in variables.items():
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    for attempt in range(6):
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        if r.returncode == 0:
            out = json.loads(r.stdout)
            if not out.get("errors"):
                return out["data"]
            err = json.dumps(out["errors"])[:500]
        else:
            err = r.stderr.strip()[:500]
        print(f"  retry {attempt + 1}: {err}", file=sys.stderr)
        time.sleep(5 * (attempt + 1))
    raise SystemExit(f"GraphQL failed: {err}")


def mutate(parts):
    """Run mutations in small batches (big batches get HTTP 502)."""
    if DRY:
        return []
    results = []
    for n in range(0, len(parts), 10):
        chunk = parts[n:n + 10]
        data = gql("mutation{" + " ".join(f"a{j}:{p}" for j, p in enumerate(chunk)) + "}")
        results += [data[f"a{j}"] for j in range(len(chunk))]
    return results


def load_project():
    q = """query($owner:String!,$num:Int!){user(login:$owner){projectV2(number:$num){id
      fields(first:50){nodes{... on ProjectV2FieldCommon{id name} ... on ProjectV2SingleSelectField{options{id name}}}}}}}"""
    p = gql(q, owner=OWNER, num=PROJECT_NUMBER)["user"]["projectV2"]
    fields = {f["name"]: f for f in p["fields"]["nodes"] if f}
    return p["id"], fields


def load_items():
    q = """query($owner:String!,$num:Int!,$after:String){user(login:$owner){projectV2(number:$num){
      items(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{id
        fieldValues(first:30){nodes{
          ... on ProjectV2ItemFieldSingleSelectValue{name field{... on ProjectV2FieldCommon{name}}}
          ... on ProjectV2ItemFieldDateValue{date field{... on ProjectV2FieldCommon{name}}}
          ... on ProjectV2ItemFieldNumberValue{number field{... on ProjectV2FieldCommon{name}}}
          ... on ProjectV2ItemFieldTextValue{text field{... on ProjectV2FieldCommon{name}}}}}
        content{__typename ... on DraftIssue{title}
          ... on PullRequest{id title state mergedAt closedAt author{__typename}}
          ... on Issue{id title state closedAt author{__typename}}}}}}}}"""
    items, after = [], None
    while True:
        kw = {"owner": OWNER, "num": PROJECT_NUMBER}
        if after:
            kw["after"] = after
        page = gql(q, **kw)["user"]["projectV2"]["items"]
        for n in page["nodes"]:
            vals = {}
            for fv in n["fieldValues"]["nodes"]:
                if fv and fv.get("field"):
                    vals[fv["field"]["name"]] = next(fv[k] for k in ("name", "date", "number", "text") if k in fv)
            items.append({"id": n["id"], "content": n["content"] or {}, **vals})
        if not page["pageInfo"]["hasNextPage"]:
            return items
        after = page["pageInfo"]["endCursor"]


def search_updated(since):
    q = """query($q:String!,$after:String){search(query:$q,type:ISSUE,first:100,after:$after){
      pageInfo{hasNextPage endCursor} nodes{__typename
        ... on PullRequest{id number title state createdAt mergedAt closedAt author{__typename} repository{name isArchived}}
        ... on Issue{id number title state createdAt closedAt author{__typename} repository{name isArchived}}}}}"""
    found, after = [], None
    while True:
        kw = {"q": f"user:{OWNER} updated:>={since}"}
        if after:
            kw["after"] = after
        page = gql(q, **kw)["search"]
        found += [n for n in page["nodes"] if n and not n["repository"]["isArchived"]]
        if not page["pageInfo"]["hasNextPage"]:
            return found
        after = page["pageInfo"]["endCursor"]


def typ(title, bot):
    t = title.lower()
    if bot or re.match(r"(chore|ci|build|test)[(:!]", t) or t.startswith(("upgrade", "bump")):
        return "Maintenance"
    if re.match(r"(feat|perf)[(:!]", t):
        return "Improvement"
    if re.match(r"(fix|docs|refactor|revert)[(:!]", t):
        return "Change"
    if re.match(r"(add|show|let|explain|mark|keep|scroll|calibrate|measure|support|allow)\b", t):
        return "Improvement"
    return "Change"


def dmy(d):
    return f"{d[8:10]}.{d[5:7]}.{d[:4]}"


def main():
    global DRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=(dt.date.today() - dt.timedelta(days=2)).isoformat())
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    DRY = a.dry_run
    today = dt.date.today().isoformat()

    pid, fields = load_project()

    def opt(field, name):
        return next(o["id"] for o in fields[field]["options"] if o["name"] == name)

    def setv(item_id, field, value):
        f = fields[field]
        if field in ("Status", "Projekt", "Typ"):
            v = f'{{singleSelectOptionId:"{opt(field, value)}"}}'
        elif field in ("Offen", "Abgeschlossen", "Nachkontrolle"):
            v = f'{{date:"{value}"}}'
        elif field == "Reihenfolge":
            v = f"{{number:{value}}}"
        else:
            v = "{text:" + json.dumps(value, ensure_ascii=False) + "}"
        return f'updateProjectV2ItemFieldValue(input:{{projectId:"{pid}",itemId:"{item_id}",fieldId:"{f["id"]}",value:{v}}}){{clientMutationId}}'

    items = load_items()
    on_board = {i["content"].get("id") for i in items}
    updates = []

    # 1-2. add what is missing
    new = []
    for n in search_updated(a.since):
        if n["id"] in on_board:
            continue
        bot = n["author"] and n["author"]["__typename"] == "Bot"
        is_pr = n["__typename"] == "PullRequest"
        closed = n["state"] != "OPEN"
        done = (n.get("mergedAt") if is_pr else n["closedAt"]) or ""
        if closed and (not done or done[:10] < a.since):
            continue  # unmerged PR, or closed before the window
        repo = n["repository"]["name"]
        vals = {"Typ": typ(n["title"], bot), "Offen": n["createdAt"][:10]}
        if repo in PROJEKT:
            vals["Projekt"] = PROJEKT[repo]
        if closed:
            d = done[:10]
            vals.update(Status=DONE_BOT if bot else DONE, Abgeschlossen=d,
                        Anmerkung=f"Fatto – #{n['number']} {'fusa' if is_pr else 'chiusa'} – nessuna dipendenza – {dmy(d)}")
        else:
            vals.update(Status="Kann warten",
                        Anmerkung=f"Aperto – da valutare (aggiunto automaticamente) – Responsabile: Mihaela – {dmy(today)}")
        new.append((n, vals))
        print(f"ADD  {repo}#{n['number']} -> {vals['Status']}: {n['title'][:70]}")

    added = mutate([f'addProjectV2ItemById(input:{{projectId:"{pid}",contentId:"{n["id"]}"}}){{item{{id}}}}' for n, _ in new])
    for (n, vals), res in zip(new, added):
        iid = res["item"]["id"]
        updates += [setv(iid, k, v) for k, v in vals.items()]
        items.append({"id": iid, "content": n, **vals})

    # 3. reconcile items already on the board
    for i in items:
        c = i["content"]
        if c.get("__typename") not in ("PullRequest", "Issue") or c.get("state", "OPEN") == "OPEN":
            continue
        if c["id"] in {n["id"] for n, _ in new}:
            continue
        bot = c["author"] and c["author"]["__typename"] == "Bot"
        want = DONE_BOT if bot else DONE
        d = (c.get("mergedAt") or c["closedAt"])[:10]
        if i.get("Status") != want:
            print(f"MOVE {i.get('Status')!r} -> {want}: {c['title'][:70]}")
            updates.append(setv(i["id"], "Status", want))
            if not (i.get("Status") or "").startswith("Erledigt"):
                merged = c.get("mergedAt")
                updates.append(setv(i["id"], "Anmerkung", f"Fatto – {'fusa' if merged else 'chiusa'} – nessuna dipendenza – {dmy(d)}"))
            i["Status"] = want
        if not i.get("Abgeschlossen"):
            updates.append(setv(i["id"], "Abgeschlossen", d))
            i["Abgeschlossen"] = d

    # 4. renumber
    groups = {}
    for i in items:
        groups.setdefault(i.get("Status"), []).append(i)
    for st, g in groups.items():
        if st in (DONE, DONE_BOT):
            g.sort(key=lambda i: (i.get("Abgeschlossen") or "", -(i.get("Reihenfolge") or 0)), reverse=True)
        elif st in OPEN_STATUSES:
            g.sort(key=lambda i: (i.get("Reihenfolge") is None, i.get("Reihenfolge") or 0))
        else:
            continue
        for k, i in enumerate(g, 1):
            if i.get("Reihenfolge") != k:
                updates.append(setv(i["id"], "Reihenfolge", k))

    print(f"{len(new)} added, {len(updates)} field writes{' (dry run)' if DRY else ''}")
    mutate(updates)


if __name__ == "__main__":
    main()
