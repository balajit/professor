#!/usr/bin/env python3
"""Validate Professor's OpenCode v2 configuration, agent contracts, and schemas."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
AGENTS = {
    "professor": "primary",
    "prompt-gen": "subagent",
    "research-assistant": "subagent",
    "code-analyst": "subagent",
    "architecture-agent": "subagent",
    "adversarial-reviewer": "subagent",
    "validation-agent": "subagent",
}
SPECIALISTS = tuple(name for name in AGENTS if name != "professor")
REQUIRED_HEADINGS = {
    ".opencode/workflows/research.md": ["Runtime Capability Gate", "Acceptance Criteria"],
    ".opencode/workflows/research-and-design.md": ["Requirements-to-Design Traceability", "Acceptance Criteria"],
    ".opencode/workflows/code-review.md": ["Finding Contract and Severity", "Independent Adversarial Review", "Independent Validation"],
    ".opencode/prompts/specification-analysis.md": ["Requirements Traceability", "Gaps, Ambiguities, and Conflicts"],
}
VALID_EFFECTS = {"allow", "ask", "deny"}
VALID_ACTIONS = {
    "read", "list", "glob", "grep", "edit", "shell", "external_directory",
    "subagent", "todowrite", "websearch", "webfetch",
}


def check(condition: bool, message: str, failures: list[str]) -> None:
    print(("PASS" if condition else "FAIL") + ": " + message)
    if not condition:
        failures.append(message)


def parse_frontmatter(content: str) -> dict[str, Any]:
    """Parse the deliberately small V2 YAML frontmatter subset used by this project."""
    lines = content.splitlines()
    if not lines or lines[0] != "---":
        raise ValueError("frontmatter must begin with --- at byte zero")
    try:
        end = lines.index("---", 1)
    except ValueError as error:
        raise ValueError("frontmatter closing delimiter is missing") from error

    result: dict[str, Any] = {}
    permissions: list[dict[str, str]] | None = None
    current_rule: dict[str, str] | None = None
    in_permissions = False
    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw.startswith("permissions:"):
            if in_permissions or permissions is not None:
                raise ValueError("duplicate permissions key")
            if raw.strip() != "permissions:":
                raise ValueError("permissions must be a YAML list")
            permissions = []
            in_permissions = True
            continue
        if in_permissions:
            item = re.match(r'^  - action:\s*([A-Za-z_]+)\s*$', raw)
            field = re.match(r'^    (resource|effect):\s*"?([^"]+?)"?\s*$', raw)
            if item:
                current_rule = {"action": item.group(1)}
                permissions.append(current_rule)
            elif field and current_rule is not None:
                key, value = field.groups()
                if key in current_rule:
                    raise ValueError(f"duplicate permission field: {key}")
                current_rule[key] = value.strip()
            else:
                raise ValueError(f"invalid V2 permission list line: {raw!r}")
            continue
        scalar = re.match(r'^([A-Za-z_]+):\s*(.*?)\s*$', raw)
        if not scalar:
            raise ValueError(f"invalid frontmatter line: {raw!r}")
        key, value = scalar.groups()
        if key in result:
            raise ValueError(f"duplicate frontmatter key: {key}")
        result[key] = value.strip('"')
    if permissions is not None:
        result["permissions"] = permissions
    return result


def expected_rules(name: str) -> list[dict[str, str]]:
    rules = [{"action": action, "resource": "*", "effect": "allow"}
             for action in ("read", "list", "glob", "grep")]
    if name == "professor":
        rules.append({"action": "subagent", "resource": "*", "effect": "deny"})
        rules.extend({"action": "subagent", "resource": target, "effect": "allow"}
                     for target in SPECIALISTS)
        rules.extend([
            {"action": "todowrite", "resource": "*", "effect": "allow"},
            {"action": "edit", "resource": "*", "effect": "ask"},
            {"action": "shell", "resource": "*", "effect": "ask"},
            {"action": "external_directory", "resource": "*", "effect": "ask"},
        ])
    else:
        if name == "research-assistant":
            rules.extend([
                {"action": "websearch", "resource": "*", "effect": "allow"},
                {"action": "webfetch", "resource": "*", "effect": "allow"},
            ])
        rules.extend([
            {"action": "subagent", "resource": "*", "effect": "deny"},
            {"action": "edit", "resource": "*", "effect": "deny"},
            {"action": "shell", "resource": "*", "effect": "deny"},
            {"action": "external_directory", "resource": "*", "effect": "deny"},
        ])
    return rules


def validate_agent(name: str, content: str, failures: list[str]) -> str | None:
    try:
        frontmatter = parse_frontmatter(content)
    except ValueError as error:
        check(False, f"V2 frontmatter parses: {name} ({error})", failures)
        return None

    check(set(frontmatter) == {"description", "mode", "permissions"},
          f"V2 frontmatter keys are exact: {name}", failures)
    check(bool(frontmatter.get("description", "").strip()),
          f"non-empty agent description: {name}", failures)
    mode = frontmatter.get("mode")
    check(mode == AGENTS[name], f"expected agent mode {AGENTS[name]}: {name}", failures)

    rules = frontmatter.get("permissions")
    check(isinstance(rules, list) and bool(rules), f"V2 permissions list exists: {name}", failures)
    if not isinstance(rules, list):
        return mode if mode in ("primary", "subagent") else None

    for index, rule in enumerate(rules):
        valid_shape = isinstance(rule, dict) and set(rule) == {"action", "resource", "effect"}
        check(valid_shape, f"permission rule {index + 1} has V2 fields: {name}", failures)
        if not valid_shape:
            continue
        check(rule["action"] in VALID_ACTIONS, f"supported permission action {rule['action']}: {name}", failures)
        check(rule["effect"] in VALID_EFFECTS, f"supported permission effect {rule['effect']}: {name}", failures)
        check(bool(rule["resource"]), f"non-empty permission resource: {name}", failures)

    check(rules == expected_rules(name), f"least-privilege V2 permission contract: {name}", failures)
    return mode if mode in ("primary", "subagent") else None


def main() -> int:
    failures: list[str] = []
    required_files = [
        "AGENTS.md", "README.md", "opencode.json",
        *[f".opencode/agents/{name}.md" for name in AGENTS],
        ".opencode/workflows/research.md", ".opencode/workflows/research-and-design.md",
        ".opencode/workflows/code-review.md",
        ".opencode/prompts/specification-analysis.md", ".opencode/prompts/architecture-decision.md",
        ".opencode/prompts/repository-review.md", ".opencode/prompts/research-task.md",
        ".opencode/schemas/task-package.schema.json", ".opencode/schemas/agent-result.schema.json",
    ]
    for relative in required_files:
        path = ROOT / relative
        check(path.is_file() and path.stat().st_size > 0, f"required non-empty file: {relative}", failures)

    for directory in ("workspace/research", "workspace/specifications", "workspace/evidence",
                      "workspace/decisions", "workspace/deliverables"):
        check((ROOT / directory).is_dir(), f"workspace directory: {directory}", failures)

    try:
        config = json.loads((ROOT / "opencode.json").read_text(encoding="utf-8"))
        check(True, "opencode.json parses as JSON", failures)
    except (OSError, json.JSONDecodeError) as error:
        config = {}
        check(False, f"opencode.json parses as JSON ({error})", failures)
    check(config.get("default_agent") == "professor", "default agent is professor", failures)
    experimental = config.get("experimental", {})
    check(isinstance(experimental, dict) and experimental.get("subagent_depth") == 1 and experimental.get("todo") is True,
          "experimental.subagent_depth=1 and experimental.todo=true (V2 location)", failures)
    check("subagent_depth" not in config, "deprecated top-level subagent_depth is absent", failures)

    parsed_agents: dict[str, str] = {}
    for name in AGENTS:
        path = ROOT / ".opencode" / "agents" / f"{name}.md"
        if path.is_file():
            mode = validate_agent(name, path.read_text(encoding="utf-8"), failures)
            if mode:
                parsed_agents[name] = mode
    check(parsed_agents == AGENTS, "agent filenames and expected modes are consistent", failures)
    check(sum(mode == "primary" for mode in parsed_agents.values()) == 1,
          "exactly one project primary agent", failures)

    for relative, headings in REQUIRED_HEADINGS.items():
        path = ROOT / relative
        content = path.read_text(encoding="utf-8") if path.exists() else ""
        for heading in headings:
            check(heading in content, f"required section in {relative}: {heading}", failures)

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    tree = readme.split("## 4. Prerequisites", 1)[0]
    for relative in required_files[3:]:
        if relative.startswith(".opencode/"):
            check(Path(relative).name in tree, f"README inventories {relative}", failures)
    for match in re.findall(r"(?:\.opencode|workspace)/[A-Za-z0-9_./-]+", readme):
        candidate = match.rstrip(".,:;`)")
        check((ROOT / candidate).exists(), f"README path resolves: {candidate}", failures)

    schema_result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validate_schemas.py")],
        cwd=ROOT, text=True, capture_output=True,
    )
    print(schema_result.stdout, end="")
    if schema_result.stderr:
        print(schema_result.stderr, end="", file=sys.stderr)
    check(schema_result.returncode == 0, "task and result schema fixtures", failures)

    executable = shutil.which("opencode")
    if not executable:
        print("NOT_VERIFIED: opencode agent discovery (CLI unavailable)")
        failures.append("agent discovery was not verified")
    else:
        try:
            from agent_discovery import parse_agent_discovery

            result = subprocess.run(
                [executable, "debug", "agents"], cwd=ROOT, text=True,
                capture_output=True, timeout=60,
            )
            try:
                discovered = parse_agent_discovery(result.stdout)
            except (json.JSONDecodeError, TypeError, ValueError) as error:
                discovered = {}
                print(f"OpenCode debug agents returned unparseable JSON: {error}", file=sys.stderr)
                if result.stderr:
                    print(result.stderr, end="", file=sys.stderr)
            for name, mode in AGENTS.items():
                check(discovered.get(name) == mode,
                      f"OpenCode discovers {name} as {mode} (observed: {discovered.get(name, 'missing')})",
                      failures)
            project_modes = {name: discovered[name] for name in AGENTS if name in discovered}
            check(sum(mode == "primary" for mode in project_modes.values()) == 1,
                  "discovery has exactly one expected primary agent", failures)
            check(discovered.get(config.get("default_agent")) == "primary",
                  "discovered default agent is primary", failures)
            check(result.returncode == 0, "opencode debug agents exits successfully", failures)
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"NOT_VERIFIED: opencode agent discovery ({error})")
            failures.append("agent discovery could not complete")

    print(f"Project validation: {len(failures)} failure(s).")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
