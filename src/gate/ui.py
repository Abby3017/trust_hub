"""One app, two roles. Run: PYTHONPATH=src streamlit run src/gate/ui.py
Status, findings, law references and duplicate matches come from the real gate.
Usage and fork numbers are SAMPLE data (data/mock_activity.json) and are labelled as such."""
import os
from pathlib import Path

import streamlit as st

from gate.app import build_service
from gate.demo import MockActivity, display_status, finding_counts, load_mock, reset_demo
from gate.errors import GateError
from gate.llm_review import make_reviewer
from gate.models import Finding, Severity
from gate.store import StoredSubmission

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
DB = Path(os.environ.get("GATE_DEMO_DB", ROOT / "demo.db"))
STATUS_COLOUR = {"Approved": "green", "In review": "orange", "Blocked": "red", "Rejected": "gray"}
REGION_COLOUR = {"ok": "green", "review": "orange", "blocked": "red"}
SEVERITY_COLOUR = {"Blocker": "red", "High": "red", "Medium": "orange", "Low": "blue", "Info": "gray"}
SAMPLE = "sample data"


@st.cache_resource
def _backend():
    if not DB.exists():
        reset_demo(DATA, DB)
    return build_service(DATA, str(DB), reviewer=make_reviewer(DATA, offline=True))


@st.cache_data
def _mock() -> MockActivity:
    return load_mock(DATA)


def _status(item: StoredSubmission) -> str:
    return f":{STATUS_COLOUR[display_status(item)]}-badge[{display_status(item)}]"


def _regions(item: StoredSubmission) -> str:
    d = item.decision
    return " ".join(f":{REGION_COLOUR[d.region_status(r)]}-badge[{r.upper()} {d.region_status(r)}]" for r in d.regions) or "no regions declared"


def _fork_notice() -> None:
    st.info("Forking is not implemented in this prototype. It would copy the tool into your workspace, link it to the original, and send your version through the same gate. It can be added.")


def _finding(f: Finding) -> None:
    where = f" ({f.evidence.location})" if f.evidence else ""
    scope = f"[{f.region.upper()}] " if f.region else ""
    st.markdown(f"**{f.id}** :{SEVERITY_COLOUR[f.severity.label]}-badge[{f.severity.label}] {scope}{f.message}{where}")
    if f.severity != f.default_severity:
        st.caption(f"Changed from {f.default_severity.label} by a reviewer")
    if f.triggered_by:
        st.caption(f"Triggered by {f.triggered_by}")
    if f.law:
        with st.expander(f"Which law, and what it requires: {f.law.ref}"):
            st.markdown(f"**Provision:** {f.law.provision}\n\n**It requires:** {f.law.requirement}\n\n[Read the text]({f.law.url}) · rule pack: {f.law.pack} {f.law.pack_version} ({f.law.pack_status})")


def _evidence(item: StoredSubmission, mock: MockActivity, key: str) -> None:
    m, d = item.manifest, item.decision
    st.subheader(m.name)
    st.markdown(f"{_status(item)} **{d.summary()}** · {m.type} · v{m.version} · owner {m.owner} ({m.team})")
    st.write(f"**Use case:** {m.purpose}")
    st.markdown(f"**Regions:** {_regions(item)}")
    left, right = st.columns([3, 2])
    with left:
        st.markdown("##### Findings, most severe first")
        for f in sorted(d.findings, key=lambda f: -f.severity) or []:
            _finding(f)
        if not d.findings:
            st.success("No findings.")
        if d.similar:
            st.markdown("##### Similar tools already in the catalogue (advisory)")
            for s in d.similar:
                st.markdown(f"- **{s.name}** ({s.team}, owner {s.owner}): {s.level.replace('-', ' ')}, score {s.score}")
    with right:
        a = mock.of(m.name)
        st.markdown(f"##### Usage ({SAMPLE})")
        st.metric("Runs in the last 30 days", a.runs_30d)
        if a.teams_using:
            st.bar_chart(a.teams_using, horizontal=True)
        st.markdown(f"##### Forks: {len(a.forks)} ({SAMPLE})")
        for fork in a.forks:
            st.markdown(f"- **{fork.by}** ({fork.team}): {fork.note}. _{fork.status}_")
        if st.button("Fork this tool", key=f"fork-{key}-{item.id}"):
            _fork_notice()


def _pick(items: list[StoredSubmission], key: str) -> StoredSubmission | None:
    if not items:
        st.info("Nothing here yet.")
        return None
    chosen = st.selectbox("Open a tool", items, format_func=lambda i: f"{i.manifest.name}  ·  {display_status(i)}", key=f"pick-{key}")
    return chosen


def _builder_view(who: str, items: list[StoredSubmission], service, mock: MockActivity) -> None:
    st.header(f"My tools: {who}")
    mine = [i for i in items if i.manifest.owner == who]
    runs = sum(mock.of(i.manifest.name).runs_30d for i in mine)
    forks = sum(len(mock.of(i.manifest.name).forks) for i in mine)
    for column, (label, value) in zip(st.columns(5), [("Tools I built", len(mine)), ("Approved", sum(display_status(i) == "Approved" for i in mine)), ("In review or blocked", sum(display_status(i) in ("In review", "Blocked") for i in mine)), (f"Runs, 30 days ({SAMPLE})", runs), (f"Forks ({SAMPLE})", forks)]):
        column.metric(label, value)

    tabs = st.tabs(["My tools", "Catalogue", "Check before pushing"])
    with tabs[0]:
        st.dataframe([_row(i, mock) for i in mine], hide_index=True, width="stretch")
        if chosen := _pick(mine, "mine"):
            _evidence(chosen, mock, "mine")
    with tabs[1]:
        st.caption("Approved tools anyone in Northwind can use. See who built them, who uses them and who has improved them.")
        approved = [i for i in items if display_status(i) == "Approved"]
        st.dataframe([_row(i, mock) for i in approved], hide_index=True, width="stretch")
        if chosen := _pick(approved, "catalogue"):
            _evidence(chosen, mock, "catalogue")
    with tabs[2]:
        st.caption("Before you push, see whether something like your tool already exists. Pick a folder as if it were on your machine.")
        folders = sorted(p for p in (DATA / "submissions").iterdir() if p.is_dir())
        folder = st.selectbox("Tool folder", folders, format_func=lambda p: p.name)
        if st.button("Check for similar tools"):
            try:
                manifest, found = service.similar(folder)
            except GateError as exc:
                st.error(str(exc))
            else:
                st.markdown(f"**{manifest.name}**: {manifest.purpose}")
                if not found:
                    st.success("Nothing similar in the catalogue. Go ahead and push.")
                for s in found:
                    st.warning(f"**{s.name}** ({s.team}, owner {s.owner}) looks like a {s.level.replace('-', ' ')} (score {s.score}). Consider reusing it, or say how yours differs.")


def _row(i: StoredSubmission, mock: MockActivity) -> dict:
    a = mock.of(i.manifest.name)
    return {"Tool": i.manifest.name, "Owner": i.manifest.owner, "Team": i.manifest.team, "Type": i.manifest.type, "Status": display_status(i), "Decision": i.decision.summary(), "Findings": finding_counts(i.decision), f"Runs 30d ({SAMPLE})": a.runs_30d, f"Forks ({SAMPLE})": len(a.forks)}


def _manager_view(who: str, items: list[StoredSubmission], service, audit, mock: MockActivity) -> None:
    team = mock.people[who].team
    st.header(f"My team: {team}")
    mine = [i for i in items if i.manifest.team == team]
    events = audit.events()
    for column, (label, value) in zip(st.columns(5), [("Tools", len(mine)), ("Awaiting review", sum(display_status(i) == "In review" for i in mine)), ("Blocked", sum(display_status(i) == "Blocked" for i in mine)), ("Approved", sum(display_status(i) == "Approved" for i in mine)), ("Severity changes by reviewers", sum(e["event"] == "severity_changed" for e in events))]):
        column.metric(label, value)

    st.subheader("What my team has built")
    st.dataframe([_row(i, mock) for i in mine], hide_index=True, width="stretch")

    st.subheader("Review queue")
    queue = [i for i in mine if i.status == "pending"]
    if not queue:
        st.success("Nothing waiting for review.")
        return
    item = _pick(queue, "queue")
    _evidence(item, mock, "queue")
    st.markdown("##### Your call")
    if item.decision.findings:
        with st.form(f"severity-{item.id}"):
            st.caption("Re-rank a finding. High and above block the tool. A reason is required and the change is logged.")
            finding = st.selectbox("Finding", item.decision.findings, format_func=lambda f: f"{f.id}: {f.severity.label}: {f.message[:70]}")
            level = st.selectbox("New severity", [s.label for s in Severity], index=list(Severity).index(finding.severity))
            reason = st.text_input("Reason")
            if st.form_submit_button("Change severity"):
                try:
                    service.set_severity(item.id, finding.id, Severity[level.upper()], who, reason)
                except GateError as exc:
                    st.error(str(exc))
                else:
                    st.rerun()
    comment = st.text_input("Comment (optional)", key=f"comment-{item.id}")
    approve, reject = st.columns(2)
    for column, outcome in ((approve, "approved"), (reject, "rejected")):
        if column.button(outcome.capitalize()[:-1] if outcome == "approved" else "Reject", key=f"{outcome}-{item.id}", width="stretch"):
            try:
                service.review(item.id, outcome, who, comment)
            except GateError as exc:
                st.error(str(exc))
            else:
                st.rerun()


def main() -> None:
    st.set_page_config(page_title="AI Tool Gate", layout="wide")
    service, store, audit = _backend()
    mock = _mock()
    with st.sidebar:
        st.title("AI Tool Gate")
        role = st.radio("View as", ["Builder", "Manager"])
        people = [p for p, info in mock.people.items() if role == "Builder" or info.role == "manager"]
        who = st.selectbox("Person", people, format_func=lambda p: f"{p} ({mock.people[p].team})")
        st.caption(f"Status, findings, law references and duplicate matches are real gate output. Usage and fork numbers are {SAMPLE}.")
        if st.button("Reset demo data"):
            reset_demo(DATA, DB)
            st.cache_resource.clear()
            st.rerun()
    items = store.all()
    if role == "Builder":
        _builder_view(who, items, service, mock)
    else:
        _manager_view(who, items, service, audit, mock)


main()
