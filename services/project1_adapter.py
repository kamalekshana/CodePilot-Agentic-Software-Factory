import importlib.util
import os
import sys
import threading
from pathlib import Path
from types import ModuleType
from typing import Any, Optional

from services.workspace_manager import WorkspaceManager


class Project1Adapter:
    """Integrate the read-only Project 1 agent with Project 2's LLM client."""

    _import_lock = threading.RLock()

    def __init__(
        self,
        llm_client: Any,
        workspace_manager: Optional[WorkspaceManager] = None,
        approval_manager: Optional[Any] = None,
    ):
        self.llm_client = llm_client
        self.workspace_manager = workspace_manager or WorkspaceManager()
        # Accepted for compatibility with callers that inject shared approvals.
        # Approval enforcement remains in Project 2's CodingAgent/CodeExecutor.
        self.approval_manager = approval_manager

        self.project1_path = (
            Path(__file__).resolve().parent.parent / "vendor" / "CodePilot"
        )
        self._agent = None
        self._agent_module = None
        self._llm_module = None
        self._tools_module = None

    def _load_module(self, module_name: str, file_path: Path) -> ModuleType:
        """Load a Project 1 module from its source file."""
        if not file_path.is_file():
            raise FileNotFoundError(f"Project 1 module not found: {file_path}")

        spec = importlib.util.spec_from_file_location(module_name, str(file_path))
        if spec is None or spec.loader is None:
            raise ImportError(f"Unable to load Project 1 module: {module_name}")

        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    def _load_agent(self):
        """Load Project 1 and redirect its model calls through Project 2."""
        if self._agent is not None:
            return self._agent

        with self._import_lock:
            if self._agent is not None:
                return self._agent

            agent_path = self.project1_path / "agent.py"
            llm_path = self.project1_path / "llm.py"
            tools_path = self.project1_path / "tools.py"
            if not agent_path.is_file():
                raise FileNotFoundError(f"Project 1 agent.py not found: {agent_path}")

            module_names = ("llm", "tools", "agent")
            saved_modules = {name: sys.modules.get(name) for name in module_names}
            had_key = "OPENROUTER_API_KEY" in os.environ
            original_key = os.environ.get("OPENROUTER_API_KEY")

            try:
                # Project 1 validates this variable during import. Its provider
                # is bypassed because ask_model is replaced immediately below.
                os.environ["OPENROUTER_API_KEY"] = "project1-bridge-disabled"

                self._llm_module = self._load_module("llm", llm_path)
                self._llm_module.ask_model = self._ask_model_bridge

                if tools_path.is_file():
                    self._tools_module = self._load_module("tools", tools_path)

                self._agent_module = self._load_module("agent", agent_path)

                # Project 2 supplies the task context. Prevent Project 1 from
                # adding a second, unrelated repository context to each call.
                if hasattr(self._agent_module, "read_project_context"):
                    self._agent_module.read_project_context = (
                        lambda max_files=10: "Context supplied by Project 2."
                    )

                self._agent = self._agent_module
                return self._agent
            finally:
                if had_key:
                    os.environ["OPENROUTER_API_KEY"] = original_key
                else:
                    os.environ.pop("OPENROUTER_API_KEY", None)

                for name, previous_module in saved_modules.items():
                    if previous_module is None:
                        sys.modules.pop(name, None)
                    else:
                        sys.modules[name] = previous_module

    def _ask_model_bridge(self, prompt: str, *args, **kwargs) -> str:
        """Route Project 1 LLM requests to Project 2's shared LLM client."""
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Model prompt cannot be empty.")

        system_prompt = (
            "You are an expert software engineering assistant. "
            "Generate accurate, syntactically valid Python code when requested. "
            "Follow the user's instructions carefully."
        )

        print("\n========== LLM PROMPT DIAGNOSTIC ==========")
        print(f"System prompt characters: {len(system_prompt):,}")
        print(f"User prompt characters: {len(prompt):,}")
        print(f"Combined characters: {len(system_prompt) + len(prompt):,}")
        print(f"Approximate input tokens (characters / 4): {(len(system_prompt) + len(prompt)) // 4:,}")
        print("Completion token allowance: 8192")
        print("==========================================\n")

        response = self.llm_client.generate_response(
            system_prompt=system_prompt,
            user_prompt=prompt,
            max_tokens=8192,
        )
        if not response:
            raise RuntimeError("The shared LLM client returned an empty response.")
        return str(response).strip()

    def verify_project1(self) -> bool:
        """Check that the required Project 1 source files exist."""
        return (
            (self.project1_path / "agent.py").is_file()
            and (self.project1_path / "llm.py").is_file()
        )

    def generate_code(self, task: str, project_dir: Optional[str] = None) -> str:
        """Generate code through Project 1; Project 2 manages file writes."""
        if not isinstance(task, str) or not task.strip():
            raise ValueError("Coding task cannot be empty.")

        agent = self._load_agent()
        if not callable(getattr(agent, "generate_code", None)):
            raise AttributeError("Project 1 agent does not expose generate_code().")

        result = agent.generate_code(task)
        if not isinstance(result, str):
            raise TypeError("Project 1 generate_code() must return a string.")
        return self._clean_code(result)

    def analyse_error(self, code: str, error_message: str) -> str:
        """Use Project 1 to analyse a source-code error."""
        agent = self._load_agent()
        if not callable(getattr(agent, "analyse_error", None)):
            raise AttributeError("Project 1 agent does not expose analyse_error().")
        result = agent.analyse_error(code, error_message)
        if result is None:
            raise RuntimeError("Project 1 returned an empty error analysis.")
        return str(result)

    def fix_code(self, code: str, error_analysis: str) -> str:
        """Use Project 1 to propose corrected source code."""
        agent = self._load_agent()
        if not callable(getattr(agent, "fix_code", None)):
            raise AttributeError("Project 1 agent does not expose fix_code().")
        result = agent.fix_code(code, error_analysis)
        if not isinstance(result, str):
            raise TypeError("Project 1 fix_code() must return a string.")
        return self._clean_code(result)

    @staticmethod
    def _clean_code(code: str) -> str:
        """Remove optional Markdown fences from generated code."""
        code = code.strip()
        if code.startswith("```"):
            lines = code.splitlines()
            if lines:
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            code = "\n".join(lines)
        return code.strip()