"""One app, two roles. Run: scripts/run.sh   (or: uv run streamlit run src/gate/ui.py)
Status, findings, law references and duplicate matches come from the real gate.
Usage and fork numbers are SAMPLE data (data/mock_activity.json) and are labelled as such."""
import os
import re
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from gate import tracing
from gate.aiact.assess import Assessor
from gate.aiact.upload import applies
from gate.analyzers.data_use import load_tables, model_calls, personal_tables
from gate.app import build_service
from gate.demo import MockActivity, MockSignoffs, compare_upload, display_status, failed_checks, finding_counts, load_mock, load_signoffs, preview_upload, reset_demo, submit_upload, tool_zip, usage_from, with_ai_system, with_value
from gate.agents.runner import make_runner
from gate.errors import GateError
from gate.llm_review import make_reviewer
from gate.models import AiSystem, Finding, Manifest, Value, Severity, SimilarTool, SimilarVerdict, Submission
from gate.store import StoredSubmission
from gate.value import load_assumptions, project, tools_csv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")  # OPENAI_API_KEY, the Langfuse keys and the GATE_* settings, if the person has made a .env
DATA = ROOT / "data"
DB = Path(os.environ.get("GATE_DEMO_DB", ROOT / "demo.db"))
STATUS_COLOUR = {"Approved": "green", "In review": "orange", "Blocked": "red", "Rejected": "gray"}
REGION_COLOUR = {"ok": "green", "review": "orange", "blocked": "red"}
SEVERITY_COLOUR = {"Blocker": "red", "High": "red", "Medium": "orange", "Low": "blue", "Info": "gray"}
SAMPLE = "sample data"
CHECK_COLOUR = {"Passed": "green", "Failed": "red", "Not verified": "orange", "Not run": "gray", "Not applicable": "gray", "Needs sign-off": "orange", "No high-risk match": "blue"}
# One coloured dot per check, so a finding says at a glance which check raised it. Dots, not badges, so they never clash with the severity colours.
CHECK_DOT = {"security": "🟣", "ai": "🔵", "law": "🟡", "policy": "🟤", "aiact": "🟢"}
CHECK_LABEL = {"security": "Security", "ai": "AI review", "law": "Country law", "policy": "Policy", "aiact": "EU AI Act"}
LONG_LIST = 5  # more findings than this are split into severity tabs


def _open_backend():
    """The browser demo replays cached AI answers, then the built-in ones, and never makes an AI call, so it runs anywhere with no key.
    With GATE_UI_LIVE=1 and an OPENAI_API_KEY it makes real calls instead (the review, and the compare, fix and audit agents)."""
    offline = os.environ.get("GATE_UI_LIVE") != "1"
    return build_service(DATA, str(DB), reviewer=make_reviewer(DATA, offline=offline), agent_runner=make_runner(DATA, offline=offline), live_dns=not offline)


@st.cache_resource
def _backend():
    if not DB.exists():
        reset_demo(DATA, DB)
    backend = _open_backend()
    try:
        backend[1].all()
    except ValueError:  # an older demo.db from before regions were mandatory: rebuild it
        reset_demo(DATA, DB)
        backend = _open_backend()
    return backend


@st.cache_resource
def _assessor() -> Assessor:
    """Only for asking whether the check applies; the check itself runs inside the gate."""
    return Assessor(DATA, make_runner(DATA, offline=True))


@st.cache_data
def _mock() -> MockActivity:
    return load_mock(DATA)


@st.cache_data
def _signoffs() -> MockSignoffs:
    return load_signoffs(DATA)


def _esc(text: str) -> str:
    """Text from a builder or a model, made safe to put into Markdown: no badges, links or images of their own."""
    return re.sub(r"([\\`*_\[\]()<>#!|~$])", r"\\\1", " ".join(str(text).split()))


def _status(item: StoredSubmission) -> str:
    return f":{STATUS_COLOUR[display_status(item)]}-badge[{display_status(item)}]"


def _regions(item: StoredSubmission) -> str:
    d = item.decision
    return " ".join(f":{REGION_COLOUR[d.region_status(r)]}-badge[{r.upper()} {d.region_status(r)}]" for r in d.regions) or "no regions declared"


def _fork_notice() -> None:
    st.info("Forking is not implemented in this prototype. It would copy the tool into your workspace, link it to the original, and send your version through the same gate. It can be added.")


def _finding(f: Finding) -> None:
    where = f" ({f.evidence.location})" if f.evidence else ""
    scope = f"[{f.region.upper()}] " if f.region else ("[Policy] " if f.policy else "")
    st.markdown(f"**{f.id}** :{SEVERITY_COLOUR[f.severity.label]}-badge[{f.severity.label}] {CHECK_DOT[f.check]} *{CHECK_LABEL[f.check]}* · {scope}{_esc(f.message + where)}")
    if f.severity != f.default_severity:
        st.caption(f"Changed from {f.default_severity.label} by a reviewer")
    if f.triggered_by:
        st.caption(f"Triggered by {_esc(f.triggered_by)}")
    if f.proven_by:
        st.caption(f"Checked with the tools: {', '.join(f.proven_by)}")
    if f.policy:
        with st.expander(f"Which policy, and what it requires: {f.policy.source}"):
            st.markdown(f"**Policy:** {f.policy.pack} ({f.policy.scope}) · owner {f.policy.owner}\n\n**It requires:** {f.policy.requirement}\n\nversion {f.policy.version}, {f.policy.status} (not yet signed off by its owner)" if f.policy.status == "draft" else f"**Policy:** {f.policy.pack} ({f.policy.scope}) · owner {f.policy.owner}\n\n**It requires:** {f.policy.requirement}")
    if f.law:
        with st.expander(f"Which law, and what it requires: {f.law.ref}"):
            st.markdown(f"**Provision:** {f.law.provision}\n\n**It requires:** {f.law.requirement}\n\n[Read the text]({f.law.url}) · rule pack: {f.law.pack} {f.law.pack_version} ({f.law.pack_status})")


def _findings(findings: list[Finding]) -> None:
    """The findings, worst first. A long list is split into severity tabs so a reviewer can go straight to the ones that matter."""
    ordered = sorted(findings, key=lambda f: -f.severity)
    if not ordered:
        st.caption("No findings.")
        return
    st.caption("  ·  ".join(f"{CHECK_DOT[key]} {label}" for key, label in CHECK_LABEL.items()))
    if len(ordered) <= LONG_LIST:
        for f in ordered:
            _finding(f)
        return
    groups = [
        ("All", ordered),
        ("Blocker & High", [f for f in ordered if f.severity >= Severity.HIGH]),
        ("Medium", [f for f in ordered if f.severity == Severity.MEDIUM]),
        ("Low & Info", [f for f in ordered if f.severity <= Severity.LOW]),
    ]
    for tab, (_, items) in zip(st.tabs([f"{name} ({len(items)})" for name, items in groups]), groups):
        with tab:
            for f in items:
                _finding(f)
            if not items:
                st.caption("None.")


@st.dialog("Tool details", width="large")
def _tool_dialog(item_id: str) -> None:
    _, store, _ = _backend()
    _evidence(store.get(item_id), _mock(), "dialog", links=False)


def _similar_list(similar: list[SimilarTool], key: str, links: bool = True) -> None:
    """Each similar tool with a link that opens its full page. A dialog cannot open another dialog, so links=False inside one."""
    for s in similar:
        left, right = st.columns([4, 1])
        left.markdown(f"**{_esc(s.name)}** ({_esc(s.team)}, owner {_esc(s.owner)}): {s.level.replace('-', ' ')}, score {s.score}")
        if links and right.button("Open →", key=f"open-{key}-{s.id}", type="tertiary"):
            _tool_dialog(s.id)


VERDICT_COLOUR = {"same-job": "orange", "partial-overlap": "blue", "different": "gray"}
VERDICT_TEXT = {"same-job": "Same job", "partial-overlap": "Partial overlap", "different": "Different job"}
ACTION_TEXT = {"reuse": "Reuse it", "extend": "Extend it", "separate": "Publish separately"}


def _code_reading_box(d) -> None:
    """What the code was read to do. Destinations come from plain code; tags come from a model and each quotes a real line. Neither is run."""
    if not (d.destinations or d.tags or d.unverified or d.model_calls or d.personal_tables):
        return
    st.markdown("##### What the code connects to and does")
    for x in d.destinations:
        st.markdown(f"- `{x.host}` ({'database' if x.kind == 'db' else 'web'}) at `{x.location}`: **{x.region or 'unknown'}**. {_esc(x.how)}")
    for t in d.tags:
        st.markdown(f"- Tag `{t.tag}`{_esc(f' [{t.attr}]') if t.attr else ''} at `{t.citation.location}`: `{t.citation.quote.replace('`', chr(39))}` ({t.corroborated_by or 'model only'})")
    for r in d.model_calls:
        st.markdown(f"- Calls an AI model at `{r.location}` (plain matching)")
    for r in d.personal_tables:
        st.markdown(f"- Queries `{r.value}` at `{r.location}`: personal data (table list)")
    for v in d.unverified:
        st.markdown(f":orange-badge[Not verified] {v.region.upper()} {v.rule}: {_esc(v.message)}")
    if d.tag_coverage:
        st.caption(f"Behaviour tags: {d.tag_coverage}. A tag can only add an obligation; it can never clear one.")


def _ai_act_box(d) -> None:
    """The EU AI Act record: what ran, what the model read, what the rules decided. A first screening, not legal advice."""
    record = d.ai_act
    if record is None:
        return
    st.markdown("##### EU AI Act")
    st.caption(f"Checked because the tool {_esc(d.ai_act_note)}. The model only picks out facts; fixed rules decide. A first screening, not legal advice.")
    for c in record.citations:
        with st.expander(f"{c.ref}" + (f': "{_esc(c.quote)}"' if c.quote else "")):
            st.write(c.text)
    for reason in record.verdict.human_reasons:
        st.markdown(f":orange-badge[Person needed] {_esc(reason)}")
    if record.sign_off:
        st.markdown(f":green-badge[Signed off] by {_esc(record.sign_off.person)}: {_esc(record.sign_off.reason)}")
    st.caption(f"Facts: {', '.join(f'{f.name}={f.value}' for f in record.facts) or 'none'} · {record.model} ({record.source}) · pack {record.pack_version} ({record.pack_status})")


def _ai_act_inputs(manifest: Manifest, files: dict[str, bytes], round_: int) -> AiSystem | None:
    """The questions tool.yaml does not answer, asked only when the check applies to this tool."""
    code = Submission(manifest=manifest, files={name: data.decode(errors="replace") for name, data in files.items() if Path(name).name != "tool.yaml"})
    run, why = applies(manifest, _assessor(), model_calls=model_calls(code), personal_tables=personal_tables(code, load_tables(DATA)))
    if not run:
        return manifest.ai_system
    declared, key = manifest.ai_system or AiSystem(), f"{round_}-{manifest.name}"
    st.markdown("##### EU AI Act questions")
    st.caption(f"Asked because the tool {why}. Leave blank what you do not know: a person will then decide.")
    description = st.text_area("What does it do with people's information?", declared.description, key=f"ai-description-{key}")
    users = st.text_input("Who uses it?", declared.users, key=f"ai-users-{key}")
    affected = st.text_input("Who is affected by the result?", declared.affected_people, key=f"ai-affected-{key}")
    decision = st.text_input("What decision does it feed? (write 'none' if it decides nothing)", declared.decision_type, key=f"ai-decision-{key}")
    options = {"Not sure": None, "Yes": True, "No": False}
    chosen = st.radio("Does it score or evaluate individual people (profiling)?", list(options), index=list(options.values()).index(declared.profiles_people), horizontal=True, key=f"ai-profiles-{key}")
    answers = AiSystem(description=description.strip(), users=users.strip(), affected_people=affected.strip(), decision_type=decision.strip(), profiles_people=options[chosen])
    return None if answers == AiSystem() else answers


def _compare_box(verdicts: list[SimilarVerdict]) -> None:
    """The compare agent's read of the similar tools. Advisory: it only helps the person decide."""
    st.markdown("##### AI comparison (advisory)")
    for v in verdicts:
        with st.expander(f"{_esc(v.name)}: {VERDICT_TEXT[v.verdict]} → {ACTION_TEXT[v.recommendation]}"):
            st.markdown(f":{VERDICT_COLOUR[v.verdict]}-badge[{VERDICT_TEXT[v.verdict]}] **{ACTION_TEXT[v.recommendation]}**")
            if v.same:
                st.markdown("**The same:** " + _esc("; ".join(v.same)))
            if v.differences:
                st.markdown("**Different:** " + _esc("; ".join(v.differences)))
            if v.how_to_reuse:
                st.markdown(f"**What to do:** {_esc(v.how_to_reuse)}")


def _advice_box(item: StoredSubmission, key: str) -> None:
    """The fix agent's guidance: what is wrong and how to fix it, for the person to act on. It never edits the tool."""
    # Guidance is shown only for the tool whose button was pressed in this view, and only while that tool stays here:
    # another person's earlier request, another tool, or a new view never brings it back until the button is pressed again.
    last, opened = f"advice-last-{key}", f"advice-open-{key}"
    if st.session_state.get(last) != item.id:  # a different tool is in this spot now (even one with nothing to fix)
        st.session_state.pop(opened, None)
        st.session_state[last] = item.id
    if st.session_state.get("view-role") == "Manager" or not any(f.severity >= Severity.MEDIUM for f in item.decision.findings):
        return  # the guide is for the builder who has to change the tool; a reviewer does not get it
    service, _, _ = _backend()
    st.markdown("##### How to fix (AI)")
    advice = service.advice(item.id) if st.session_state.get(opened) == item.id else None
    if advice is None:
        st.caption("Ask the fix agent what to change. It explains each problem and how to fix it; it never edits your tool.")
        if st.button("Suggest how to fix", key=f"advise-{key}-{item.id}"):
            advice = service.advice(item.id) or service.advise(item.id)  # an answer already given for this tool is reused, not paid for twice
            st.session_state[opened] = item.id
    if advice is None:
        return
    st.caption((f"Written by: {advice.model} ({advice.source}). " if advice.source != "mock" else "") + "Guidance only.")
    st.markdown(f"**{_esc(advice.summary)}**")
    for step in advice.steps:
        with st.expander(f"{', '.join(step.finding_ids)}: {_esc(step.problem)}"):
            st.markdown(f"**How to fix:** {_esc(step.how_to_fix)}")
            if step.example:
                st.code(step.example)
            if step.how_to_verify:
                st.markdown(f"**Check it is fixed:** {_esc(step.how_to_verify)}")


AUDIT_COLOUR = {"in-scope": "green", "warning": "orange", "out-of-scope": "red"}
AUDIT_TEXT = {"in-scope": "In scope", "warning": "Warning", "out-of-scope": "Out of scope"}
AGENT_TEXT = {"review": "AI review", "fix": "Fix advice", "tag": "Behaviour tags", "aiact": "EU AI Act facts"}  # the comparison is left out: it has its own advisory box (_compare_box), so the audit box does not repeat it


def _audit_box(item: StoredSubmission) -> None:
    """The auditor's verdict on each AI call made for this tool. It only flags: nothing is hidden and no decision changes."""
    service, _, _ = _backend()
    calls = [c for c in service.agent_calls(item.id) if c.agent in AGENT_TEXT]  # the judge's own call is not itself audited
    if not calls:
        return
    st.markdown("##### AI audit (flag only)")
    st.caption("A second look at each AI call: did it stay within its job and use only what it was given? It never changes the decision.")
    link = tracing.trace_url(item.decision.trace_id)
    for c in calls:
        verdict = c.audit
        status = f":{AUDIT_COLOUR[verdict.status]}-badge[{AUDIT_TEXT[verdict.status]}]" if verdict else ":gray-badge[Not audited]"
        how = "" if c.source == "mock" else f"{c.model}, {c.source} · "
        with st.expander(f"{AGENT_TEXT[c.agent]}: {AUDIT_TEXT[verdict.status] if verdict else 'Not audited'}", expanded=bool(verdict and verdict.status != "in-scope")):
            st.markdown(f"{status} {how}prompt {c.prompt_version} · {c.input_tokens} tokens")
            if tools := (c.output or {}).get("tool_calls"):
                st.markdown("**Tools the AI used** (read-only; each result can be re-run to prove it)")
                for t in tools:
                    args = ", ".join(f"{k}={v}" for k, v in t["args"].items() if v is not None)
                    st.markdown(f"- `{t['name']}({args})` → {t['output'].get('summary', '')}")
            if verdict:
                for issue in verdict.issues:
                    st.markdown(f":red[**Flagged:**] {issue}")
                st.caption(f"Checked by: code guards ({', '.join(g.name for g in verdict.guards)})" + (f" and {verdict.judge}." if verdict.judge else "."))
    if link:
        st.link_button("Open this trace in Langfuse", link)


SIGNOFF_LOOK = {"sent": ("blue", "send", "Request sent"), "waiting": ("orange", "hourglass_top", "Waiting"), "approved": ("green", "check_circle", "Approved")}


def _signoffs_box(item: StoredSubmission) -> None:
    """MOCK-UP: the requests a tool would send to other teams (IT, security, hosting, policy owners) before it can go live, and why. Scripted; nothing is sent."""
    data = _signoffs()
    entry = data.of(item.manifest.name)
    if not entry:
        return
    done = sum(r.status == "approved" for r in entry.requests)
    st.markdown("##### Sign-offs from other teams")
    st.caption(":gray-badge[Mock-up] A scripted example: no request is really sent, and the gate's own decision does not depend on it.")
    st.markdown(f"**{entry.headline}**")
    st.progress(done / len(entry.requests), text=f"{done} of {len(entry.requests)} approved")
    for r in entry.requests:
        colour, icon, label = SIGNOFF_LOOK[r.status]
        desk = data.desks[r.desk]
        with st.container(border=True):
            who, state = st.columns([3, 2], vertical_alignment="center")
            who.markdown(f"**{desk.label}**" + (f" · {r.person}" if r.person else ""))
            state.markdown(f":{colour}-badge[:material/{icon}: {label}] {r.when}")
            st.markdown(f"**Why they are asked:** {r.because}")
            st.markdown(f"**What the AI audit found:** {r.ai}")
    with st.expander("Who can be asked to sign off"):
        st.markdown("\n".join(f"- **{d.label}**: {d.covers}" for d in data.desks.values()))


def _evidence(item: StoredSubmission, mock: MockActivity, key: str, links: bool = True, service=None, who: str | None = None) -> None:
    m, d = item.manifest, item.decision
    if not (service and who and item.status == "approved" and _heading_with_value(item, service, who, key, mock)):
        st.subheader(_esc(m.name))
    headline = _status(item) + ("" if d.summary() == display_status(item) else f" **{d.summary()}**")
    st.markdown(f"{headline} · {m.type} · v{_esc(m.version)} · owner {_esc(m.owner)} ({_esc(m.team)})")
    st.markdown(f"**Use case:** {_esc(m.purpose)}")
    st.markdown(f"**Regions:** {_regions(item)}")
    _signoffs_box(item)
    left, right = st.columns([3, 2])
    with left:
        st.markdown("##### Checks")
        for n, check in enumerate(d.checks(), 1):
            st.markdown(f"{n}. {CHECK_DOT[check.key]} **{check.name}** :{CHECK_COLOUR[check.status]}-badge[{check.status}] {_esc(check.detail)}")
        st.markdown("##### Findings")
        _findings(d.findings)
        _code_reading_box(d)
        _ai_act_box(d)
        _advice_box(item, key)
        if d.similar:
            st.markdown("##### Similar tools already in the catalogue (advisory)")
            _similar_list(d.similar, key, links)
        if d.compare:
            _compare_box(d.compare)
        _audit_box(item)
    with right:
        a = mock.of(m.name)
        st.markdown(f"##### Usage ({SAMPLE})")
        st.metric("Runs in the last 30 days", a.runs_30d)
        if a.teams_using:
            st.bar_chart(a.teams_using, horizontal=True)
        st.markdown(f"##### Forks: {len(a.forks)} ({SAMPLE})")
        for fork in a.forks:
            st.markdown(f"- **{fork.by}** ({fork.team}): {fork.note}. _{fork.status}_")
        file_name, data = tool_zip(item)
        st.download_button("Download tool files (.zip)", data, file_name=file_name, mime="application/zip", key=f"download-{key}-{item.id}")
        if st.button("Fork this tool", key=f"fork-{key}-{item.id}"):
            _fork_notice()


def _pick(items: list[StoredSubmission], key: str) -> StoredSubmission | None:
    if not items:
        st.info("Nothing here yet.")
        return None
    chosen = st.selectbox("Open a tool", items, format_func=lambda i: f"{i.manifest.name}  ·  {display_status(i)}  ·  failed checks: {failed_checks(i.decision)}", key=f"pick-{key}")
    return chosen


def _builder_view(who: str, items: list[StoredSubmission], service, store, mock: MockActivity) -> None:
    st.header(f"My tools: {who}")
    mine = [i for i in items if i.manifest.owner == who]
    runs = sum(mock.of(i.manifest.name).runs_30d for i in mine)
    forks = sum(len(mock.of(i.manifest.name).forks) for i in mine)
    for column, (label, value) in zip(st.columns(5), [("Tools I built", len(mine)), ("Approved", sum(display_status(i) == "Approved" for i in mine)), ("In review or blocked", sum(display_status(i) in ("In review", "Blocked") for i in mine)), (f"Runs, 30 days ({SAMPLE})", runs), (f"Forks ({SAMPLE})", forks)]):
        column.metric(label, value)

    tabs = st.tabs(["My tools", "Catalogue", "Team value", "Upload a tool"])
    with tabs[0]:
        st.dataframe([_row(i, mock) for i in mine], hide_index=True, width="stretch")
        if chosen := _pick(mine, "mine"):
            _evidence(chosen, mock, "mine", service=service, who=who)
    with tabs[1]:
        st.caption("Approved tools anyone in Northwind can use. See who built them, who uses them and who has improved them.")
        approved = [i for i in items if display_status(i) == "Approved"]
        st.dataframe([_row(i, mock) for i in approved], hide_index=True, width="stretch")
        if chosen := _pick(approved, "catalogue"):
            _evidence(chosen, mock, "catalogue", service=service, who=who)
    with tabs[2]:
        _team_value(who, service, mock)
    with tabs[3]:
        _upload_tab(who, service, store, mock)


def _heading_with_value(item: StoredSubmission, service, who: str, key: str, mock: MockActivity) -> bool:
    """The tool's name with what it has given so far on the same line: time saved, CHF so far, and likes. Someone else's tool gets a heart to click; your own shows its likes. False when there is nothing to show."""
    tool = next((t for t in service.value(usage_from(mock)).tools if t.id == item.id), None)
    if tool is None:  # the demo was reset while this page was open: fall back to a plain heading
        return False
    likers = service.liked_by(item.id)
    name, saved, worth, hearts = st.columns([6, 1.7, 2.1, 1.1], vertical_alignment="center")
    name.subheader(_esc(item.manifest.name))
    if tool.claimed:
        saved.markdown(f":green-badge[:material/schedule: {tool.hours_to_date:,.0f} h saved]", help="Time this tool has saved for everyone who uses it, so far.")
        worth.markdown(f":green-badge[:material/savings: {_chf(tool.builder_chf_to_date)} so far]", help="What that time is worth, so far.")
    who_likes = "Liked by " + ", ".join(likers) if likers else "Nobody has liked it yet."
    if who == item.manifest.owner:
        hearts.markdown(f":red-badge[:material/favorite: {len(likers)}]", help=who_likes)
    else:
        mine = who in likers
        if hearts.button(str(len(likers)), icon=":material/favorite:" if mine else ":material/favorite_border:", type="primary" if mine else "secondary", key=f"like-{key}-{item.id}", help=f"{who_likes}. Click to take your like back." if mine else f"{who_likes} Click to like it."):
            try:
                service.unlike(item.id, who) if mine else service.like(item.id, who)
            except GateError as exc:
                st.error(str(exc))
            else:
                st.rerun()
    return True


def _team_value(who: str, service, mock: MockActivity) -> None:
    """The headline numbers for my team and for the company, and the most liked tools. No review times, rates or AI cost: those are the manager's."""
    r = service.value(usage_from(mock))
    team = mock.people[who].team
    st.caption("What the live tools have saved so far, as claimed by their builders, and how much colleagues like them. Usage history is sample data. The detailed figures (review time saved, rates, AI cost, net value) are on the manager's Value tab.")
    for label, t in ((f"My team ({team})", r.by_team.get(team)), ("The whole company", r.total)):
        st.markdown(f"##### {label}")
        t = t or r.total.model_copy(update={k: 0 for k in ("tools_live", "hours_saved_to_date", "builder_chf_to_date", "likes")})
        for column, (name, value) in zip(st.columns(4), [("Live tools", t.tools_live), ("Time saved so far", f"{t.hours_saved_to_date:,.0f} h"), ("Worth so far (claimed)", _chf(t.builder_chf_to_date)), ("Likes", t.likes)]):
            column.metric(name, value)
    st.markdown("##### Live tools, most liked first")
    live = sorted((t for t in r.tools if t.status == "approved"), key=lambda t: (-t.likes, -t.builder_chf_to_date))
    st.dataframe([{"Tool": t.name, "Team": t.team, "Owner": t.owner, "Time saved so far (h)": round(t.hours_to_date) if t.claimed else None, "Worth so far (CHF)": round(t.builder_chf_to_date) if t.claimed else None, "Likes": t.likes, "My team": "yes" if t.team == team else ""} for t in live], hide_index=True, width="stretch")


def _upload_tab(who: str, service, store, mock: MockActivity) -> None:
    st.caption("Drag in `tool.yaml` plus your tool's file (SKILL.md, workflow.json, main.py or main.ts). Ready-made examples are in the demo_uploads/ folder. The box clears after each submit, so the next upload starts fresh.")
    round_ = st.session_state.get("upload_round", 0)
    uploaded = st.file_uploader("Tool files", accept_multiple_files=True, key=f"upload-{st.session_state.get('view-gen', 0)}-{round_}")  # a new person gets a new, empty box
    if uploaded:
        _upload_actions(who, service, {f.name: f.getvalue() for f in uploaded}, round_)
    submitted = st.session_state.get("submitted")
    if submitted and (item := next((i for i in store.all() if i.id == submitted), None)):
        st.divider()
        st.markdown("#### Result for the tool you just submitted (it is now under My tools)")
        _evidence(item, mock, "upload-result")


def _value_inputs(manifest: Manifest, round_: int) -> Value | None:
    """What the tool saves, as the builder sees it. Optional: 0 hours means no claim. It is shown as claimed and no check reads it."""
    st.markdown("##### What will this tool save? (optional)")
    declared, key = manifest.value, f"{round_}-{manifest.name}"
    hours, users, rate = st.columns(3)
    h = hours.number_input("Hours saved per week, per person", 0.0, 40.0, declared.hours_saved_per_week if declared else 0.0, 0.5, key=f"value-hours-{key}")
    n = users.number_input("People using it", 1, 100_000, declared.users if declared else 1, key=f"value-users-{key}")
    r = rate.number_input("Their hourly cost (CHF)", 50.0, 500.0, declared.hourly_rate_chf if declared else 60.0, 5.0, key=f"value-rate-{key}", help="An hourly rate, not a salary. The minimum is CHF 50.")
    if h <= 0:
        st.caption("No saving declared. It will not appear on the value dashboard.")
        return None
    weeks = load_assumptions(DATA).weeks_per_year
    st.info(f"About **CHF {h * n * weeks * r:,.0f} a year** if it keeps running ({h:g} h × {n} people × {weeks} weeks × CHF {r:g}). This is your claim: it is shown as *claimed* and is not checked.")
    return Value(hours_saved_per_week=h, users=n, hourly_rate_chf=r)


def _upload_actions(who: str, service, files: dict[str, bytes], round_: int) -> None:
    try:
        manifest = preview_upload(files)
    except GateError as exc:
        st.error(str(exc))
        return
    st.markdown(f"**{_esc(manifest.name)}** · {manifest.type} · owner {_esc(manifest.owner)} ({_esc(manifest.team)}) · regions: {', '.join(r.upper() for r in manifest.regions)}")
    st.markdown(f"**Use case:** {_esc(manifest.purpose)}")
    if manifest.owner != who:
        st.error(f"This tool.yaml names {manifest.owner} as the owner. Pick {manifest.owner} in the sidebar to upload it.")
        return
    claim = _value_inputs(manifest, round_)
    files = with_value(files, claim, manifest.value)
    files = with_ai_system(files, _ai_act_inputs(manifest, files, round_), manifest.ai_system)
    check, submit = st.columns(2)
    if check.button("1. Check for similar tools first", width="stretch"):
        _, found, verdicts = compare_upload(service, files)
        st.session_state["checked"] = (manifest.name, found, verdicts)  # kept, so the Open links still exist on the next rerun
    if (checked := st.session_state.get("checked")) and checked[0] == manifest.name:
        if checked[1]:
            st.warning("Something like this already exists. Open it to take a look, then reuse it or say how yours differs.")
            _similar_list(checked[1], "upload")
            if checked[2]:
                _compare_box(checked[2])
        else:
            st.success("Nothing similar in the catalogue. Go ahead and push.")
    if submit.button("2. Submit to the gate", type="primary", width="stretch"):
        st.session_state["submitted"] = submit_upload(service, files).id
        st.session_state["upload_round"] = round_ + 1  # a new uploader key empties the box
        st.session_state.pop("checked", None)
        st.rerun()  # so the tiles and the My tools table include the new tool


def _row(i: StoredSubmission, mock: MockActivity) -> dict:
    a = mock.of(i.manifest.name)
    return {"Tool": i.manifest.name, "Owner": i.manifest.owner, "Team": i.manifest.team, "Type": i.manifest.type, "Status": display_status(i), "Decision": i.decision.summary(), "Failed checks": failed_checks(i.decision), "Findings": finding_counts(i.decision), f"Runs 30d ({SAMPLE})": a.runs_30d, f"Forks ({SAMPLE})": len(a.forks)}


def _manager_view(who: str, items: list[StoredSubmission], service, audit, mock: MockActivity) -> None:
    team_tab, value_tab = st.tabs(["My team", "Value"])
    with team_tab:
        _team_view(who, items, service, audit, mock)
    with value_tab:
        _value_tab(service, mock)


def _chf(x: float) -> str:
    return f"CHF {x:,.0f}"


def _value_tab(service, mock: MockActivity) -> None:
    """What the gate and the tools behind it are worth. The builders' figures are claims; the review times are assumptions."""
    r = service.value(usage_from(mock))
    t, a = r.total, r.assumptions
    st.header("Value")
    st.caption("Hours and CHF saved: by the people who use the tools (as claimed by their builders) and by the review work the checks took over from managers, security and legal. Usage history is sample data; review times and rates are placeholder assumptions (see below).")
    for column, (label, value, hint) in zip(st.columns(4), [
        ("Hours saved by users", f"{t.hours_saved_to_date:,.0f} h", f"{_chf(t.builder_chf_to_date)} (claimed)"),
        ("Review time saved", f"{t.review_hours_saved:,.0f} h", f"{_chf(t.review_chf_saved)} (managers, security, legal)"),
        ("Duplicate builds flagged", f"{t.duplicates_flagged}", f"{_chf(t.duplicate_chf)} (estimate)"),
        ("Net value", _chf(t.net_chf), f"after {_chf(t.ai_cost_chf)} of AI cost"),
    ]):
        column.metric(label, value, hint, delta_color="off")
    for column, (label, value) in zip(st.columns(5), [("Tools checked", t.tools_checked), ("Live", t.tools_live), ("Likes from colleagues", t.likes), ("Blocked by the gate", t.blocked), ("Secrets caught", t.secrets_caught)]):
        column.metric(label, value)
    st.caption(f"Yearly run-rate of the live tools, as claimed: **{_chf(t.yearly_run_rate_chf)}**. Likes, blocked tools and secrets caught are counted, not priced (the likes after a demo reset are scripted sample data; new ones come from the Like button). Builders and their teams see a short version of this (time saved, CHF so far, likes) on their own tab.")

    st.subheader("By team")
    st.dataframe([{"Team": team, "Live tools": x.tools_live, "Hours saved by users": round(x.hours_saved_to_date), "Saved by users (CHF)": round(x.builder_chf_to_date), "Review time saved (h)": round(x.review_hours_saved, 1), "Review saved (CHF)": round(x.review_chf_saved), "Net (CHF)": round(x.net_chf), "Likes": x.likes} for team, x in r.by_team.items()], hide_index=True, width="stretch")
    st.subheader("By tool")
    st.dataframe([{"Tool": x.name, "Team": x.team, "Status": x.status.capitalize(), "Claim": f"{x.hours_per_week_per_user:g} h/week × {x.users} people × CHF {x.rate_chf:g}" if x.claimed else "no claim", "Runs, last 30 days (sample)": x.runs_30d or None, "Run-rate (CHF/year)": round(x.yearly_chf) if x.status == "approved" else None, "Saved by users to date (CHF)": round(x.builder_chf_to_date), "Review saved (CHF)": round(x.review_saved_chf), "Net (CHF)": round(x.net_chf), "Likes": x.likes} for x in sorted(r.tools, key=lambda x: -x.net_chf)], hide_index=True, width="stretch")
    st.download_button("Download the table (.csv)", tools_csv(r), file_name="gate-value.csv", mime="text/csv")

    st.subheader("What if more people push tools?")
    per_month = st.slider("Tools submitted per month", 1, 100, 10)
    p = project(r, per_month)
    st.metric("Yearly run-rate after 12 months", _chf(p.run_rate_chf), f"{p.tools_in_a_year} tools, {p.approval_rate:.0%} approved", delta_color="off")
    st.caption(f"{p.tools_in_a_year} tools × ({p.approval_rate:.0%} approved × {_chf(p.average_yearly_chf_per_live_tool)} average a year + {_chf(p.average_review_chf_per_tool)} review time saved each). A what-if from today's averages, not a forecast.")

    with st.expander("How this is calculated, and what is assumed"):
        steps = a.manual_review_minutes
        step_text = ", ".join(f"{k.replace('_', ' ')} {s.minutes:g} min" for k, s in steps.items())
        st.markdown(
            f"- **Saved by users** = hours per week per person × people × weeks live × hourly rate. Only approved tools count; the numbers are what the builder claimed.\n"
            f"- **Review time saved** = what a manual review would take ({step_text} = **{a.manual_minutes:g} min**, at the reviewer's hourly rate) minus the time a person still spends: {a.with_gate_minutes.base:g} min plus {a.with_gate_minutes.per_finding_to_read:g} min per {a.findings_to_read_from}-or-above finding.\n"
            f"- **Duplicate builds flagged** = the compare agent said *reuse it* and the tool was not approved: {a.duplicate_build_hours:g} build hours at the builder's rate, counted once.\n"
            f"- **Net value** = saved by users + review time saved + duplicates − AI cost (USD × {a.usd_to_chf:g}; only where a price is set).\n"
            "- **Rates (CHF/hour):** " + ", ".join(f"{k} {v:g}" for k, v in a.rates_chf_per_hour.items()) + ". A builder's own rate is at least CHF 50.\n"
            "- **These are placeholders**, in `data/value_assumptions.json`: confirm the rates with Finance/HR and replace the review times with measured ones before quoting a figure."
        )


def _team_view(who: str, items: list[StoredSubmission], service, audit, mock: MockActivity) -> None:
    team = mock.people[who].team
    st.header(f"My team: {team}")
    mine = [i for i in items if i.manifest.team == team]
    events = audit.events()
    for column, (label, value) in zip(st.columns(5), [("Tools", len(mine)), ("Awaiting review", sum(display_status(i) == "In review" for i in mine)), ("Blocked", sum(display_status(i) == "Blocked" for i in mine)), ("Approved", sum(display_status(i) == "Approved" for i in mine)), ("Severity changes by reviewers", sum(e["event"] == "severity_changed" for e in events))]):
        column.metric(label, value)

    st.subheader("What my team has built")
    st.dataframe([{k: v for k, v in _row(i, mock).items() if k != "Team"} for i in mine], hide_index=True, width="stretch")  # every row is this team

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
    if item.manifest.owner == who:
        st.caption("You built this tool, so someone else has to approve it or change its findings.")
    approve, reject = st.columns(2)
    for column, outcome in ((approve, "approved"), (reject, "rejected")):
        if column.button(outcome.capitalize()[:-1] if outcome == "approved" else "Reject", key=f"{outcome}-{item.id}", width="stretch"):
            try:
                service.review(item.id, outcome, who, comment)
            except GateError as exc:
                st.error(str(exc))
            else:
                st.rerun()


KEEP_ON_SWITCH = ("view-role", "view-person", "view-gen")  # the two pickers themselves, and the counter that gives each view its own upload box


def _switch_view(role_changed: bool = False) -> None:
    """A different person or role is a different view: nothing the last person did on screen (the result of their upload, their comparison, the files in their box, what they had open) is carried over.
    What they submitted stays in the database, under their name."""
    generation = st.session_state.get("view-gen", 0) + 1
    for key in list(st.session_state):
        if key not in KEEP_ON_SWITCH:
            del st.session_state[key]
    if role_changed:
        st.session_state.pop("view-person", None)  # the list of people is different: start from its first
    st.session_state["view-gen"] = generation


def main() -> None:
    st.set_page_config(page_title="AI Trust Hub", layout="wide")
    service, store, audit = _backend()
    mock = _mock()
    with st.sidebar:
        st.title("AI Trust Hub")
        role = st.radio("View as", ["Builder", "Manager"], key="view-role", on_change=_switch_view, args=(True,))
        people = [p for p, info in mock.people.items() if role == "Builder" or info.role == "manager"]
        who = st.selectbox("Person", people, format_func=lambda p: f"{p} ({mock.people[p].team})", key="view-person", on_change=_switch_view)
        st.caption(f"Status, findings, law references and duplicate matches are real gate output. Usage and fork numbers are {SAMPLE}.")
        if st.button("Reset demo data"):
            reset_demo(DATA, DB)
            st.cache_resource.clear()
            st.rerun()
    items = store.all()
    if role == "Builder":
        _builder_view(who, items, service, store, mock)
    else:
        _manager_view(who, items, service, audit, mock)


main()
