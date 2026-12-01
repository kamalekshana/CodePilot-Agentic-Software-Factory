"""Orchestrate testing, debugging and approved autonomous corrections."""

import re
from pathlib import Path

from agents.debugging_agent import DebuggingAgent
from agents.testing_agent import TestingAgent
from core.approval_manager import ApprovalManager
from schemas.agent_response import AgentStatus
from services.report_generator import ReportGenerator
from services.workspace_manager import WorkspaceManager


class DebuggingWorkflow:
    """Run a stateful test-and-fix loop with human approval."""

    def __init__(
        self,
        llm_client,
        coding_agent,
        workspace_manager=None,
        approval_manager=None,
        testing_agent=None,
        debugging_agent=None,
        max_retries=2,
    ):
        self.workspace_manager = workspace_manager or WorkspaceManager()
        self.approval_manager = approval_manager or ApprovalManager()
        self.coding_agent = coding_agent
        self.coding_agent.approval_manager = self.approval_manager

        if not isinstance(max_retries, int) or max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer.")

        self.max_retries = max_retries
        self.testing_agent = testing_agent or TestingAgent(
            llm_client=llm_client,
            workspace_manager=self.workspace_manager,
        )
        self.testing_agent.test_runner.approval_manager = self.approval_manager
        self.debugging_agent = debugging_agent or DebuggingAgent(
            llm_client=llm_client
        )
        self.report_generator = ReportGenerator(self.workspace_manager)
        self._runs = {}

    def _request_test_approval(self, workspace, test_paths=None):
        return self.testing_agent.request_test_approval(workspace, test_paths)

    def _store_state(self, approval_id, state):
        self._runs[approval_id] = state

    def _get_state(self, approval_id):
        state = self._runs.get(approval_id)
        if state is None:
            raise KeyError(
                "Workflow state was not found. Start a new debugging workflow."
            )
        return state

    def _request_next_test(self, state):
        request = self._request_test_approval(
            state["workspace"], state["test_paths"]
        )
        state["status"] = "approval_pending"
        state["pending_action"] = "run_tests"
        state["pending_test_approval_id"] = request.approval_id
        self._store_state(request.approval_id, state)
        return {
            "status": state["status"],
            "approval_id": request.approval_id,
            "message": "Approve the test execution to continue.",
        }

    def start(self, workspace, test_paths=None):
        """Start the workflow and request approval for initial tests."""
        project_dir = self.workspace_manager._resolve_project_dir(workspace)
        state = {
            "workspace": str(project_dir),
            "test_paths": test_paths,
            "attempts": 0,
            "max_retries": self.max_retries,
            "test_history": [],
            "fix_history": [],
            "status": "running",
            "pending_action": None,
        }
        return self._request_next_test(state)

    def continue_after_test_approval(self, approval_id):
        """Execute an approved test run and process its result."""
        state = self._get_state(approval_id)
        if state.get("pending_test_approval_id") != approval_id:
            raise PermissionError("This test approval is not current.")

        request = self.approval_manager.get_request(approval_id)
        if request.action != "run_tests":
            raise PermissionError("Invalid test approval action.")
        if request.resource != state["workspace"]:
            raise PermissionError("Test approval belongs to another project.")
        if not self.approval_manager.is_approved(approval_id):
            return {"status": "approval_pending", "approval_id": approval_id}

        response = self.testing_agent.run_project_tests(
            workspace=state["workspace"],
            approval_id=approval_id,
            test_paths=state["test_paths"],
        )
        if response.status != AgentStatus.SUCCESS:
            state["status"] = "execution_error"
            state["error"] = response.error
            state["pending_action"] = None
            return state

        metadata = response.metadata
        state["test_history"].append(metadata)
        execution_status = metadata.get("execution_status")

        if execution_status == "passed":
            state["status"] = "passed"
            state["pending_action"] = None
            state["final_test_result"] = metadata
            return state

        if execution_status not in {"failed", "no_tests"}:
            state["status"] = execution_status or "execution_error"
            state["pending_action"] = None
            state["final_test_result"] = metadata
            return state

        if state["attempts"] >= self.max_retries:
            state["status"] = "failed"
            state["pending_action"] = None
            state["error"] = "Maximum correction attempts reached."
            return state

        return self._prepare_correction(state, response)

    @staticmethod
    def _match_file_in_evidence(candidates, evidence, normalized_evidence):
        for filename in sorted(candidates, key=len, reverse=True):
            normalized_filename = filename.replace("\\", "/")
            if normalized_filename in normalized_evidence:
                return filename

        for filename in candidates:
            basename = Path(filename).name
            if sum(Path(item).name == basename for item in candidates) == 1:
                if re.search(
                    rf"(?<![\w.\-]){re.escape(basename)}(?![\w.\-])",
                    evidence,
                ):
                    return filename

        return None

    def _select_failing_source_file(
        self, workspace, metadata, report, already_tried=None
    ):
        """Prefer a Python file explicitly mentioned in test output, avoiding repeats."""
        tried = set(already_tried or [])
        files = self.workspace_manager.list_files(workspace)
        all_py_files = [f for f in files if f.endswith(".py")]
        if not all_py_files:
            return None

        source_files = [
            filename for filename in all_py_files
            if not Path(filename).name.startswith("test_")
            and not Path(filename).name.endswith("_test.py")
        ]
        test_files = [
            filename for filename in all_py_files
            if filename not in source_files
        ]

        fresh_sources = [f for f in source_files if f not in tried] or source_files
        fresh_tests = [f for f in test_files if f not in tried] or test_files

        evidence = "\n".join([
            str(report or ""),
            str(metadata.get("stdout", "")),
            str(metadata.get("stderr", "")),
        ])
        normalized_evidence = evidence.replace("\\", "/")

        # 1. Prefer unattempted application source files mentioned in tracebacks
        matched_source = self._match_file_in_evidence(
            fresh_sources, evidence, normalized_evidence
        )
        if matched_source and matched_source not in tried:
            return matched_source

        # 2. Next check unattempted test files mentioned in tracebacks
        matched_test = self._match_file_in_evidence(
            fresh_tests, evidence, normalized_evidence
        )
        if matched_test and matched_test not in tried:
            return matched_test

        # 3. Fallback to any matched file even if tried earlier
        if matched_source:
            return matched_source
        if matched_test:
            return matched_test

        return fresh_sources[0] if fresh_sources else all_py_files[0]

    def _prepare_correction(self, state, test_response):
        """Diagnose a failure and request approval for its correction."""
        workspace = state["workspace"]
        metadata = test_response.metadata
        report_path = metadata.get("report_path")
        report = self.workspace_manager.read_file(workspace, report_path)

        already_tried = [
            entry.get("result", {}).get("filename")
            for entry in state.get("fix_history", [])
            if entry.get("result", {}).get("filename")
        ]
        filename = self._select_failing_source_file(
            workspace, metadata, report, already_tried=already_tried
        )
        if not filename:
            state["status"] = "debugging_failed"
            state["error"] = "No Python source files available."
            return state

        workspace_py_files = [
            f for f in self.workspace_manager.list_files(workspace)
            if f.endswith(".py")
        ]
        source_code = self.workspace_manager.read_file(workspace, filename)
        stdout_tail = str(metadata.get("stdout", ""))[-1800:]
        stderr_tail = str(metadata.get("stderr", ""))[-800:]
        error_details = (
            f"SELECTED FILE TO FIX: {filename}\n"
            f"EXISTING WORKSPACE PYTHON FILES: {workspace_py_files}\n\n"
            f"PYTEST STDOUT:\n{stdout_tail}\n\n"
            f"PYTEST STDERR:\n{stderr_tail}"
        )
        response = self.debugging_agent.create_fix_task(
            filename=filename,
            source_code=source_code,
            test_report=report,
            error_details=error_details,
        )
        if response.status != AgentStatus.SUCCESS:
            state["status"] = "debugging_failed"
            state["error"] = response.error
            return state

        fix_task = response.metadata["fix_task"]
        # Always bind the fix target to the verified existing file path
        if isinstance(fix_task, dict):
            fix_task["filename"] = filename
        else:
            fix_task.filename = filename

        next_attempt = state["attempts"] + 1
        bug_report = self.report_generator.generate_bug_report(
            workspace=workspace,
            fix_tasks=[fix_task],
            attempt=next_attempt,
            status="approval_pending",
            details=test_response.output,
        )
        approval = self.coding_agent.request_fix_approval(workspace, fix_task)

        state["status"] = "approval_pending"
        state["pending_action"] = "apply_fix"
        state["attempts"] = next_attempt
        state["pending_fix"] = fix_task
        state["pending_fix_approval_id"] = approval.approval_id
        state["bug_report"] = bug_report
        self._store_state(approval.approval_id, state)

        return {
            "status": "approval_pending",
            "pending_action": "apply_fix",
            "approval_id": approval.approval_id,
            "fix_task": fix_task,
            "attempt": next_attempt,
            "bug_report": bug_report,
        }

    def continue_after_fix_approval(self, approval_id):
        """Apply an approved correction and request another test run."""
        state = self._get_state(approval_id)
        if state.get("pending_fix_approval_id") != approval_id:
            raise PermissionError("This correction approval is not current.")
        if state.get("pending_action") != "apply_fix":
            raise PermissionError("No correction is awaiting approval.")

        request = self.approval_manager.get_request(approval_id)
        if request.action != "apply_code_fix":
            raise PermissionError("Invalid correction approval action.")

        # Do not compare request.resource with the workspace here:
        # CodingAgent binds this approval to the exact target file and
        # verifies that file path and its original content hash itself.
        if not self.approval_manager.is_approved(approval_id):
            return {"status": "approval_pending", "approval_id": approval_id}

        result = self.coding_agent.apply_fix_task(
            workspace=state["workspace"],
            fix_task=state["pending_fix"],
            approval_id=approval_id,
        )
        state["fix_history"].append({
            "attempt": state["attempts"],
            "approval_id": approval_id,
            "result": result.metadata,
            "status": result.status.value,
        })

        if result.status != AgentStatus.SUCCESS:
            state["status"] = "correction_failed"
            state["error"] = result.error
            state["pending_action"] = None
            return state

        state["pending_fix"] = None
        state["pending_fix_approval_id"] = None
        return self._request_next_test(state)

    def run(self, workspace, test_paths=None):
        """Compatibility alias for starting the workflow."""
        return self.start(workspace, test_paths)