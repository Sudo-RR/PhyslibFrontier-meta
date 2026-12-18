"""Render the public pipeline aggregates using only the standard library."""
import html


STYLE = """
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:10px}
.metric{padding:12px 16px;background:var(--card);border:1px solid var(--line);border-radius:10px}
.metric strong{display:block;font-size:24px;font-variant-numeric:tabular-nums}
.metric small,.metric span{color:var(--muted)}.metric small{display:block}
.trend{width:100%;height:auto;display:block;padding:12px;color:var(--muted)}
.legend{display:flex;gap:18px;flex-wrap:wrap;padding:8px 16px;font-size:13px}
.created-key{color:var(--ink)}.merged-key{color:var(--ok)}
.scroll-table{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:8px 12px;border-top:1px solid var(--line);white-space:nowrap}
thead th{border-top:0;color:var(--muted)}.number{text-align:right;font-variant-numeric:tabular-nums}
summary{cursor:pointer;padding:10px 16px;color:var(--muted)}
"""


def duration(seconds):
    if seconds is None:
        return "—"
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds / 60:.1f} min"
    if seconds < 86400:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.1f} d"


def rate(passed, failed):
    return f"{100 * passed / (passed + failed):.0f}%" if passed + failed else "—"


def card(label, value, note=""):
    return (f'<div class="metric"><span>{html.escape(str(label))}</span>'
            f'<strong>{html.escape(str(value))}</strong><small>{html.escape(str(note))}</small></div>')


def table(headers, rows):
    head = "".join(f'<th scope="col">{html.escape(str(value))}</th>' for value in headers)
    body = "".join('<tr>' + "".join(f'<td>{html.escape(str(value))}</td>' for value in row) + '</tr>'
                   for row in rows)
    return f'<div class="card scroll-table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def daily_chart(days):
    """Responsive SVG with an accessible table containing the exact observations."""
    high = max(1, *(max(row["created"], row["merged"], row.get("abandoned", 0)) for row in days))
    step = 620 / max(1, len(days))
    paths = []
    for key, color, dash in (("created", "var(--ink)", ' stroke-dasharray="5 4"'),
                             ("merged", "var(--ok)", ""), ("abandoned", "var(--warn)", ' stroke-dasharray="2 4"')):
        points = " ".join(f'{46 + (i + .5) * step:.2f},{180 - 156 * row.get(key, 0) / high:.2f}'
                          for i, row in enumerate(days))
        paths.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2.5"{dash}/>')
        if len(days) == 1:
            paths.append(f'<circle cx="356" cy="{180 - 156 * days[0].get(key, 0) / high:.2f}" r="3" fill="{color}"/>')
    last = html.escape(days[-1]["date"])
    first = html.escape(days[0]["date"])
    svg = ('<svg class="trend" viewBox="0 0 690 210" role="img" aria-label="Daily changes created and merged; exact values in table below">'
           '<path d="M46 24 V180 H666" stroke="currentColor" opacity=".45" fill="none"/>'
           f'<text x="39" y="28" font-size="11" text-anchor="end" fill="currentColor">{high}</text>'
           '<text x="39" y="184" font-size="11" text-anchor="end" fill="currentColor">0</text>'
           + "".join(paths) + f'<text x="46" y="200" font-size="11" fill="currentColor">{first}</text>'
           f'<text x="666" y="200" text-anchor="end" font-size="11" fill="currentColor">{last}</text></svg>')
    legend = '<div class="legend"><span class="created-key">Dashed: created</span><span class="merged-key">Solid: merged</span><span>Dotted: abandoned</span></div>'
    values = table(("UTC date", "Created", "Merged", "Abandon events"),
                   [(d["date"], d["created"], d["merged"], d.get("abandoned", "—")) for d in days])
    return '<div class="card">' + svg + legend + '</div><details><summary>Daily values</summary>' + values + '</details>'


def render_pipeline(pipeline):
    heading = '<h2 id="pipeline">Pipeline activity</h2>'
    days = pipeline.get("days")
    if not days:
        return heading + '<p class="sub">Pipeline statistics unavailable.</p>'
    backlog = pipeline.get("backlog", {})
    first = pipeline.get("first_patch", {})
    p, f = first.get("pass", 0), first.get("fail", 0)
    cards = [card("Changes created", sum(d["created"] for d in days)),
             card("Changes merged", sum(d["merged"] for d in days))]
    if backlog:
        cards.append(card("Open changes", sum(backlog.values()), "All ages"))
        cards.append(card("First-patch approval (writer)", rate(p, f), f"{p + f} decisive; {first.get('undecided', 0)} partial"))
        for key, label in (("first_review_seconds", "Time to first review"), ("merge_seconds", "Time to merge"),
                           ("open_age_seconds", "Open change age")):
            values = pipeline[key]
            cards.append(card(label, duration(values["p50"]), f"p90 {duration(values['p90'])}; n={values['n']}"))
        cards.extend((card("Active writer accounts", pipeline["observed_author_accounts"]),
                      card("Observed reviewer accounts", pipeline["observed_reviewer_accounts"])))
    note = "Last 30 UTC calendar days, including today (partial); public Gerrit records only."
    if pipeline.get("error"):
        note += " Last refresh failed; showing previously collected data."
    if any(pipeline.get("missing_timestamps", {}).values()) or any(pipeline.get("data_gaps", {}).values()):
        note += " Some records are missing fields; affected counts and samples may be incomplete."
    checked = html.escape(str(pipeline.get("checked", "unknown")))
    body = heading + f'<p class="sub">{note} Last collected {checked}.</p>'
    body += '<div class="metrics">' + "".join(cards) + '</div>'
    body += '<h2>Daily activity</h2>' + daily_chart(days)
    if not backlog:
        return body
    stage_labels = {"waiting": "Awaiting review", "security_blocked": "Security blocked",
                    "ci_rejected": "CI rejected", "code_rejected": "Code review rejected",
                    "review_incomplete": "Review incomplete", "approved": "Approved",
                    "work_in_progress": "Work in progress", "unknown": "Unknown"}
    body += '<h2>Open changes by stage</h2>' + table(("Stage", "Changes"), [(stage_labels.get(k, k), v) for k, v in backlog.items()])
    if "change_cohorts" in pipeline:
        body += '<h2>Activity by contribution type</h2>' + table(("Type", "Created", "Merged"), [
            (label, v.get("created", 0), v.get("merged", 0))
            for label, v in pipeline["change_cohorts"].items()])
    body += '<h2>Review outcomes — writer tasks</h2>' + table(("Check", "Pass", "Fail", "Pass rate"), [
        (label, values.get("pass", 0), values.get("fail", 0), rate(values.get("pass", 0), values.get("fail", 0)))
        for label, values in pipeline["review_outcomes"].items()])
    body += '<p class="sub">Explicit tagged votes on recognised writer tasks; Arena submissions and unknown tasks are excluded. A negative vote takes precedence; unrun checks are excluded. Not a measure of scientific correctness.</p>'
    for key, label in (("merged_patch_sets", "Patch sets per merged change"),
                       ("reviewed_patch_sets_per_change", "Reviewed patch sets per change")):
        body += f'<details><summary>{label}</summary>' + table(("Patch sets", "Changes"), sorted(pipeline[key].items(), key=lambda item: int(item[0]))) + '</details>'
    body += '<h2>Outcomes by task</h2>' + table(("Task", "Merged", "Abandon events"), [
        (k, v.get("merged", 0), v.get("abandoned_events", 0)) for k, v in pipeline["task_outcomes"].items()])
    if "open_age_buckets" in pipeline:
        body += '<details><summary>Open change age distribution</summary>' + table(("Age", "Changes"), pipeline["open_age_buckets"].items()) + '</details>'
        body += '<h2>Observed rejection categories</h2>' + table(("Check", "Category", "Patch sets"), [
            (v["kind"], v["name"], v["patch_sets"]) for v in pipeline["failure_categories"]])
        body += '<p class="sub">Structured reviewer summaries only. Unrecognised formats are unclassified; a patch set can have multiple categories.</p>'
        body += '<details><summary>Review outcomes by task</summary>' + table(("Task", "Check", "Pass", "Fail", "Pass rate"), [
            (task, label, v.get("pass", 0), v.get("fail", 0), rate(v.get("pass", 0), v.get("fail", 0)))
            for task, labels in pipeline["review_outcomes_by_task"].items() for label, v in labels.items()]) + '</details>'
        body += '<details><summary>Created changes by library directory</summary>' + table(("Directory", "Changes"), pipeline["created_changes_by_directory"].items()) + f'<p class="sub">Current patch-set paths; missing file lists: {pipeline["missing_current_files"]}.</p></details>'
    return body


def history_chart(rows, key, label):
    """Plot sampled observations against actual commit time, with no interpolation claim."""
    if len(rows) < 2:
        return '<p class="sub">Not enough distinct revisions for a trend chart.</p>'
    import datetime as dt
    times = [dt.datetime.fromisoformat(r["committed_at"]).timestamp() for r in rows]
    lo, hi = min(times), max(times)
    if lo == hi:
        return '<p class="sub">Samples have the same timestamp; see the exact values below.</p>'
    scale = max(1, *(r[key] for r in rows))
    points = [(46 + (t - lo) * 620 / (hi - lo), 180 - 156 * r[key] / scale) for t, r in zip(times, rows)]
    dots = "".join(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.5" fill="var(--ok)"/>' for x, y in points)
    coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    first = dt.datetime.fromtimestamp(lo, dt.timezone.utc).date()
    last = dt.datetime.fromtimestamp(hi, dt.timezone.utc).date()
    return ('<div class="card"><svg class="trend" viewBox="0 0 690 210" role="img" '
            f'aria-label="{html.escape(label)} at sampled commits; exact values in table">'
            '<path d="M46 24 V180 H666" stroke="currentColor" opacity=".45" fill="none"/>'
            f'<text x="39" y="28" font-size="11" text-anchor="end" fill="currentColor">{scale}</text>'
            '<text x="39" y="184" font-size="11" text-anchor="end" fill="currentColor">0</text>'
            f'<polyline points="{coords}" fill="none" stroke="var(--ok)" stroke-width="2" stroke-dasharray="4 3"/>'
            + dots + f'<text x="46" y="200" font-size="11" fill="currentColor">{first}</text>'
            f'<text x="666" y="200" text-anchor="end" font-size="11" fill="currentColor">{last}</text>'
            '</svg></div>')


def render_observatory(state):
    """Use the original Core theme for revision-pinned source observations."""
    heading = '<h2 id="library">Library growth</h2>'
    if not state.get("revision"):
        return '<h2 id="science">Scientific progress</h2><p class="sub">Merged source statistics unavailable.</p>' + heading
    note = ("Merged source only; declaration counts are approximate lexical counts. "
            "Question evidence is excluded from reusable library counts.")
    if state.get("error"):
        note += " Last refresh failed; showing previously collected data."
    checked = html.escape(state["checked"])
    revision = html.escape(state["revision"])
    body = heading + f'<p class="sub">{note} Revision <code>{revision}</code>. Collected {checked}.</p>'
    lib = state["library"]
    body += '<div class="metrics">' + "".join(card(label, lib[key]) for key, label in (
        ("files", "Lean files"), ("lines", "Source lines"), ("definitions", "Definitions / abbreviations"),
        ("results", "Lemmas / theorems"), ("types", "Structures / classes / inductives"))) + '</div>'
    body += '<details><summary>Source by directory</summary>' + table(("Directory", "Files", "Lines", "Definitions", "Results", "Types"), [
        (k, v["files"], v["lines"], v["definitions"], v["results"], v["types"])
        for k, v in state["subjects"].items()]) + "</details>"
    body += '<h2>Historical source snapshots</h2>'
    if not state["history_covers_30_days"]:
        body += '<p class="sub">No retained 30-day baseline; historical coverage is limited.</p>'
    body += '<p class="sub">Sampled first-parent main revisions, not daily declaration counts.</p>'
    body += '<p class="sub">Source lines at sampled commits</p>' + history_chart(state["history"], "lines", "Source lines")
    body += table(("Commit date (UTC)", "Revision", "Files", "Lines", "Definitions", "Results"), [
        (r["committed_at"][:10], r["revision"][:12], r["files"], r["lines"], r["definitions"], r["results"])
        for r in state["history"]])
    body += '<h2>Observed library changes</h2><div class="metrics">' + card(
        "Lines added", state["lines_added_observed"], "Retained 30-day first-parent diffs") + card(
        "Lines removed", state["lines_removed_observed"], "Retained 30-day first-parent diffs") + '</div>'
    body += '<details><summary>Most imported local modules</summary>' + table(("Module", "Importing files"), state["most_imported"].items()) + '</details>'
    library_body = body
    science = state["science"]
    body = ''
    body += '<h2 id="science">Scientific progress</h2><div class="metrics">' + "".join(card(label, science[key]) for key, label in (
        ("questions", "Merged questions"), ("solution_evidence", "Questions with solution"),
        ("partial_evidence", "Open: partial evidence"), ("no_evidence", "Open: no evidence"),
        ("directions", "Directions"), ("papers", "Paper folders"), ("annotation_records", "Literature annotation records"))) + '</div>'
    body += ('<p class="sub">A question is open until Solution.lean exists, as in the Writer. '
             'File presence is not an independent proof check. Annotation records are not counts of formalised paper results.</p>')
    body += '<p class="sub">All three evidence files: ' + str(science.get("complete_evidence", 0)) + '.</p>'
    if state.get("literature_relations"):
        body += '<details><summary>Literature annotations by relation</summary>' + table(("Relation", "Records"), state["literature_relations"].items()) + '</details>'
    if science["invalid_annotation_records_or_files"]:
        body += '<p class="sub">Some literature records could not be parsed; annotation counts may be incomplete.</p>'
    if state.get("question_transitions"):
        from metrics import distribution
        transitions = state["question_transitions"]
        times = distribution(transitions["observed_completion_seconds"])
        body += '<h2>Observed question evidence transitions</h2><div class="metrics">' + card(
            "Time to solution file", duration(times["p50"]), f"p90 {duration(times['p90'])}; n={times['n']}") + card(
            "Transitions without creation date", transitions["completion_events_missing_creation"]) + '</div>'
        body += '<p class="sub">Elapsed commit time from observed question creation to Solution.lean; excludes left-censored questions. A restored evidence set can count again. Not a proof certificate.</p>'
        body += table(("Commit time (UTC)", "New solution files"), [(v["committed_at"], v["new_solution_evidence"]) for v in transitions["events"]])
    body += '<h2>Historical question inventory</h2>' + table(("Commit date (UTC)", "Questions", "With solution", "Partial", "None", "Papers"), [
        (r["committed_at"][:10], r["questions"], r["solution_evidence"], r["partial_evidence"], r["no_evidence"], r["papers"])
        for r in state["history"]])
    return body + library_body
