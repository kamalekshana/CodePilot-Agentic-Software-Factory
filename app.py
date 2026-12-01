"""CodePilot: Agentic Software Factory â€” Architectural Studio UI."""

import json
from pathlib import Path
import streamlit as st

from core.llm_client import LLMClient
from services.application_workflow import ApplicationWorkflow

st.set_page_config(
    page_title="CodePilot â€” Agentic Software Factory",
    page_icon="â–ª",
    layout="wide",
    initial_sidebar_state="expanded",
)

# --- Architectural Studio Theme (Dot-Grid + Phase-Coded Pipeline) ---
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');

    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    }

    /* Subtle engineering dot-grid background */
    .stApp {
        background-color: #09090B;
        background-image: radial-gradient(#1F1F23 1px, transparent 1px);
        background-size: 22px 22px;
        color: #FAFAFA;
    }

    [data-testid="stSidebar"] {
        background-color: #0C0C0F;
        border-right: 1px solid #27272A;
    }
    [data-testid="stSidebar"] .block-container {
        padding-top: 1.2rem;
        padding-bottom: 1.2rem;
    }
    .block-container {
        padding-top: 3.75rem;
        padding-bottom: 2.5rem;
        max-width: 1340px;
    }

    /* Hero Header with Emerald Left Accent Spine */
    .studio-header {
        background: linear-gradient(90deg, rgba(16, 185, 129, 0.06) 0%, #111114 35%, #111114 100%);
        border: 1px solid #27272A;
        border-left: 3px solid #10B981;
        border-radius: 10px;
        padding: 1.35rem 1.75rem;
        margin-bottom: 1rem;
    }
    .studio-meta {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.72rem;
        color: #10B981;
        letter-spacing: 0.07em;
        text-transform: uppercase;
        display: flex;
        align-items: center;
        gap: 0.55rem;
        margin-bottom: 0.45rem;
    }
    .status-dot {
        height: 7px;
        width: 7px;
        background-color: #10B981;
        border-radius: 50%;
        box-shadow: 0 0 8px #10B981;
        display: inline-block;
    }
    .studio-title {
        font-size: 1.85rem;
        font-weight: 800;
        color: #FAFAFA;
        letter-spacing: -0.025em;
        margin: 0;
    }
    .studio-subtitle {
        color: #A1A1AA;
        font-size: 0.9rem;
        margin-top: 0.35rem;
        margin-bottom: 0;
    }

    /* System Topology Flow Strip */
    .topology-bar {
        display: grid;
        grid-template-columns: 1fr auto 1fr auto 1fr auto 1fr;
        align-items: center;
        gap: 0.6rem;
        background-color: #0E0E12;
        border: 1px solid #27272A;
        border-radius: 8px;
        padding: 0.7rem 1rem;
        margin-bottom: 1.25rem;
    }
    .topo-node {
        background-color: #141418;
        border: 1px solid #27272A;
        border-radius: 6px;
        padding: 0.45rem 0.7rem;
        text-align: center;
    }
    .topo-tag {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.64rem;
        color: #71717A;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    .topo-label {
        font-size: 0.8rem;
        font-weight: 600;
        color: #E4E4E7;
    }
    .topo-arrow {
        font-family: 'JetBrains Mono', monospace;
        color: #52525B;
        font-size: 0.85rem;
    }

    /* KPI Strip */
    .kpi-box {
        background-color: #111114;
        border: 1px solid #27272A;
        border-radius: 8px;
        padding: 0.9rem 1.1rem;
    }
    .kpi-label {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.68rem;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: #71717A;
        margin-bottom: 0.25rem;
    }
    .kpi-val {
        font-size: 1.22rem;
        font-weight: 700;
        color: #F4F4F5;
    }

    /* Pipeline Stepper */
    .stage-pill {
        background-color: #111114;
        border: 1px solid #27272A;
        border-radius: 6px;
        padding: 0.6rem 0.75rem;
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.74rem;
        text-align: center;
        color: #71717A;
    }
    .stage-done {
        border-color: #065F46;
        background-color: rgba(16, 185, 129, 0.09);
        color: #34D399;
    }
    .stage-active {
        border-color: #92400E;
        background-color: rgba(245, 158, 11, 0.1);
        color: #FBBF24;
    }
    .stage-failed {
        border-color: #991B1B;
        background-color: rgba(239, 68, 68, 0.09);
        color: #F87171;
    }

    /* Phase-Coded 7-Agent Architecture Rows */
    .agent-row {
        display: grid;
        grid-template-columns: 78px 115px 195px 1fr 185px;
        align-items: center;
        gap: 0.9rem;
        background-color: #111114;
        border: 1px solid #27272A;
        border-radius: 8px;
        padding: 0.75rem 1.1rem;
        margin-bottom: 0.5rem;
        transition: transform 0.15s ease, border-color 0.15s ease;
    }
    .agent-row:hover {
        border-color: #3F3F46;
        transform: translateX(3px);
    }
    .agent-id {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.74rem;
        color: #A1A1AA;
        font-weight: 600;
    }
    .phase-badge {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.66rem;
        font-weight: 600;
        padding: 0.18rem 0.45rem;
        border-radius: 4px;
        text-align: center;
        letter-spacing: 0.04em;
    }
    .phase-design {
        background: rgba(56, 189, 248, 0.1);
        color: #38BDF8;
        border: 1px solid rgba(56, 189, 248, 0.25);
    }
    .phase-build {
        background: rgba(16, 185, 129, 0.1);
        color: #34D399;
        border: 1px solid rgba(16, 185, 129, 0.25);
    }
    .phase-verify {
        background: rgba(245, 158, 11, 0.1);
        color: #FBBF24;
        border: 1px solid rgba(245, 158, 11, 0.25);
    }
    .phase-docs {
        background: rgba(167, 139, 250, 0.1);
        color: #A78BFA;
        border: 1px solid rgba(167, 139, 250, 0.25);
    }
    .agent-name {
        font-size: 0.92rem;
        font-weight: 600;
        color: #F4F4F5;
    }
    .agent-role {
        font-size: 0.84rem;
        color: #A1A1AA;
    }
    .agent-artifact {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.72rem;
        color: #D4D4D8;
        background-color: #18181B;
        border: 1px solid #27272A;
        border-radius: 4px;
        padding: 0.22rem 0.55rem;
        text-align: right;
    }

    /* Sidebar Guardrail Tags */
    .guardrail-grid {
        display: flex;
        flex-wrap: wrap;
        gap: 0.35rem;
        margin-top: 0.4rem;
    }
    .guardrail-tag {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.67rem;
        color: #A1A1AA;
        background-color: #141418;
        border: 1px solid #27272A;
        border-radius: 4px;
        padding: 0.22rem 0.5rem;
    }

    /* Emerald Primary Action Button */
    .stButton > button[kind="primary"],
    [data-testid="stFormSubmitButton"] > button {
        background-color: #10B981 !important;
        color: #052E16 !important;
        border: 1px solid #34D399 !important;
        font-weight: 700 !important;
        letter-spacing: 0.01em;
    }
    .stButton > button[kind="primary"]:hover,
    [data-testid="stFormSubmitButton"] > button:hover {
        background-color: #34D399 !important;
        color: #022C22 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

BLUEPRINTS = {
    "Custom Specification": ("", ""),
    "Calculator CLI": (
        "Calculator CLI",
        "Build a modular Python Calculator CLI application with basic arithmetic "
        "(add, subtract, multiply, divide with zero-division handling), calculation "
        "history tracking, input validation, and comprehensive pytest unit tests.",
    ),
    "Expense Tracker CLI": (
        "Expense Tracker CLI",
        "Build a modular Python Expense Tracker CLI application in a flat root package "
        "(models.py, storage.py, service.py, cli.py) with JSON file persistence, input "
        "validation for negative amounts and empty categories, summary reporting by "
        "category, and pytest unit tests.",
    ),
    "Pharmacy Inventory System": (
        "Pharmacy Inventory Management System",
        "Build a modular Python Pharmacy Inventory Management System with medicine "
        "stock tracking, expiry date alerts, low-stock warnings, sales recording, "
        "persistent JSON storage, input validation, and automated pytest tests.",
    ),
}

if "application_workflow" not in st.session_state:
    st.session_state.application_workflow = None
if "workflow_error" not in st.session_state:
    st.session_state.workflow_error = None
if "selected_blueprint" not in st.session_state:
    st.session_state.selected_blueprint = "Custom Specification"


def workflow():
    return st.session_state.application_workflow


def start_workflow(name: str, requirements: str):
    try:
        instance = ApplicationWorkflow(LLMClient())
        st.session_state.application_workflow = instance
        st.session_state.workflow_error = None
        with st.spinner("Running requirements analysis, architecture design, and task planning..."):
            instance.start(name, requirements)
    except Exception as exc:
        st.session_state.workflow_error = f"{type(exc).__name__}: {exc}"


def process_approval(approval_id: str, action: str, approve: bool):
    instance = workflow()
    if instance is None:
        st.session_state.workflow_error = "No active workflow was found."
        return
    try:
        if not approve:
            instance.reject_approval(approval_id)
            return

        active = instance.get_state().get("pending_approval") or {}
        if active.get("approval_id") != approval_id:
            raise PermissionError("This is no longer the active approval.")

        request = instance.approval_manager.get_request(approval_id)
        if request.action != action or request.status.value != "pending":
            raise PermissionError("This approval is stale or already processed.")

        instance.approval_manager.approve(approval_id)
        with st.spinner(f"Executing stage: {action.replace('_', ' ')}..."):
            if action == "approve_plan":
                instance.approve_plan(approval_id)
            elif action == "generate_project":
                instance.generate_code(approval_id)
            elif action == "run_tests":
                instance.continue_after_test_approval(approval_id)
            elif action == "apply_code_fix":
                instance.continue_after_fix_approval(approval_id)
            else:
                raise ValueError(f"Unsupported approval action: {action}")
        st.session_state.workflow_error = None
    except Exception as exc:
        st.session_state.workflow_error = f"{type(exc).__name__}: {exc}"


# --- Header & Architecture Topology Strip ---
st.markdown(
    """
    <div class="studio-header">
        <div class="studio-meta">
            <span class="status-dot"></span>
            <span>CODEPILOT STUDIO &bull; v1.0.0 &bull; HUMAN-SUPERVISED AGENTIC FACTORY</span>
        </div>
        <h1 class="studio-title">CodePilot: Agentic Software Factory</h1>
        <p class="studio-subtitle">
            Deterministic multi-agent software engineering pipeline with human approval gates,
            SHA-256 workspace integrity, isolated pytest verification, and bounded self-healing.
        </p>
    </div>
    <div class="topology-bar">
        <div class="topo-node">
            <div class="topo-tag">Control Layer</div>
            <div class="topo-label">Human Approval Gates</div>
        </div>
        <div class="topo-arrow">â‡„</div>
        <div class="topo-node">
            <div class="topo-tag">Coordination</div>
            <div class="topo-label">State &amp; Workflow Engine</div>
        </div>
        <div class="topo-arrow">â‡„</div>
        <div class="topo-node">
            <div class="topo-tag">Execution Swarm</div>
            <div class="topo-label">7 Specialized Agents</div>
        </div>
        <div class="topo-arrow">â‡„</div>
        <div class="topo-node">
            <div class="topo-tag">Sandbox</div>
            <div class="topo-label">Workspace + Pytest Runner</div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- Sidebar ---
with st.sidebar:
    st.markdown("#### Project Configuration")
    blueprint = st.selectbox(
        "Blueprint Template",
        options=list(BLUEPRINTS.keys()),
        index=list(BLUEPRINTS.keys()).index(st.session_state.selected_blueprint),
    )
    if blueprint != st.session_state.selected_blueprint:
        st.session_state.selected_blueprint = blueprint
        st.rerun()

    default_name, default_reqs = BLUEPRINTS[blueprint]

    with st.form("project_request_form"):
        name = st.text_input(
            "Project Name",
            value=default_name,
            placeholder="Expense Tracker CLI",
        )
        requirements = st.text_area(
            "Technical Specifications",
            value=default_reqs,
            height=175,
            placeholder="Specify modules, persistence format, validation rules, and test scope...",
        )
        submitted = st.form_submit_button(
            "Initialize Build Pipeline", use_container_width=True
        )

    if submitted:
        if not name.strip():
            st.error("Project name is required.")
        elif not requirements.strip():
            st.error("Technical specifications are required.")
        else:
            start_workflow(name.strip(), requirements.strip())
            st.rerun()

    if workflow() is not None:
        if st.button("Reset Workspace Session", use_container_width=True):
            st.session_state.application_workflow = None
            st.session_state.workflow_error = None
            st.rerun()

    st.divider()
    st.markdown("**Active Guardrails**")
    st.markdown(
        """
        <div class="guardrail-grid">
            <span class="guardrail-tag">HITL Approval Gates</span>
            <span class="guardrail-tag">SHA-256 Integrity</span>
            <span class="guardrail-tag">Bounded Retry Loop</span>
            <span class="guardrail-tag">Project 1 Bridge</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

if st.session_state.workflow_error:
    st.error(st.session_state.workflow_error)

instance = workflow()

# --- Landing State ---
if instance is None:
    st.markdown("#### Coordinated 7-Agent Pipeline")

    pipeline_spec = [
        ("AGENT 01", "DESIGN", "phase-design", "Requirements Agent", "Extracts structured functional, non-functional, and edge-case specs.", "requirements.md"),
        ("AGENT 02", "DESIGN", "phase-design", "Architect Agent", "Defines module boundaries, interfaces, and persistence schemas.", "architecture.md"),
        ("AGENT 03", "DESIGN", "phase-design", "Planner Agent", "Builds an ordered, dependency-aware task execution manifest.", "planning_manifest.json"),
        ("AGENT 04", "BUILD", "phase-build", "Coding Agent", "Synthesizes syntax-checked Python modules via Project 1 adapter.", "*.py modules"),
        ("AGENT 05", "VERIFY", "phase-verify", "Testing Agent", "Executes isolated pytest suites inside the target workspace.", "test_report.md"),
        ("AGENT 06", "VERIFY", "phase-verify", "Debugging Agent", "Analyses tracebacks and emits schema-validated FixTasks.", "FixTask JSON"),
        ("AGENT 07", "DELIVER", "phase-docs", "Documentation Agent", "Generates project README and technical architecture docs.", "README.md"),
    ]
    for aid, phase_label, phase_cls, aname, arole, aout in pipeline_spec:
        st.markdown(
            f"""
            <div class="agent-row">
                <div class="agent-id">{aid}</div>
                <div class="phase-badge {phase_cls}">{phase_label}</div>
                <div class="agent-name">{aname}</div>
                <div class="agent-role">{arole}</div>
                <div class="agent-artifact">{aout}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    st.stop()

# --- Active Workflow View ---
state = instance.get_state()
status = state.get("status", "unknown")
directory = state.get("workspace") or state.get("project_dir")
all_approvals = instance.get_approvals()
active = state.get("pending_approval")

files = []
if directory:
    try:
        files = instance.workspace_manager.list_files(directory)
    except Exception:
        files = []

# KPI Strip
k1, k2, k3, k4 = st.columns(4)
approved_count = sum(1 for a in all_approvals if a["status"] == "approved")
kpis = [
    ("PROJECT", state.get("project_name", "Untitled")),
    ("STATUS", status.replace("_", " ").upper()),
    ("APPROVAL GATES", f"{approved_count} / {len(all_approvals)} Approved"),
    ("ARTIFACTS", f"{len(files)} Files"),
]
for col, (label, val) in zip([k1, k2, k3, k4], kpis):
    with col:
        st.markdown(
            f"""
            <div class="kpi-box">
                <div class="kpi-label">{label}</div>
                <div class="kpi-val">{val}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

st.write("")

# 6-Stage Progress Strip
stage_steps = [
    ("01. PLANNING", bool(state.get("planning_result")), False),
    ("02. PLAN GATE", any(a["action"] == "approve_plan" and a["status"] == "approved" for a in all_approvals), active and active.get("action") == "approve_plan"),
    ("03. CODE GEN", bool(state.get("coding_result")), active and active.get("action") == "generate_project"),
    ("04. TEST GATE", any(a["action"] == "run_tests" and a["status"] == "approved" for a in all_approvals), active and active.get("action") == "run_tests"),
    ("05. TEST & DEBUG", status == "completed" or bool(state.get("documentation_result")), active and active.get("action") == "apply_code_fix"),
    ("06. DOCS", bool(state.get("documentation_result")), False),
]
step_cols = st.columns(len(stage_steps))
for col, (label, done, is_active) in zip(step_cols, stage_steps):
    with col:
        if done:
            st.markdown(f'<div class="stage-pill stage-done">âœ“ {label}</div>', unsafe_allow_html=True)
        elif status == "failed" and label == "05. TEST & DEBUG":
            st.markdown(f'<div class="stage-pill stage-failed">âœ• {label}</div>', unsafe_allow_html=True)
        elif is_active:
            st.markdown(f'<div class="stage-pill stage-active">â— {label}</div>', unsafe_allow_html=True)
        else:
            st.markdown(f'<div class="stage-pill">{label}</div>', unsafe_allow_html=True)

st.write("")

# --- Workspace Tabs ---
tab_gate, tab_plan, tab_files, tab_logs = st.tabs(
    [
        "Human Approval Center",
        "Architecture & Plan",
        f"Workspace Files ({len(files)})",
        f"Audit Log ({len(state.get('events', []))})",
    ]
)

with tab_gate:
    if active and active.get("status") == "pending":
        action = active.get("action", "")
        approval_id = active.get("approval_id", "")
        action_title = action.replace("_", " ").upper()

        with st.container(border=True):
            st.markdown(f"**PENDING AUTHORIZATION â€” `{action_title}`**")
            if active.get("resource"):
                st.caption(f"Target: `{active['resource']}`  |  Request ID: `{approval_id}`")
            else:
                st.caption(f"Request ID: `{approval_id}`")

            details = active.get("details")
            if isinstance(details, dict) and details:
                st.code(json.dumps(details, indent=2), language="json")
            elif details:
                st.write(details)

            b1, b2 = st.columns(2)
            if b1.button(
                "Approve and Continue",
                key=f"approve_{approval_id}",
                type="primary",
                use_container_width=True,
            ):
                process_approval(approval_id, action, True)
                st.rerun()
            if b2.button(
                "Reject Action",
                key=f"reject_{approval_id}",
                use_container_width=True,
            ):
                process_approval(approval_id, action, False)
                st.rerun()

    elif status == "completed":
        st.success("Pipeline completed successfully. All stages verified and documentation generated.")
    elif status == "rejected":
        st.warning("Pipeline halted at human approval gate.")
    elif status == "failed":
        st.error(f"Pipeline halted: {state.get('error', 'Maximum correction attempts reached.')}")
    else:
        st.info(f"Current pipeline status: {status.replace('_', ' ').title()}")

    for title, key in [
        ("Code Generation Output", "coding_result"),
        ("Testing & Debugging Output", "test_result"),
        ("Documentation Output", "documentation_result"),
    ]:
        value = state.get(key)
        if value:
            with st.expander(title, expanded=(key == "test_result")):
                st.json(value)

with tab_plan:
    planning = state.get("planning_result")
    if not planning:
        st.info("Planning artifacts will appear here once the Planning stage completes.")
    else:
        p1, p2 = st.columns(2)
        with p1:
            with st.container(border=True):
                st.markdown("##### Requirements Analysis")
                st.write(planning.get("requirements", "Not available"))
            with st.container(border=True):
                st.markdown("##### Database & Storage Schema")
                st.write(planning.get("database_design", "Not available"))
        with p2:
            with st.container(border=True):
                st.markdown("##### System Architecture")
                st.write(planning.get("architecture", "Not available"))
            with st.container(border=True):
                st.markdown("##### Implementation Task Plan")
                st.json(planning.get("implementation_plan", {}))

with tab_files:
    if not directory or not files:
        st.info("No workspace files generated yet.")
    else:
        file_list = [str(f) for f in files]
        left_pane, right_pane = st.columns([1, 2.5])
        with left_pane:
            st.markdown("##### Files")
            selected_file = st.radio(
                "Workspace files",
                file_list,
                label_visibility="collapsed",
            )
        with right_pane:
            if selected_file:
                try:
                    content = instance.workspace_manager.read_file(directory, selected_file)
                    c1, c2 = st.columns([3.2, 1])
                    c1.markdown(f"`{selected_file}`")
                    c2.download_button(
                        label="Download",
                        data=content,
                        file_name=Path(selected_file).name,
                        mime="text/plain",
                        use_container_width=True,
                    )
                    ext = Path(selected_file).suffix.lower()
                    lang = (
                        "python"
                        if ext == ".py"
                        else "markdown"
                        if ext == ".md"
                        else "json"
                        if ext == ".json"
                        else "text"
                    )
                    st.code(content, language=lang)
                except Exception as exc:
                    st.warning(f"Could not read `{selected_file}`: {exc}")

with tab_logs:
    events = list(reversed(state.get("events", [])))
    if not events:
        st.info("No audit events recorded yet.")
    else:
        for event in events:
            line = f"`{event.get('timestamp', '')}` â€” {event.get('message', '')}"
            level = event.get("level", "info")
            if level == "error":
                st.error(line)
            elif level == "warning":
                st.warning(line)
            else:
                st.write(line)
