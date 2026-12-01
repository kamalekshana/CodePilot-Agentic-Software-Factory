import ast
import hashlib
import json
import re
from pathlib import Path

from core.approval_manager import ApprovalManager
from core.base_agent import BaseAgent
from core.llm_client import LLMClient
from schemas.agent_response import AgentResponse, AgentStatus
from schemas.fix_task import FixTask
from schemas.implementation_plan import ImplementationPlan
from services.project1_adapter import Project1Adapter
from services.workspace_manager import WorkspaceManager


class CodingAgent(BaseAgent):
    """Generates project files and applies approved code corrections."""

    MAX_SYNTAX_REPAIRS = 1

    def __init__(
        self,
        llm_client: LLMClient,
        project1_adapter: Project1Adapter | None = None,
        workspace_manager: WorkspaceManager | None = None,
        approval_manager: ApprovalManager | None = None,
    ):
        super().__init__(
            name="Coding Agent",
            role="Software Code Generation and Correction",
            llm_client=llm_client,
            description="Generates project source files and applies approved corrections.",
        )
        self.workspace_manager = workspace_manager or WorkspaceManager()
        self.project1_adapter = project1_adapter or Project1Adapter(
            llm_client=llm_client,
            workspace_manager=self.workspace_manager,
        )
        self.approval_manager = approval_manager or ApprovalManager()
        self._active_project_dir: Path | None = None

    @property
    def system_prompt(self) -> str:
        return """
You are the Coding Agent in CodePilot, an Agentic Software Factory.
Implement one focused Python module per task.
Return complete, syntactically valid Python source code only.
Do not return Markdown fences, explanations, plans, or multiple files.
Do not claim that code was saved or executed.
"""

    @staticmethod
    def _slug(value: str) -> str:
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", value.strip())
        return slug.strip("_").lower() or "task"

    @staticmethod
    def _clean_code(code: str) -> str:
        if not isinstance(code, str):
            raise TypeError("The code generator did not return text.")

        code = code.strip()
        code = re.sub(r"^```(?:python)?\s*", "", code, flags=re.I)
        code = re.sub(r"\s*```$", "", code)
        return code.strip()

    def _validate_code(self, code: str) -> None:
        if not code.strip():
            raise ValueError("The code generator returned empty code.")
        ast.parse(code)

    def _generate_valid_code(self, prompt: str) -> tuple[str, int]:
        """Generate code and make at most one syntax-only repair attempt."""
        code = self._clean_code(
            self.project1_adapter.generate_code(
                prompt,
                self._active_project_dir,
            )
        )

        try:
            self._validate_code(code)
            return code, 0
        except SyntaxError as first_error:
            if not all(
                callable(getattr(self.project1_adapter, name, None))
                for name in ("analyse_error", "fix_code")
            ):
                raise SyntaxError(
                    f"Generated Python is invalid: {first_error}"
                ) from first_error

            analysis = self.project1_adapter.analyse_error(
                code,
                f"Python syntax error: {first_error}",
            )
            repaired = self._clean_code(
                self.project1_adapter.fix_code(code, analysis)
            )

            try:
                self._validate_code(repaired)
            except SyntaxError as repair_error:
                raise SyntaxError(
                    "Generated code was invalid and the single repair "
                    f"attempt also failed. Initial error: {first_error}. "
                    f"Repair error: {repair_error}"
                ) from repair_error

            return repaired, 1

    def _get_plan(self, implementation_plan):
        if isinstance(implementation_plan, ImplementationPlan):
            return implementation_plan
        if isinstance(implementation_plan, dict):
            return ImplementationPlan.model_validate(implementation_plan)
        raise ValueError(
            "Implementation plan must be a dictionary or ImplementationPlan."
        )

    def _get_fix_task(self, fix_task):
        if isinstance(fix_task, FixTask):
            return fix_task
        if isinstance(fix_task, dict):
            return FixTask.model_validate(fix_task)
        raise ValueError("Fix task must be a FixTask object or dictionary.")

    def _validate_fix_file(self, workspace, filename):
        project_dir = self.workspace_manager._resolve_project_dir(workspace)
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError("Filename cannot be empty.")
        if Path(filename).suffix.lower() != ".py":
            raise ValueError("Only Python files can be corrected.")

        file_path = self.workspace_manager._resolve_file_path(
            project_dir, filename
        )
        if not file_path.is_file():
            raise FileNotFoundError(
                f"Correction target does not exist: {filename}"
            )
        return project_dir, file_path

    def request_fix_approval(self, workspace, fix_task):
        task = self._get_fix_task(fix_task)
        project_dir, file_path = self._validate_fix_file(
            workspace, task.filename
        )
        original_code = file_path.read_text(encoding="utf-8")

        details = {
            "filename": task.filename,
            "error_summary": task.error_summary,
            "root_cause": task.root_cause,
            "correction_instructions": task.correction_instructions,
            "original_sha256": hashlib.sha256(
                original_code.encode("utf-8")
            ).hexdigest(),
        }
        return self.approval_manager.request_approval(
            action="apply_code_fix",
            details=json.dumps(details, indent=2),
            resource=str(file_path),
        )

    def apply_fix_task(self, workspace, fix_task, approval_id):
        try:
            task = self._get_fix_task(fix_task)
            project_dir, file_path = self._validate_fix_file(
                workspace, task.filename
            )
            request = self.approval_manager.get_request(approval_id)

            if request is None or request.action != "apply_code_fix":
                raise PermissionError("Invalid code correction approval.")
            if request.resource != str(file_path):
                raise PermissionError("Approval does not match the target file.")
            if not self.approval_manager.is_approved(approval_id):
                raise PermissionError("Human approval is required.")

            approval_details = json.loads(request.details)
            original_code = file_path.read_text(encoding="utf-8")
            current_hash = hashlib.sha256(
                original_code.encode("utf-8")
            ).hexdigest()

            if current_hash != approval_details["original_sha256"]:
                raise RuntimeError(
                    "The source file changed after approval. "
                    "Request approval again."
                )

            error_context = f"""
ERROR SUMMARY:
{task.error_summary}

ROOT CAUSE:
{task.root_cause}

REQUIRED CORRECTION:
{task.correction_instructions}

RELATED TEST:
{task.related_test or "Not specified"}
"""
            analysis = self.project1_adapter.analyse_error(
                original_code, error_context
            )
            corrected = self._clean_code(
                self.project1_adapter.fix_code(original_code, analysis)
            )
            self._validate_code(corrected)

            saved_path = self.workspace_manager.write_file(
                project_dir,
                task.filename,
                corrected,
                overwrite=True,
            )
            return AgentResponse(
                agent_name=self.name,
                status=AgentStatus.SUCCESS,
                output=f"Approved correction applied to {task.filename}.",
                metadata={
                    "filename": task.filename,
                    "corrected_file": str(saved_path),
                    "approval_id": approval_id,
                    "approval_verified": True,
                    "syntax_validated": True,
                    "file_modified": True,
                },
            )
        except Exception as error:
            return AgentResponse(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                error=f"{type(error).__name__}: {error}",
                metadata={
                    "approval_id": approval_id,
                    "file_modified": False,
                },
            )

    @staticmethod
    def _target_files(task) -> list[str]:
        text = "\n".join([task.title, task.description, *task.completion_criteria])
        found = re.findall(r"(?<![\w.-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.py|[A-Za-z0-9_.-]+\.py)", text)
        result = []
        for item in found:
            item = item.strip("`'\".,;:()[]{}")
            if "calculator.operations" in text and item.startswith("operations/"):
                item = "calculator/" + item
            item = item.replace("\\", "/").lstrip("/")
            if item.endswith(".py") and ".." not in Path(item).parts and item not in result:
                result.append(item)
        # Backward-compatible fallback: older and hand-authored plans may
        # describe a module without naming its exact target path.
        if not result:
            task_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", task.task_id.strip()).strip("_").lower() or "task"
            title = re.sub(r"[^a-zA-Z0-9_-]+", "_", task.title.strip()).strip("_").lower() or "module"
            result.append(f"{task_id}_{title}.py")

        return result

    def _has_valid_existing_file(self, project_dir: Path, filename: str) -> Path | None:
        """Return resolved path if target file already exists and is valid Python."""
        try:
            file_path = self.workspace_manager._resolve_file_path(project_dir, filename)
            if not file_path.is_file():
                return None
            existing_code = file_path.read_text(encoding="utf-8")
            if not existing_code.strip():
                return None
            self.workspace_manager.validate_python_code(existing_code)
            return file_path
        except Exception:
            return None

    def generate_project(self, project_name: str, requirements: str, architecture: str,
                         implementation_plan: dict | ImplementationPlan,
                         workspace: Path | str) -> AgentResponse:
        try:
            if not isinstance(project_name, str) or not project_name.strip():
                raise ValueError("Project name cannot be empty.")
            if not isinstance(requirements, str) or not requirements.strip():
                raise ValueError("Requirements cannot be empty.")
            if not isinstance(architecture, str) or not architecture.strip():
                raise ValueError("Architecture cannot be empty.")
            project_dir = self.workspace_manager._resolve_project_dir(workspace)
            self._active_project_dir = project_dir
            plan = self._get_plan(implementation_plan)
            if plan.project_name.strip() != project_name.strip():
                raise ValueError("Project name does not match implementation plan.")

            tasks_by_id = {task.task_id: task for task in plan.tasks}
            completed_tasks, generated_files, failed_tasks = [], [], []
            for task_id in plan.execution_order:
                task = tasks_by_id[task_id]
                missing = [d for d in task.dependencies if d not in completed_tasks]
                if missing:
                    failed_tasks.append({"task_id": task_id, "error": "Dependencies not completed: " + ", ".join(missing)})
                    break
                targets = self._target_files(task)
                if not targets:
                    failed_tasks.append({"task_id": task_id, "error": "No explicit .py target path found. Planner must name paths such as package/module.py."})
                    break
                task_failed = False
                for filename in targets:
                    existing_path = self._has_valid_existing_file(project_dir, filename)
                    if existing_path is not None:
                        generated_files.append(existing_path.relative_to(project_dir).as_posix())
                        continue

                    criteria = "\n".join(
                        "- " + item for item in task.completion_criteria
                    )
                    prompt = (
                        f"Generate exactly ONE Python file: {filename}\n"
                        f"PROJECT: {project_name}\n"
                        f"TASK: {task.task_id} - {task.title}\n"
                        f"DESCRIPTION: {task.description}\n"
                        f"COMPLETION CRITERIA:\n{criteria}\n"
                        "Use the approved project plan as the source of truth. "
                        "Implement only this task. Avoid unrelated features. "
                        "Use clear modular Python and appropriate validation.\n"
                        f"Return complete executable Python source for {filename} only. "
                        "No Markdown fences or explanations. Do not combine modules."
                    )
                    try:
                        code, _ = self._generate_valid_code(prompt)
                        self.workspace_manager.validate_python_code(code)
                        saved = self.workspace_manager.write_file(project_dir, filename, code, overwrite=True)
                        generated_files.append(saved.relative_to(project_dir).as_posix())
                    except Exception as error:
                        failed_tasks.append({"task_id": task_id, "filename": filename, "error": f"{type(error).__name__}: {error}"})
                        task_failed = True
                        break
                if task_failed:
                    break
                completed_tasks.append(task_id)

            success = len(completed_tasks) == len(plan.tasks) and not failed_tasks
            return AgentResponse(
                agent_name=self.name,
                status=AgentStatus.SUCCESS if success else AgentStatus.FAILED,
                output=(f"Successfully generated {len(generated_files)} files for {project_name}." if success else f"Generated {len(generated_files)} files; {len(failed_tasks)} task(s) failed."),
                error=str(failed_tasks) if failed_tasks else None,
                metadata={"project_name": project_name, "workspace": str(project_dir),
                          "completed_tasks": completed_tasks, "generated_files": generated_files,
                          "failed_tasks": failed_tasks, "execution_order": plan.execution_order,
                          "execution_performed": False},
            )
        except Exception as error:
            return AgentResponse(agent_name=self.name, status=AgentStatus.FAILED,
                                 error=f"{type(error).__name__}: {error}",
                                 metadata={"generated_files": [], "execution_performed": False})