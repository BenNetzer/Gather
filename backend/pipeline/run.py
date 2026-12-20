"""Daily collection run, in three steps:

    python backend/pipeline/run.py fetch      download the enabled sources (fetch.py)
    /collect                                 Claude extracts events from the changed snapshots
    python backend/pipeline/run.py finish     validate (process.py), publish the clean events
                                             (publish.py --only-clean) and write the report

Options for both: --today YYYY-MM-DD. finish also takes --dry-run (publish nothing).

Files, under backend/pipeline/out/:
    pages/<date>/          snapshots + manifest.json (fetch)
    raw-<date>.json        extracted events (/collect)
    staging-<date>.json    validated events (finish)
    review-<date>.json     events held for a team member to check (finish)
    report-<date>.md       what happened, per source (finish)
"""
import argparse
from datetime import date

import fetch
import process
import publish
from common import OUT, read_json, utf8_stdout, write_json

FAIL_ALERT = 3      # days in a row a source failed to download
EMPTY_ALERT = 3     # changed snapshots in a row that gave no events


def paths(today):
    d = today.isoformat()
    return {"pages": OUT / "pages" / d, "manifest": OUT / "pages" / d / "manifest.json",
            "state": OUT / "pages" / "state.json", "raw": OUT / f"raw-{d}.json",
            "staging": OUT / f"staging-{d}.json", "report": OUT / f"report-{d}.md"}


def cmd_fetch(today):
    manifest = fetch.main(["--today", today.isoformat()])
    changed = [s["id"] for s in manifest["sources"] if s["changed"]]
    print()
    if changed:
        print(f"Next: /collect {today.isoformat()}   (extract {len(changed)} changed source(s)), "
              f"then: python backend/pipeline/run.py finish")
    else:
        print("Nothing changed. Next: python backend/pipeline/run.py finish   (marks past events)")


def update_streaks(state, manifest, raws):
    """Per source: fail_streak (download failed), empty_streak (changed but no events extracted)."""
    counts = {}
    for r in raws:
        counts[r.get("source_id")] = counts.get(r.get("source_id"), 0) + 1
    alerts = []
    for s in manifest.get("sources", []):
        st = state.setdefault(s["id"], {})
        st["fail_streak"] = 0 if s["ok"] else st.get("fail_streak", 0) + 1
        if s["changed"]:
            st["empty_streak"] = 0 if counts.get(s["id"]) else st.get("empty_streak", 0) + 1
        if st["fail_streak"] >= FAIL_ALERT:
            alerts.append(f"{s['name']} ({s['id']}): download failed {st['fail_streak']} days in a row")
        if st.get("empty_streak", 0) >= EMPTY_ALERT:
            alerts.append(f"{s['name']} ({s['id']}): page changed but gave no events "
                          f"{st['empty_streak']} times in a row; the site may have changed its layout")
    return counts, alerts


def write_report(p, today, manifest, counts, proc_report, pub, alerts):
    lines = [f"# Gather collection report – {today.isoformat()}", ""]
    if pub:
        mode = pub["mode"] + (" (dry run, nothing published)" if pub["dry_run"] else "")
        lines += [f"- Mode: {mode}",
                  f"- Published: {pub['to_publish']} (new {pub['added']}, updated {pub['updated']}); "
                  f"marked past: {pub['past']}",
                  f"- Held for review: {pub['held']} → `{publish.review_path(p['staging']).name}`",
                  f"- Not published (status/fields): {pub['skipped']}"]
    if proc_report:
        reasons = ", ".join(f"{k} {v}" for k, v in sorted(proc_report["rejection_reasons"].items())) or "none"
        lines += [f"- Extracted: {proc_report['raw']}; rejected by checks: {proc_report['rejected']} ({reasons})"]
        if proc_report["unmatched_venues"]:
            lines += ["- Unknown venues (add to data/venues.json): " + ", ".join(proc_report["unmatched_venues"])]
    lines += ["", "| Source | Download | Changed | Events extracted |", "|---|---|---|---|"]
    for s in manifest.get("sources", []):
        dl = "ok" if s["ok"] else "FAILED"
        lines.append(f"| {s['name']} | {dl} | {'yes' if s['changed'] else 'no'} | {counts.get(s['id'], 0)} |")
    if alerts:
        lines += ["", "## Needs attention", *[f"- {a}" for a in alerts]]
    errors = [(s["name"], e) for s in manifest.get("sources", []) for e in s.get("errors", [])]
    if errors:
        lines += ["", "## Download errors", *[f"- {n}: {e}" for n, e in errors]]
    p["report"].write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_finish(today, dry_run):
    p = paths(today)
    manifest = read_json(p["manifest"], {"sources": []})
    raws = read_json(p["raw"], []) or []
    proc_report = None
    if raws:
        proc_report = process.main([str(p["raw"]), "--today", today.isoformat(),
                                    "--pages", str(p["pages"]), "--out", str(p["staging"])])
    else:
        print("No raw events for today (nothing changed, or /collect found none).")
        write_json(p["staging"], [])
    print()
    args = [str(p["staging"]), "--only-clean"] + (["--dry-run"] if dry_run else [])
    pub = publish.main(args)
    state = read_json(p["state"], {}) or {}
    counts, alerts = update_streaks(state, manifest, raws)
    if not dry_run:
        write_json(p["state"], state)
    write_report(p, today, manifest, counts, proc_report, pub, alerts)
    print(f"\nReport: {p['report']}")
    for a in alerts:
        print(f"  ! {a}")


def main(argv=None):
    utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["fetch", "finish"])
    ap.add_argument("--today")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    today = date.fromisoformat(a.today) if a.today else date.today()
    if a.step == "fetch":
        cmd_fetch(today)
    else:
        cmd_finish(today, a.dry_run)


if __name__ == "__main__":
    main()
