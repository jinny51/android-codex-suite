#!/usr/bin/env python3
"""Validate the compact three-plugin topology and orchestration extension contract."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
MEMBER = ROOT / "plugins/akbs-member-ops"
CORE = ROOT / "plugins/android-engineering-ops"
JINNY = ROOT / "plugins/jinny-android-practices"
TOPOLOGY = ROOT / "contracts/plugin-topology/v3/active-topology.json"
MATRIX = ROOT / "contracts/plugin-topology/v3/compatibility-matrix.json"
EXTENSION_SCHEMA = ROOT / "contracts/android-orchestration-extension/v1/extension.schema.json"
PACKAGE_SCHEMA = ROOT / "contracts/incoming/v2/knowledge-incoming-package.schema.json"
PACKAGE_FIXTURE = ROOT / "contracts/incoming/v2/fixtures/patch.manifest.json"
EXPECTED = {
    "akbs-member-ops": {
        "version": "2.3.38",
        "skills": {
            "akbs-member-setup", "akbs-knowledge-search",
            "akbs-knowledge-merge-review", "akbs-daily-report",
            "akbs-weekly-report", "akbs-patch-submit", "akbs-doc-submit",
        },
    },
    "android-engineering-ops": {
        "version": "3.3.14",
        "skills": {
            "android-change-workflow", "android-source-access",
            "android-remote-channel", "android-remote-build-deploy",
            "android-patch-capture",
        },
    },
    "jinny-android-practices": {
        "version": "3.0.1",
        "skills": {"jinny-android-orchestrator", "jinny-android-coding-practices"},
    },
}
REQUIRED_BEHAVIOR = {
    "read", "write", "default", "fallback", "activation",
    "deprecation", "removal", "test",
}
COMPONENT_LAYERS = {
    "application", "platform", "native", "hal", "kernel", "device", "build",
}


class TopologyError(ValueError):
    pass


def load(path: Path) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise TopologyError(f"duplicate JSON key {key}: {path}")
            value[key] = item
        return value

    try:
        result = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TopologyError(f"invalid JSON: {path}: {exc}") from exc
    if not isinstance(result, dict):
        raise TopologyError(f"JSON root must be an object: {path}")
    return result


def skill_name(skill_file: Path) -> str:
    text = skill_file.read_text(encoding="utf-8")
    match = re.search(r"^name:\s*([a-z0-9][a-z0-9-]*)\s*$", text, re.MULTILINE)
    if match is None:
        raise TopologyError(f"Skill has no valid name: {skill_file}")
    return match.group(1)


def manifest_skills(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    return set(re.findall(r'^name = "([a-z0-9][a-z0-9-]*)"$', text, re.MULTILINE))


def text(value: Any, label: str, limit: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip() or (limit is not None and len(value) > limit):
        raise TopologyError(f"invalid text: {label}")
    return value


def strings(value: Any, label: str) -> None:
    if not isinstance(value, list):
        raise TopologyError(f"expected array: {label}")
    for item in value:
        text(item, label)


def https_url(value: Any, label: str) -> None:
    text(value, label, 2048)
    try:
        parsed = urlsplit(value)
        parsed.port  # Accessing the property rejects malformed ports.
        valid = (parsed.scheme == "https" and parsed.hostname
                 and parsed.username is None and parsed.password is None
                 and not any(character.isspace() for character in value))
    except ValueError as exc:
        raise TopologyError(f"invalid HTTPS URL: {label}") from exc
    if not valid:
        raise TopologyError(f"invalid HTTPS URL: {label}")


def local_path(root: Path, value: Any, label: str, *, directory: bool) -> Path:
    text(value, label)
    if not value.startswith("./") or "\\" in value or ".." in Path(value).parts:
        raise TopologyError(f"path must be ./-relative and stay inside its root: {label}")
    target = (root / value).resolve()
    if not target.is_relative_to(root.resolve()):
        raise TopologyError(f"path escapes its root: {label}")
    if not (target.is_dir() if directory else target.is_file()):
        raise TopologyError(f"declared path does not exist with the expected type: {label}")
    return target


def validate_plugin_metadata(plugin: dict[str, Any], root: Path) -> None:
    """Validate this private suite's Codex compatibility shape, not portal submission."""
    text(plugin.get("name"), "name", 64)
    version = text(plugin.get("version"), "version")
    if re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?", version) is None:
        raise TopologyError("invalid semantic version")
    if "-" in version.split("+", 1)[0]:
        prerelease = version.split("+", 1)[0].split("-", 1)[1]
        if any(item.isdigit() and len(item) > 1 and item.startswith("0") for item in prerelease.split(".")):
            raise TopologyError("invalid semantic version")
    text(plugin.get("description"), "description", 4000)
    author = plugin.get("author")
    if not isinstance(author, dict):
        raise TopologyError("author must be an object")
    text(author.get("name"), "author.name", 120)
    if "email" in author:
        text(author["email"], "author.email", 320)
    if "url" in author:
        https_url(author["url"], "author.url")
    if "homepage" in plugin:
        https_url(plugin["homepage"], "homepage")
    for field in ("repository", "license", "id"):
        if field in plugin:
            text(plugin[field], field)
    if "keywords" in plugin:
        strings(plugin["keywords"], "keywords")
    local_path(root, plugin.get("skills"), "skills", directory=True)
    interface = plugin.get("interface")
    if not isinstance(interface, dict):
        raise TopologyError("interface must be an object")
    # Check declared local metadata. Public listing lengths, review material and
    # absent icons are outside this private suite gate; this is not portal parity.
    for field in ("displayName", "shortDescription", "longDescription", "developerName", "category"):
        if field in interface:
            text(interface[field], f"interface.{field}")
    if "capabilities" in interface:
        strings(interface["capabilities"], "interface.capabilities")
    if "defaultPrompt" in interface:
        prompts = interface["defaultPrompt"]
        if isinstance(prompts, str):
            text(prompts, "interface.defaultPrompt")
        else:
            strings(prompts, "interface.defaultPrompt")
    for field in ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL"):
        if field in interface:
            https_url(interface[field], f"interface.{field}")
    for field in ("brandColor", "brandColorDark"):
        if field in interface and (not isinstance(interface[field], str) or re.fullmatch(r"#[0-9A-Fa-f]{6}", interface[field]) is None):
            raise TopologyError(f"invalid color: interface.{field}")
    for field in ("composerIcon", "composerIconDark", "logo", "logoDark"):
        if field in interface:
            local_path(root, interface[field], f"interface.{field}", directory=False)
    if "screenshots" in interface:
        strings(interface["screenshots"], "interface.screenshots")
        for path in interface["screenshots"]:
            local_path(root, path, "interface.screenshots", directory=False)


MEMBER_EXTENSION = re.compile(r"akbs-(report|curation|plugin|admin)-[a-z][a-z0-9]*(?:-[a-z0-9]+)*")


def member_extensions(root: Path) -> set[str]:
    """The fixed manifest pins built-ins. Each optional Skill describes itself."""
    builtins = EXPECTED["akbs-member-ops"]["skills"]
    reserved = {"akbs-plugin-maintainer", "akbs-curation-maintainer"}
    result = set()
    for folder in (root / "skills").iterdir():
        if folder.is_symlink():
            raise TopologyError(f"linked Skill directory: {folder.name}")
        if not folder.is_dir() or folder.name in builtins:
            continue
        name = folder.name
        if name in reserved or len(name) > 64 or not MEMBER_EXTENSION.fullmatch(name):
            raise TopologyError(f"unexpected member Skill namespace: {name}")
        if any(path.is_symlink() for path in folder.rglob("*")):
            raise TopologyError(f"linked extension content: {name}")
        entry = folder / "SKILL.md"
        if not entry.is_file():
            raise TopologyError(f"missing extension entry: {name}")
        header = re.fullmatch(r"---\n(.*?)\n---\n(.+)", entry.read_text(encoding="utf-8"), re.S)
        if not header or not header[2].strip():
            raise TopologyError(f"invalid extension instructions: {name}")
        # Deliberately small frontmatter grammar, no aliases, duplicate keys or nested YAML.
        fields = header[1].splitlines()
        if len(fields) != 2 or fields[0] != "name: " + name or not re.fullmatch(
                r"description: [^!&*{}\[\]#|>@\x60\s].*", fields[1]):
            raise TopologyError(f"invalid extension metadata: {name}")
        if "preflight-install-family" not in header[2] or "status=PASS" not in header[2]:
            raise TopologyError(f"missing installation-family preflight: {name}")
        result.add(name)
    return result


def validate_plugins() -> None:
    marketplace = load(ROOT / ".agents/plugins/marketplace.json")
    text(marketplace.get("name"), "marketplace.name")
    entries = marketplace.get("plugins")
    if not isinstance(entries, list):
        raise TopologyError("marketplace.plugins must be an array")
    listed: set[str] = set()
    for row in entries:
        if not isinstance(row, dict):
            raise TopologyError("marketplace plugin entry must be an object")
        plugin_id = text(row.get("name"), "marketplace plugin name")
        if plugin_id in listed:
            raise TopologyError(f"duplicate marketplace plugin: {plugin_id}")
        listed.add(plugin_id)
        if plugin_id not in EXPECTED:
            raise TopologyError(f"unexpected marketplace plugin: {plugin_id}")
        source = row.get("source")
        if isinstance(source, str):
            path = source
        elif isinstance(source, dict) and source.get("source") == "local":
            path = source.get("path")
        else:
            raise TopologyError(f"marketplace source must be local: {plugin_id}")
        target = local_path(ROOT, path, f"marketplace source: {plugin_id}", directory=True)
        if target != (ROOT / "plugins" / plugin_id).resolve():
            raise TopologyError(f"marketplace source points to a different plugin: {plugin_id}")
        policy = row.get("policy")
        if not isinstance(policy, dict):
            raise TopologyError(f"marketplace policy must be an object: {plugin_id}")
        if policy.get("installation") not in ("AVAILABLE", "INSTALLED_BY_DEFAULT", "NOT_AVAILABLE"):
            raise TopologyError(f"invalid marketplace installation policy: {plugin_id}")
        text(policy.get("authentication"), f"marketplace authentication: {plugin_id}")
        text(row.get("category"), f"marketplace category: {plugin_id}")
    if listed != set(EXPECTED):
        raise TopologyError(f"marketplace plugin set differs: {sorted(listed)}")
    for plugin_id, expected in EXPECTED.items():
        root = ROOT / "plugins" / plugin_id
        plugin = load(root / ".codex-plugin/plugin.json")
        validate_plugin_metadata(plugin, root)
        if plugin.get("name") != plugin_id or plugin.get("version") != expected["version"]:
            raise TopologyError(f"plugin identity/version differs: {plugin_id}")
        if plugin.get("skills") != "./skills/":
            raise TopologyError(f"plugin skills root differs: {plugin_id}")
        actual = {path.parent.name for path in (root / "skills").glob("*/SKILL.md")}
        extra = member_extensions(root) if plugin_id == "akbs-member-ops" else set()
        if actual != expected["skills"] | extra:
            raise TopologyError(f"plugin Skill set differs: {plugin_id}: {sorted(actual)}")
        if manifest_skills(ROOT / "manifests" / f"{plugin_id}.toml") != expected["skills"]:
            raise TopologyError(f"Skill manifest differs: {plugin_id}")
        for name in actual:
            skill_root = root / "skills" / name
            if skill_name(skill_root / "SKILL.md") != name:
                raise TopologyError(f"Skill directory/frontmatter differs: {plugin_id}/{name}")
            agents = skill_root / "agents/openai.yaml"
            if not agents.is_file() or f"${name}" not in agents.read_text(encoding="utf-8"):
                raise TopologyError(f"Skill metadata is missing its default prompt: {plugin_id}/{name}")
            if not (ROOT / "docs/skills" / plugin_id / name / "README.md").is_file():
                raise TopologyError(f"Skill docs missing: {plugin_id}/{name}")
            if (skill_root / "README.md").exists():
                raise TopologyError(f"runtime Skill README is forbidden: {plugin_id}/{name}")


def validate_topology() -> None:
    topology = load(TOPOLOGY)
    if topology.get("schema") != "android-plugin-topology-v3":
        raise TopologyError("active topology schema differs")
    rows = {row.get("id"): row for row in topology.get("plugins", [])}
    if set(rows) != set(EXPECTED):
        raise TopologyError("active topology plugin set differs")
    for plugin_id, expected in EXPECTED.items():
        row = rows[plugin_id]
        if row.get("version") != expected["version"] or set(row.get("skills", [])) != expected["skills"]:
            raise TopologyError(f"active topology row differs: {plugin_id}")
    policy = (topology.get("internal_modules") or {}).get("android_change_policy") or {}
    if policy != {
        "contract": "plugins/android-engineering-ops/contracts/android-change-policy/v1/policy.json",
        "runtime": "plugins/android-engineering-ops/lib/android_engineering_ops/policy",
        "consumers": ["android-change-workflow", "android-patch-capture"],
        "public_skill": False,
    }:
        raise TopologyError("shared Android change policy module differs")
    extension = topology.get("orchestration_extension") or {}
    if (
        extension.get("default_mode") != "none"
        or extension.get("modes") != ["none", "jinny", "custom"]
        or extension.get("selected_skill_runs_in") != "current_user_task"
    ):
        raise TopologyError("orchestration extension defaults differ")

    matrix = load(MATRIX)
    if matrix.get("schema") != "android-plugin-compatibility-matrix-v3":
        raise TopologyError("compatibility matrix schema differs")
    if set(matrix.get("required_behavior_keys", [])) != REQUIRED_BEHAVIOR:
        raise TopologyError("compatibility matrix required keys differ")
    surface_ids: set[str] = set()
    for row in matrix.get("rows", []):
        surface = row.get("surface_id")
        if not isinstance(surface, str) or surface in surface_ids:
            raise TopologyError("compatibility matrix surface identity is invalid")
        surface_ids.add(surface)
        missing = REQUIRED_BEHAVIOR - set(row)
        if missing:
            raise TopologyError(f"compatibility row {surface} misses {sorted(missing)}")
    if "skill.android-change-policy" not in surface_ids:
        raise TopologyError("removed public policy Skill lacks a compatibility row")


def validate_extension() -> None:
    core_schema = CORE / "contracts/android-orchestration-extension/v1/extension.schema.json"
    if EXTENSION_SCHEMA.read_bytes() != core_schema.read_bytes():
        raise TopologyError("root/core orchestration schemas differ")
    sys.path.insert(0, str(CORE / "lib"))
    from android_engineering_ops.json_contract import validate_document

    extension_path = JINNY / "contracts/android-orchestration-extension/v1/extension.json"
    extension = load(extension_path)
    validate_document(extension, EXTENSION_SCHEMA)
    if extension != {
        "schema": "android-orchestration-extension-v1",
        "provider_id": "jinny-android-practices",
        "provider_version": "3.0.1",
        "compatible_core_contracts": ["android-engineering-orchestration-v1"],
        "orchestrator": {"skill_id": "jinny-android-orchestrator"},
    }:
        raise TopologyError("Jinny extension manifest is not minimal or differs")


def validate_preserved_contracts() -> None:
    member_schema = MEMBER / "internal/incoming-v2/references/knowledge-incoming-package.schema.json"
    if PACKAGE_SCHEMA.read_bytes() != member_schema.read_bytes():
        raise TopologyError("current v2 package schema copies differ")

    sys.path.insert(0, str(CORE / "lib"))
    from android_engineering_ops.json_contract import validate_document
    from android_engineering_ops.knowledge_rules import VALID_FRAMEWORK_PLATFORMS

    package = load(PACKAGE_FIXTURE)
    validate_document(package, PACKAGE_SCHEMA)
    if package.get("package_kind") != "android_change" or package.get("schema_version") != "2":
        raise TopologyError("Android changes no longer use the current v2 package")
    components = package.get("components")
    if not isinstance(components, list) or not components:
        raise TopologyError("Android change components are missing")
    patch_paths: list[str] = []
    for row in components:
        if set(row) != {"layer", "patches"} or row["layer"] not in COMPONENT_LAYERS:
            raise TopologyError("Android change component row differs")
        patch_paths.extend(row["patches"])
    if sorted(patch_paths) != sorted(package["files"]["patches"]):
        raise TopologyError("Android change patches are not mapped exactly once")
    if set(VALID_FRAMEWORK_PLATFORMS) != {"mtk", "rk", "unisoc"}:
        raise TopologyError("Android platform tokens changed")


def validate_removed_runtime() -> None:
    forbidden = [
        ROOT / "contracts/android-practices-provider",
        ROOT / "contracts/android-change-workflow",
        CORE / "contracts/android-practices-provider",
        CORE / "contracts/android-change-workflow",
        ROOT / "contracts/incoming/v2/akbs-android-change-package.schema.json",
        CORE / "contracts/incoming/v2/akbs-android-change-package.schema.json",
        CORE / "lib/android_engineering_ops/practices",
        CORE / "lib/android_engineering_ops/workflow",
        CORE / "skills/android-change-workflow/scripts/android_change_controller.py",
        CORE / "skills/android-change-workflow/scripts/resolve_android_practices.py",
        CORE / "skills/android-change-policy",
        ROOT / "docs/skills/android-engineering-ops/android-change-policy",
        JINNY / "contracts/android-practices-provider",
        JINNY / "lib/jinny_android_practices",
        JINNY / "skills/jinny-android-execution-policy",
        JINNY / "skills/jinny-android-coding-practices/scripts/jinny_coding_policy.py",
    ]
    leftovers = [str(path.relative_to(ROOT)) for path in forbidden if path.exists()]
    if leftovers:
        raise TopologyError(f"retired runtime artifacts remain: {leftovers}")
    stale_tokens = (
        "android-practices-provider-v1", "coding-policy-decision-v1",
        "execution-policy-decision-v1", "jinny-android-execution-policy",
        "resolve_android_practices.py", "android_change_controller.py",
        "Android change v2", "android-change-package-v2",
    )
    active_files = [ROOT / "README.md"]
    for base in (
        CORE, JINNY, ROOT / "docs/skills/android-engineering-ops",
        ROOT / "docs/skills/jinny-android-practices",
    ):
        active_files.extend(path for path in base.rglob("*") if path.is_file())
    for path in active_files:
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        text = path.read_text(encoding="utf-8")
        found = [token for token in stale_tokens if token in text]
        if found:
            raise TopologyError(f"retired runtime text remains in {path.relative_to(ROOT)}: {found}")


def main() -> int:
    try:
        validate_plugins()
        validate_topology()
        validate_extension()
        validate_preserved_contracts()
        validate_removed_runtime()
    except (TopologyError, KeyError, OSError, ValueError) as exc:
        print(f"PLUGIN_TOPOLOGY_INVALID: {exc}", file=sys.stderr)
        return 1
    print("Active plugin topology valid: core-direct plus explicit optional orchestration")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
