
import hashlib
import json
import re
import time
from pathlib import Path

from config.settings import WORKSPACE_DIR


class PlanningWorkflow:
    """Runs the sequential CodePilot planning pipeline with safe recovery."""

    STAGES = (
        "requirements",
        "architecture",
        "database_design",
        "implementation_plan",
    )

    def __init__(
        self,
        requirements_agent,
        architect_agent,
        planner_agent,
        workspace_dir: Path | str = WORKSPACE_DIR,
    ):
        self.requirements_agent = requirements_agent
        self.architect_agent = architect_agent
        self.planner_agent = planner_agent
        self.workspace_dir = Path(workspace_dir).resolve()

    @classmethod
    def from_llm_client(cls, llm_client, workspace_dir=WORKSPACE_DIR):
        from agents.requirements_agent import RequirementsAgent
        from agents.architect_agent import ArchitectAgent
        from agents.planner_agent import PlannerAgent

        return cls(
            requirements_agent=RequirementsAgent(llm_client),
            architect_agent=ArchitectAgent(llm_client),
            planner_agent=PlannerAgent(llm_client),
            workspace_dir=workspace_dir,
        )

    def _run_stage(self, stage_name, operation):
        print(f"\n[{stage_name}] Running...", flush=True)
        started = time.perf_counter()

        try:
            result = operation()
        except Exception as error:
            elapsed = time.perf_counter() - started
            print(
                f"[{stage_name}] FAILED after {elapsed:.1f}s: {error}",
                flush=True,
            )
            raise RuntimeError(
                f"Planning workflow failed during {stage_name}: {error}"
            ) from error

        elapsed = time.perf_counter() - started
        print(
            f"[{stage_name}] Completed in {elapsed:.1f}s",
            flush=True,
        )
        return result

    @staticmethod
    def _request_hash(user_request):
        return hashlib.sha256(
            user_request.encode("utf-8")
        ).hexdigest()

    def _new_manifest(self, project_name, user_request):
        return {
            "project_name": project_name,
            "request_sha256": self._request_hash(user_request),
            "completed_stages": {
                stage: False for stage in self.STAGES
            },
        }

    @staticmethod
    def _save_manifest(path, manifest):
        temporary_path = path.with_suffix(".tmp")
        temporary_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        temporary_path.replace(path)

    def _load_or_create_manifest(
        self, path, project_name, user_request
    ):
        expected_hash = self._request_hash(user_request)

        if path.exists():
            try:
                manifest = json.loads(
                    path.read_text(encoding="utf-8")
                )

                completed = manifest.get("completed_stages", {})

                if (
                    manifest.get("project_name") == project_name
                    and manifest.get("request_sha256") == expected_hash
                    and isinstance(completed, dict)
                ):
                    manifest["completed_stages"] = {
                        stage: completed.get(stage) is True
                        for stage in self.STAGES
                    }
                    return manifest

            except (OSError, ValueError, TypeError):
                pass

        manifest = self._new_manifest(project_name, user_request)
        self._save_manifest(path, manifest)
        return manifest

    def _mark_stage_completed(self, manifest_path, manifest, stage):
        stage_index = self.STAGES.index(stage)

        # If an earlier stage is regenerated, later stages become stale.
        for later_stage in self.STAGES[stage_index + 1:]:
            manifest["completed_stages"][later_stage] = False

        manifest["completed_stages"][stage] = True
        self._save_manifest(manifest_path, manifest)

    def _load_text_artifact(
        self, stage, path, manifest_path, manifest
    ):
        if not manifest["completed_stages"].get(stage):
            return None

        try:
            content = path.read_text(encoding="utf-8")
            self._validate_text(content, stage)
            return content.strip()
        except (OSError, UnicodeError, ValueError):
            manifest["completed_stages"][stage] = False
            self._save_manifest(manifest_path, manifest)
            return None

    def _load_plan_artifact(
        self, path, manifest_path, manifest
    ):
        stage = "implementation_plan"

        if not manifest["completed_stages"].get(stage):
            return None

        try:
            plan = json.loads(path.read_text(encoding="utf-8"))

            if not isinstance(plan, dict):
                raise ValueError("Implementation plan must be a dictionary.")

            return plan

        except (OSError, UnicodeError, ValueError):
            manifest["completed_stages"][stage] = False
            self._save_manifest(manifest_path, manifest)
            return None

    def run(self, project_name: str, user_request: str) -> dict:
        if not isinstance(project_name, str) or not project_name.strip():
            raise ValueError("Project name cannot be empty.")

        if not isinstance(user_request, str) or not user_request.strip():
            raise ValueError("User request cannot be empty.")

        project_name = project_name.strip()
        user_request = user_request.strip()

        project_slug = re.sub(
            r"[^a-zA-Z0-9_-]+",
            "_",
            project_name,
        ).strip("_")

        if not project_slug:
            raise ValueError("Project name must contain valid characters.")

        project_dir = (self.workspace_dir / project_slug).resolve()

        if not project_dir.is_relative_to(self.workspace_dir):
            raise ValueError("Invalid project directory.")

        project_dir.mkdir(parents=True, exist_ok=True)

        requirements_path = project_dir / "requirements.md"
        architecture_path = project_dir / "architecture.md"
        database_path = project_dir / "database_design.md"
        plan_path = project_dir / "implementation_plan.json"
        manifest_path = project_dir / "planning_manifest.json"

        manifest = self._load_or_create_manifest(
            manifest_path,
            project_name,
            user_request,
        )

        print("\nStarting CodePilot planning pipeline...", flush=True)

        # Stage 1: Requirements
        requirements = self._load_text_artifact(
            "requirements",
            requirements_path,
            manifest_path,
            manifest,
        )

        if requirements is None:
            requirements = self._run_stage(
                "Requirements Agent",
                lambda: self.requirements_agent.analyze_requirements(
                    user_request
                ),
            )
            self._validate_text(requirements, "Requirements Agent")
            self._save_text(requirements_path, requirements)
            self._mark_stage_completed(
                manifest_path, manifest, "requirements"
            )

        # Stage 2: Architecture
        architecture = self._load_text_artifact(
            "architecture",
            architecture_path,
            manifest_path,
            manifest,
        )

        if architecture is None:
            architecture = self._run_stage(
                "Architect Agent",
                lambda: self.architect_agent.generate_architecture(
                    requirements
                ),
            )
            self._validate_text(architecture, "Architect Agent")
            self._save_text(architecture_path, architecture)
            self._mark_stage_completed(
                manifest_path, manifest, "architecture"
            )

        # Stage 3: Database Design
        database_design = self._load_text_artifact(
            "database_design",
            database_path,
            manifest_path,
            manifest,
        )

        if database_design is None:
            database_design = self._run_stage(
                "Database Design",
                lambda: self.architect_agent.generate_database_design(
                    requirements
                ),
            )
            self._validate_text(database_design, "Database Design")
            self._save_text(database_path, database_design)
            self._mark_stage_completed(
                manifest_path, manifest, "database_design"
            )

        # Stage 4: Implementation Plan
        implementation_plan = self._load_plan_artifact(
            plan_path,
            manifest_path,
            manifest,
        )

        if implementation_plan is None:
            implementation_plan = self._run_stage(
                "Planner Agent",
                lambda: self.planner_agent.generate_plan(
                    requirements=requirements,
                    architecture=architecture,
                ),
            )

            if not isinstance(implementation_plan, dict):
                raise ValueError(
                    "Planner Agent must return a dictionary."
                )

            self._save_json(plan_path, implementation_plan)
            self._mark_stage_completed(
                manifest_path, manifest, "implementation_plan"
            )

        print("\nAll planning stages completed successfully!", flush=True)

        return {
            "project_name": project_name,
            "project_directory": str(project_dir),
            "requirements": requirements,
            "architecture": architecture,
            "database_design": database_design,
            "implementation_plan": implementation_plan,
            "artifacts": {
                "requirements": str(requirements_path),
                "architecture": str(architecture_path),
                "database_design": str(database_path),
                "implementation_plan": str(plan_path),
             } ,
        }

    @staticmethod
    def _validate_text(content, stage_name):
        if not isinstance(content, str) or not content.strip():
            raise ValueError(
                f"{stage_name} returned empty or invalid output."
            )

    @staticmethod
    def _save_text(path: Path, content: str):
        path.write_text(content.strip() + "\n", encoding="utf-8")

    @staticmethod
    def _save_json(path: Path, content: dict):
        path.write_text(
            json.dumps(content, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
