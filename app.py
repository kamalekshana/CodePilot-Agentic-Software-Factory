"""CodePilot: Agentic Software Factory — Streamlit dashboard."""
import streamlit as st
from core.llm_client import LLMClient
from services.application_workflow import ApplicationWorkflow

st.set_page_config(
    page_title="CodePilot | Agentic Software Factory",
    page_icon="🤖", layout="wide", initial_sidebar_state="expanded"
)

if "application_workflow" not in st.session_state:
    st.session_state.application_workflow = None
if "workflow_error" not in st.session_state:
    st.session_state.workflow_error = None


def workflow():
    return st.session_state.application_workflow


def start_workflow(name, requirements):
    try:
        instance = ApplicationWorkflow(LLMClient())
        st.session_state.application_workflow = instance
        st.session_state.workflow_error = None
        with st.spinner("CodePilot is analysing requirements and preparing the plan..."):
            instance.start(name, requirements)
    except Exception as exc:
        st.session_state.workflow_error = f"{type(exc).__name__}: {exc}"


def process_approval(approval_id, action, approve):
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
        with st.spinner(f"CodePilot is working: {action.replace('_', ' ')}..."):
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


st.title("🤖 CodePilot")
st.subheader("Agentic Software Factory")
st.write(
    "Transform software requirements into projects using coordinated AI agents, "
    "human approval checkpoints, automated testing, debugging, and documentation."
)

with st.sidebar:
    st.header("Create a Project")
    with st.form("project_request_form"):
        name = st.text_input("Project Name", placeholder="Calculator Application")
        requirements = st.text_area(
            "Project Requirements", height=230,
            placeholder="Describe the application and its expected features..."
        )
        submitted = st.form_submit_button(
            "Start Software Factory", type="primary", use_container_width=True
        )
    if submitted:
        if not name.strip():
            st.error("Enter a project name.")
        elif not requirements.strip():
            st.error("Enter project requirements.")
        else:
            start_workflow(name, requirements)
            st.rerun()
    st.divider()
    st.caption("CodePilot v1.0.0")
    st.caption("Human-supervised agentic development")

if st.session_state.workflow_error:
    st.error(st.session_state.workflow_error)

instance = workflow()
if instance is None:
    st.info("Start by entering a project name and requirements in the sidebar.")
    st.markdown("### Agent Pipeline")
    for label, desc in [
        ("Requirements Agent", "Analyses requirements"),
        ("Architect Agent", "Designs system architecture"),
        ("Planner Agent", "Creates implementation tasks"),
        ("Coding Agent", "Generates Python modules"),
        ("Testing Agent", "Runs approved tests"),
        ("Debugging Agent", "Analyses and proposes corrections"),
        ("Documentation Agent", "Creates project documentation"),
    ]:
        st.markdown(f"**{label}** — {desc}")
    st.stop()

state = instance.get_state()
status = state.get("status", "unknown")
stage = state.get("current_stage", "Unknown")
all_approvals = instance.get_approvals()
pending = [a for a in all_approvals if a["status"] == "pending"]
active = state.get("pending_approval")

# Put the active checkpoint at the top of the page.
st.divider()
st.markdown("## 🔐 Human Approval Center")
if status == "approval_pending" and active:
    req = next((a for a in pending if a["approval_id"] == active.get("approval_id")), None)
    if req:
        with st.container(border=True):
            st.warning(f"Approval required: {req['action'].replace('_', ' ').title()}")
            st.write(req["details"])
            st.caption(f"Target: {req['resource']}")
            st.caption(f"Request ID: {req['approval_id']}")
            left, right = st.columns(2)
            with left:
                if st.button("Approve and Continue", type="primary",
                             use_container_width=True, key=f"yes_{req['approval_id']}"):
                    process_approval(req["approval_id"], req["action"], True)
                    st.rerun()
            with right:
                if st.button("Reject", use_container_width=True,
                             key=f"no_{req['approval_id']}"):
                    process_approval(req["approval_id"], req["action"], False)
                    st.rerun()
    else:
        st.error(
            "Approval state mismatch: the active request is not pending in the "
            "approval manager. Do not approve an older request."
        )
elif status == "running":
    st.info(
        f"CodePilot is processing **{stage}**. AI generation can take a little "
        "time; the page will update when this step finishes."
    )
elif status == "completed":
    st.success("CodePilot completed the project successfully.")
elif status == "failed":
    st.error(f"Workflow failed: {state.get('error') or 'See event log.'}")
else:
    st.info("No approval is currently required.")

st.divider()
st.markdown(f"## Project: {state.get('project_name') or 'Unnamed project'}")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Workflow Status", status.replace("_", " ").title())
c2.metric("Current Stage", stage)
c3.metric("Approval Requests", len(all_approvals))
directory = state.get("project_directory")
try:
    count = len(instance.workspace_manager.list_files(directory)) if directory else 0
except Exception:
    count = 0
c4.metric("Project Files", count)

st.markdown("### Agent Workflow")
stage_names = [
    "Planning", "Code generation approval", "Code generation",
    "Testing approval", "Testing and debugging", "Documentation"
]
idx = stage_names.index(stage) if stage in stage_names else -1
cols = st.columns(len(stage_names))
for i, label in enumerate(stage_names):
    with cols[i]:
        if status == "completed" or (idx >= 0 and i < idx):
            st.success(f"✓ {label}")
        elif i == idx and status == "failed":
            st.error(f"✕ {label}")
        elif i == idx and status == "approval_pending":
            st.warning(f"◉ {label}")
        elif i == idx and status == "running":
            st.info(f"● {label}")
        else:
            st.caption(f"○ {label}")

planning = state.get("planning_result")
if planning:
    st.divider()
    st.markdown("### Planning Results")
    for title, key in [
        ("Requirements Analysis", "requirements"),
        ("Application Architecture", "architecture"),
        ("Database Design", "database_design"),
    ]:
        with st.expander(title):
            st.write(planning.get(key, "Not available"))
    with st.expander("Implementation Plan"):
        st.json(planning.get("implementation_plan", {}))

for title, key in [
    ("Code Generation Results", "coding_result"),
    ("Testing and Debugging Results", "test_result"),
    ("Documentation Results", "documentation_result"),
]:
    value = state.get(key)
    if value:
        st.divider()
        st.markdown(f"### {title}")
        st.json(value)

if directory:
    st.divider()
    st.markdown("### Generated Project Files")
    try:
        files = instance.workspace_manager.list_files(directory)
        if not files:
            st.info("No project files have been generated yet.")
        for filename in files:
            with st.expander(str(filename)):
                try:
                    data = instance.workspace_manager.read_file(directory, str(filename))
                    st.code(data, language="python" if str(filename).endswith(".py") else "text")
                except Exception as exc:
                    st.warning(f"Could not read file: {exc}")
    except Exception as exc:
        st.warning(f"Could not list project files: {exc}")

st.divider()
st.markdown("### Workflow Event Log")
for event in reversed(state.get("events", [])):
    line = f"{event.get('timestamp', '')} — {event.get('message', '')}"
    if event.get("level") == "error":
        st.error(line)
    elif event.get("level") == "warning":
        st.warning(line)
    else:
        st.write(line)
st.divider()
st.caption("CodePilot — Agentic Software Factory | Human-supervised AI development")
