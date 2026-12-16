"""An independently maintained gate must catch omissions in the shipped files."""
import json
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
MEMBER = ROOT / "plugins/akbs-member-ops"


def run_probe(member: Path):
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "scripts/validate_incoming_contract_gate.py"),
         "--distribution-root", str(member)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40,
    )


def test_extracted_release_and_recovery_are_checked_against_external_policy(tmp_path):
    candidate = tmp_path / "extracted"
    shutil.copytree(MEMBER, candidate)
    expected = json.loads((MEMBER / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
    installed = run_probe(candidate)
    assert installed.returncode == 0, installed.stderr
    assert json.loads(installed.stdout)["member"] == {
        "version": expected, "attribution": [None, "2025-12-31"],
        "timezone": "Asia/Shanghai", "unidentified_release": "UNKNOWN",
    }
    scripts = candidate / "internal/incoming-v2/scripts"
    rules = scripts / "akbs_intake/asia-shanghai-tzif.bin"
    original_rules = rules.read_bytes()
    rules.unlink()
    broken = run_probe(candidate)
    assert broken.returncode != 0 and rules.name in broken.stderr
    rules.write_bytes(original_rules)
    manifest = scripts / "akbs_intake/patch/manifest.py"
    original_manifest = manifest.read_bytes()
    manifest.write_bytes(original_manifest.replace(b'"patch_attribution_date"', b'"omitted_date"'))
    broken = run_probe(candidate)
    assert broken.returncode != 0 and "lost backfill date" in broken.stderr
    manifest.write_bytes(original_manifest)
    restored = run_probe(candidate)
    assert restored.returncode == 0, restored.stderr
    assert json.loads(restored.stdout) == json.loads(installed.stdout)
