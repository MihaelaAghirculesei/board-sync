"""Keep GitHub Project 2 "Lavoro" in sync with the owner's repositories.

Runs hourly from GitHub Actions (or by hand: Actions -> Sync board -> Run workflow). It
  1. finds what is new: PRs and issues updated since --since that are not on the board yet,
     and open problems (Dependabot and code-scanning alerts, failing CI on the default
     branch, workflows disabled for inactivity), one draft per problem, each carrying a
     hidden "board-sync:<key>" marker,
  2. if anything is new, moves the previous batch out of "Neu eingegangen" to its real
     status, then puts the new items there (so that group always shows the latest additions),
  3. fills Projekt, Typ, Offen, Abgeschlossen and Anmerkung,
  4. moves closed items to "Erledigt" (bots: "Erledigt - Updates") and closes problem
     drafts once the problem is gone,
  5. renumbers Reihenfolge (done groups newest first; urgent items first in "Neu eingegangen").

Closed-but-unmerged PRs opened by bots (superseded Dependabot PRs) are not added.
Review is never written: it needs a human-written text.

Usage: python sync.py [--since YYYY-MM-DD] [--dry-run] [--skip-scan]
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
NEW = "Neu eingegangen"  # holds the additions of the latest run that added something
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
        content{__typename ... on DraftIssue{id title body}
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
        ... on PullRequest{id number title state createdAt mergedAt closedAt author{__typename} repository{name isArchived}
          projectItems(first:20,includeArchived:true){nodes{project{number}}}}
        ... on Issue{id number title state createdAt closedAt author{__typename} repository{name isArchived}
          projectItems(first:20,includeArchived:true){nodes{project{number}}}}}}}"""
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


def rest(path):
    """GET a REST endpoint; None when the feature is off or not allowed for this repo."""
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        print(f"  skip {path.split('?')[0]}: {(r.stdout or r.stderr).strip()[:120]}", file=sys.stderr)
        return None
    return json.loads(r.stdout)


SEV = ["low", "medium", "moderate", "high", "critical"]
MARK = re.compile(r"<!-- board-sync:(.+?) -->")


def scan_problems():
    """Return (findings, scanned). findings maps key -> draft spec; scanned holds the
    "kind:repo" prefixes that were read successfully (only those may be auto-closed)."""
    findings, scanned = {}, set()
    for repo, proj in PROJEKT.items():
        meta = rest(f"repos/{OWNER}/{repo}")
        if not meta or meta.get("archived"):
            continue
        base = f"https://github.com/{OWNER}/{repo}"
        branch = meta["default_branch"]

        def add(key, title, url, status, typ_):
            findings[key] = {"repo": repo, "title": f"[{proj}] {title}", "status": status, "typ": typ_,
                             "body": f"Automatisch gefunden von board-sync.\n\n{url}\n\n<!-- board-sync:{key} -->"}

        for kind, label, path, page in (("dependabot", "Dependabot", "dependabot/alerts", "dependabot"),
                                        ("codescan", "Code scanning", "code-scanning/alerts", "code-scanning")):
            alerts = rest(f"repos/{OWNER}/{repo}/{path}?state=open&per_page=100")
            if alerts is None:
                continue
            scanned.add(f"{kind}:{repo}")
            if alerts:
                sevs = [(a.get("security_advisory") or {}).get("severity")
                        or (a.get("rule") or {}).get("security_severity_level")
                        or (a.get("rule") or {}).get("severity") or "low" for a in alerts]
                top = max(sevs, key=lambda v: SEV.index(v) if v in SEV else 0)
                add(f"{kind}:{repo}", f"{label}: {len(alerts)} offene Warnung(en), höchste: {top}",
                    f"{base}/security/{page}", "Sofort" if top in ("high", "critical") else "Kann warten", "Problem")

        runs = rest(f"repos/{OWNER}/{repo}/actions/runs?branch={branch}&status=completed&per_page=100")
        if runs is not None:
            scanned.add(f"ci:{repo}")
            latest = {}
            for run in runs["workflow_runs"]:  # newest first
                if run["event"] != "dynamic":  # skip Dependabot's own update jobs
                    latest.setdefault(run["name"], run)
            for name, run in latest.items():
                if run["conclusion"] in ("failure", "timed_out", "startup_failure"):
                    add(f"ci:{repo}:{name}", f"CI rot auf {branch}: {name}", run["html_url"], "Sofort", "Incident")

        wfs = rest(f"repos/{OWNER}/{repo}/actions/workflows?per_page=100")
        if wfs is not None:
            scanned.add(f"wf:{repo}")
            for w in wfs["workflows"]:
                if w["state"] == "disabled_inactivity":
                    add(f"wf:{repo}:{w['name']}", f"Workflow wegen Inaktivität deaktiviert: {w['name']}",
                        f"{base}/actions", "Kann warten", "Maintenance")
    return findings, scanned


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
    ap.add_argument("--skip-scan", action="store_true", help="only PRs/issues, no alert/CI scan")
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


    def clear(item_id, field):
        return (f'clearProjectV2ItemFieldValue(input:{{projectId:"{pid}",itemId:"{item_id}",'
                f'fieldId:"{fields[field]["id"]}"}}){{clientMutationId}}')

    def is_bot(c):
        return bool(c.get("author")) and c["author"]["__typename"] == "Bot"

    items = load_items()
    on_board = {i["content"].get("id") for i in items}
    updates = []
    findings, scanned = ({}, set()) if a.skip_scan else scan_problems()
    drafts = {}
    for i in items:
        m = MARK.search(i["content"].get("body") or "")
        if i["content"].get("__typename") == "DraftIssue" and m:
            drafts[m.group(1)] = i

    def target(i):
        """Where an item belongs once it leaves "Neu eingegangen"."""
        c = i["content"]
        if c.get("__typename") in ("PullRequest", "Issue"):
            if c.get("state", "OPEN") != "OPEN":
                return DONE_BOT if is_bot(c) else DONE
            return "Kann warten"
        m = MARK.search(c.get("body") or "")
        if m and m.group(1) in findings:
            return findings[m.group(1)]["status"]
        if m and i.get("Abgeschlossen"):
            return DONE
        return "Kann warten"

    # 1. collect arrivals: PRs/issues not on the board yet ...
    new = []
    for n in search_updated(a.since):
        # the board's item listing sometimes leaves items out, so also ask the PR/issue itself
        if n["id"] in on_board or any(p["project"]["number"] == PROJECT_NUMBER for p in n["projectItems"]["nodes"]):
            continue
        bot = is_bot(n)
        is_pr = n["__typename"] == "PullRequest"
        closed = n["state"] != "OPEN"
        done = (n.get("mergedAt") if is_pr else n["closedAt"]) or ""
        if closed and (not done or done[:10] < a.since):
            continue  # unmerged PR, or closed before the window
        repo = n["repository"]["name"]
        vals = {"Status": NEW, "Typ": typ(n["title"], bot), "Offen": n["createdAt"][:10]}
        if repo in PROJEKT:
            vals["Projekt"] = PROJEKT[repo]
        if closed:
            d = done[:10]
            vals.update(Abgeschlossen=d,
                        Anmerkung=f"Fatto – #{n['number']} {'fusa' if is_pr else 'chiusa'} – nessuna dipendenza – {dmy(d)}")
        else:
            vals.update(Anmerkung=f"Nuovo – da valutare (aggiunto automaticamente) – Responsabile: Mihaela – {dmy(today)}")
        new.append((n, vals))
        print(f"ADD  {repo}#{n['number']}: {n['title'][:70]}")

    # ... and problems that are new or came back
    def problem_note(f):
        step = "da sistemare subito" if f["status"] == "Sofort" else "da sistemare"
        return f"Nuovo – {step} (trovato automaticamente) – Responsabile: Mihaela – {dmy(today)}"

    fresh, back = [], []
    for key, f in findings.items():
        i = drafts.get(key)
        if i is None:
            print(f"NEW  {f['title'][:80]}")
            fresh.append(f)
        elif (i.get("Status") or "").startswith("Erledigt"):
            print(f"BACK {f['title'][:80]}")
            back.append((i, f))
        if i is not None and i["content"]["title"] != f["title"]:
            updates.append(f'updateProjectV2DraftIssue(input:{{draftIssueId:"{i["content"]["id"]}",'
                           f'title:{json.dumps(f["title"], ensure_ascii=False)}}}){{clientMutationId}}')

    # 2. arrivals replace the previous batch: last run's items move to their real status
    if new or fresh or back:
        for i in items:
            if i.get("Status") == NEW:
                want = target(i)
                print(f"SORT -> {want}: {(i['content'].get('title') or '')[:70]}")
                updates.append(setv(i["id"], "Status", want))
                if want == DONE and not i.get("Abgeschlossen"):
                    updates.append(setv(i["id"], "Abgeschlossen", today))
                    i["Abgeschlossen"] = today
                i.update(Status=want, Reihenfolge=None)

    # 3. put the arrivals on the board, all in "Neu eingegangen"
    added = mutate([f'addProjectV2ItemById(input:{{projectId:"{pid}",contentId:"{n["id"]}"}}){{item{{id}}}}' for n, _ in new])
    for (n, vals), res in zip(new, added):
        iid = res["item"]["id"]
        updates += [setv(iid, k, v) for k, v in vals.items()]
        items.append({"id": iid, "content": n, **vals})
    made = mutate([f'addProjectV2DraftIssue(input:{{projectId:"{pid}",title:{json.dumps(f["title"], ensure_ascii=False)},'
                   f'body:{json.dumps(f["body"], ensure_ascii=False)}}}){{projectItem{{id}}}}' for f in fresh])
    for f, res in zip(fresh, made):
        iid = res["projectItem"]["id"]
        vals = {"Status": NEW, "Typ": f["typ"], "Offen": today, "Projekt": PROJEKT[f["repo"]], "Anmerkung": problem_note(f)}
        updates += [setv(iid, k, v) for k, v in vals.items()]
        items.append({"id": iid, "content": {"__typename": "DraftIssue", "body": f["body"]}, **vals})
    for i, f in back:
        updates += [setv(i["id"], "Status", NEW), setv(i["id"], "Offen", today),
                    setv(i["id"], "Anmerkung", problem_note(f)), clear(i["id"], "Abgeschlossen")]
        i.update(Status=NEW, Abgeschlossen=None, Reihenfolge=None)

    # 4. close what is done; items in "Neu eingegangen" keep their place until the next batch
    fresh_ids = {n["id"] for n, _ in new}
    for i in items:
        c = i["content"]
        if c.get("__typename") not in ("PullRequest", "Issue") or c.get("state", "OPEN") == "OPEN":
            continue
        if c["id"] in fresh_ids:
            continue
        want = DONE_BOT if is_bot(c) else DONE
        d = (c.get("mergedAt") or c["closedAt"])[:10]
        if i.get("Status") not in (want, NEW):
            print(f"MOVE {i.get('Status')!r} -> {want}: {c['title'][:70]}")
            updates.append(setv(i["id"], "Status", want))
            i["Status"] = want
        if not i.get("Abgeschlossen"):
            merged = c.get("mergedAt")
            updates += [setv(i["id"], "Abgeschlossen", d),
                        setv(i["id"], "Anmerkung", f"Fatto – {'fusa' if merged else 'chiusa'} – nessuna dipendenza – {dmy(d)}")]
            i["Abgeschlossen"] = d
    for key, i in drafts.items():
        prefix = ":".join(key.split(":")[:2])
        if key in findings or prefix not in scanned or i.get("Abgeschlossen") or (i.get("Status") or "").startswith("Erledigt"):
            continue
        print(f"DONE resolved: {i['content']['title'][:70]}")
        if i.get("Status") != NEW:
            updates.append(setv(i["id"], "Status", DONE))
            i["Status"] = DONE
        updates += [setv(i["id"], "Abgeschlossen", today),
                    setv(i["id"], "Anmerkung", f"Fatto – risolto (verificato automaticamente) – nessuna dipendenza – {dmy(today)}")]
        i["Abgeschlossen"] = today

    # 5. renumber
    rank = {"Sofort": 0, "In Arbeit": 1, "Kann warten": 2, "Blockiert": 3, DONE: 4, DONE_BOT: 5}
    groups = {}
    for i in items:
        groups.setdefault(i.get("Status"), []).append(i)
    for st, g in groups.items():
        if st in (DONE, DONE_BOT):
            g.sort(key=lambda i: (i.get("Abgeschlossen") or "", -(i.get("Reihenfolge") or 0)), reverse=True)
        elif st == NEW:  # urgent first, then open, then already done
            g.sort(key=lambda i: (rank.get(target(i), 2), i.get("Reihenfolge") is None, i.get("Reihenfolge") or 0))
        elif st in OPEN_STATUSES:
            g.sort(key=lambda i: (i.get("Reihenfolge") is None, i.get("Reihenfolge") or 0))
        else:
            continue
        for k, i in enumerate(g, 1):
            if i.get("Reihenfolge") != k:
                updates.append(setv(i["id"], "Reihenfolge", k))
                i["Reihenfolge"] = k

    print(f"{len(new) + len(fresh) + len(back)} new, {len(updates)} field writes{' (dry run)' if DRY else ''}")
    mutate(updates)


if __name__ == "__main__":
    main()
