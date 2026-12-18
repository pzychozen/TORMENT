#!/usr/bin/env python3
"""
check_forge_output.py — Acceptance checker for start/torment_character_creator.html

Rejects known injected fingerprinting signatures and NUL bytes across the whole file.
Requires placeholder-only provider environment templates without browser secret inputs.
Then validates Solo template contracts and the shared native Hive client guards.
The executable native Hive flow is covered by check_forge_hivemind.py.

Native and legacy generators can coexist. Check their actual function bodies and
the shared helpers that generate their output.

Runs manually and in the existing CodeQL workflow on pushes and pull requests.

Exit codes:
    0 — all sections pass.
    1 — at least one guard tripped.
    2 — parse error (HTML shape changed; update this script).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

HTML_PATH = Path(__file__).resolve().parent.parent / "start" / "torment_character_creator.html"


# Whole-file signatures from the known injected fingerprinting regression.
# Keep these specific: ordinary navigator reads are allowed.
WHOLE_FILE_FORBIDDEN: List[Tuple[str, bytes]] = [
    ("GLS/ user-agent marker", rb"GLS/"),
    ("navigator.userAgent assignment",
     rb"""\bnavigator\s*(?:\.\s*userAgent\b|\[\s*['"]userAgent['"]\s*\])\s*(?:\+?=|\|\|=|\?\?=)(?!=)"""),
    ("navigator.userAgent property override",
     rb"""(?:Object|Reflect)\s*\.\s*defineProperty\s*\(\s*(?:(?:window|globalThis)\s*\.\s*)?(?:navigator|Navigator\s*\.\s*prototype)\s*,\s*['"]userAgent['"]"""),
    ("navigator.userAgent properties override",
     rb"""Object\s*\.\s*defineProperties\s*\(\s*(?:(?:window|globalThis)\s*\.\s*)?(?:navigator|Navigator\s*\.\s*prototype)\s*,\s*\{[^{}]*?\buserAgent\b\s*['"]?\s*:"""),
    ("navigator.userAgent getter override",
     rb"""\bnavigator\s*\.\s*__defineGetter__\s*\(\s*['"]userAgent['"]"""),
    ("PluginArray.prototype", rb"\bPluginArray\s*\.\s*prototype\b"),
    ("fake plugin REST Tester", rb"REST Tester"),
    ("fake plugin ChanWebPlugin", rb"ChanWebPlugin"),
    ("fake plugin SpecialPlayer", rb"SpecialPlayer"),
    ("NUL byte", rb"\x00"),
]


def check_whole_file(source: bytes) -> List[str]:
    """Reject known injection signatures before decoding or discovering sections."""
    failures: List[str] = []
    for label, pattern in WHOLE_FILE_FORBIDDEN:
        match = re.search(pattern, source)
        if match:
            line = source[:match.start()].count(b"\n") + 1
            failures.append(
                f"  FORBIDDEN whole-file signature: {label} (line {line}); "
                "remove the injected code or corrupt byte."
            )
    return failures


# S2 covers the retired browser fields and the provider environment templates.
# Environment variable names and SDK os.environ reads remain legitimate.
PROVIDER_SECRET_INPUT_IDS = ("claude-key", "openai-key")
PROVIDER_ENV_KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")


def one_placeholder(values: List[str]) -> bool:
    return len(values) == 1 and re.fullmatch(r"""\s*(['"])your_key_here\1\s*""", values[0]) is not None


def check_provider_secrets(source: str, functions: Dict[str, str]) -> List[str]:
    """Keep provider credentials outside Forge-owned input and output state."""
    failures: List[str] = []
    for field_id in PROVIDER_SECRET_INPUT_IDS:
        if field_id in source:
            failures.append(
                f"  FORBIDDEN provider secret input/access: {field_id}; "
                "configure credentials in the terminal instead."
            )

    for key in PROVIDER_ENV_KEYS:
        # Each Solo generator independently emits both shell formats.
        literal_binding = (
            rf"""llmVars\s*\.\s*push\s*\(\s*\{{\s*key\s*:\s*['"]{key}['"]"""
            r"""\s*,\s*val\s*:\s*['"]your_key_here['"]\s*\}\s*\)\s*;"""
        )
        for name in ("generateSolo", "generateNativeSolo"):
            if name not in functions:
                continue
            bindings = re.findall(
                rf"""llmVars\s*\.\s*push\s*\((?=[^;]*['"]{key}['"])[^;]*;""",
                functions[name],
            )
            if len(bindings) != 1 or not re.fullmatch(literal_binding, bindings[0]):
                failures.append(f"  {name}: {key} must have one literal your_key_here binding.")

        if '// <<< BEGIN native_hive_client >>>' in source:
            hive = functions.get("generateNativeHivemind", functions["generateHivemind"])
            binding = re.search(r'const hiveCredentials = (.*?);', hive, re.S)
            values = re.findall(
                rf"""\{{\s*key\s*:\s*['"]{key}['"]\s*,\s*val\s*:\s*([^}}]*)\}}""",
                binding[1] if binding else "",
            )
            if not one_placeholder(values):
                failures.append(f"  Native Hivemind {key} must remain a literal placeholder.")
            if "generateNativeHivemind" in functions:
                # Legacy Hive gets its environment pairs from this shared helper.
                helper = functions["creatorLanguageVars"]
                values = re.findall(rf"""\[\s*['"]{key}['"]\s*,\s*([^\]]*)\]""", helper)
                if not one_placeholder(values) or "creatorLanguageVars()" not in functions["generateHivemind"]:
                    failures.append(f"  Legacy Hivemind {key} must use the literal placeholder.")
            continue
        # Historical Hivemind emitted each shell command directly. Require the whole literal
        # statement, not just a placeholder fallback within a dynamic expression.
        for command in ("export", "set"):
            statements = re.findall(
                rf"""envOutput\s*\+=\s*['"\x60]{command}\s+{key}\b[^\r\n]*""",
                functions["generateHivemind"],
            )
            literal_command = (
                rf"""envOutput\s*\+=\s*(['"]){command}\s+{key}=your_key_here"""
                r"""(?:\\n)+\1\s*;\s*"""
            )
            if len(statements) != 1 or not re.fullmatch(literal_command, statements[0]):
                failures.append(
                    f"  Hivemind {command} {key} must be one literal "
                    "your_key_here command; do not concatenate a browser value."
                )
    return failures


# ---------------------------------------------------------------------------
# Section discovery
# ---------------------------------------------------------------------------

# Fence-comment sub-sections inside generateHivemind.
# Each entry: (section_name, begin_fence_regex, end_fence_regex)
HIVEMIND_FENCES = [
    ("hivemind_window",     r"//\s*<<<\s*BEGIN\s+window\s*>>>",     r"//\s*<<<\s*END\s+window\s*>>>"),
    ("hivemind_basic_hive", r"//\s*<<<\s*BEGIN\s+basic_hive\s*>>>", r"//\s*<<<\s*END\s+basic_hive\s*>>>"),
    ("hivemind_broadcast",  r"//\s*<<<\s*BEGIN\s+broadcast\s*>>>",  r"//\s*<<<\s*END\s+broadcast\s*>>>"),
]


def find_function_sections(lines: List[str]) -> Dict[str, Tuple[int, int]]:
    """Each top-level Forge function ends before the next declaration or script end."""
    sections: Dict[str, Tuple[int, int]] = {}
    name = None
    start = 0
    for i, line in enumerate([*lines, "</script>"], 1):
        match = re.match(r"^function (\w+)\s*\(", line)
        if match or line.startswith("</script>"):
            if name is not None:
                sections[name] = (start, i - 1)
            name = match[1] if match else None
            start = i
    return sections


def find_fence_sections(
    lines: List[str], outer: Tuple[int, int]
) -> Dict[str, Tuple[int, int]]:
    """Within outer (start_line, end_line), locate each fenced sub-section."""
    outer_start, outer_end = outer
    found: Dict[str, Tuple[int, int]] = {}
    for name, begin_re, end_re in HIVEMIND_FENCES:
        begin_pat = re.compile(begin_re)
        end_pat = re.compile(end_re)
        begin_ln: int | None = None
        end_ln: int | None = None
        for i in range(outer_start, outer_end + 1):
            ln = lines[i - 1]
            if begin_ln is None and begin_pat.search(ln):
                begin_ln = i
                continue
            if begin_ln is not None and end_pat.search(ln):
                end_ln = i
                break
        if begin_ln is not None and end_ln is not None:
            found[name] = (begin_ln, end_ln)
    return found


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------

ALL_SECTIONS = ["solo", "legacy_solo", "hivemind_window", "hivemind_basic_hive", "hivemind_broadcast"]
DOCTRINAL_SOLO_LIKE = ["solo", "legacy_solo", "hivemind_basic_hive"]  # no /switch laundering applies
FIELD_SHAPE_ALL = ALL_SECTIONS  # all emitted Python must speak the TORMENT shapes

# Patterns that MUST NOT appear.
# Entry: (label, regex, applies_to_sections)
FORBIDDEN: List[Tuple[str, str, List[str]]] = [
    ("retired Solo REST bootstrap", r"/workspace/create|/agent/create", ["solo"]),
    ("unsupported Solo identity endpoint", r"""/agent/[^/\s"']+/identity(?!\w)""", ["solo"]),
    ("unsupported Solo /identity command or route", r"/identity\b", ["solo"]),
    ("retired Solo automatic installation claim",
     r"First run creates workspace \+ agent automatically", ["solo"]),
    ("retired Solo companion preset",
     r"TORMENT_PROFILE=companion|key:\s*['\"]TORMENT_PROFILE['\"],\s*val:\s*['\"]companion", ["solo"]),
    # ---- shared field-shape contracts (SOLO_ALIGNMENT_SPEC §4) ----
    ("wrong memory key `text` preferred",
     r"""h(?:it)?\.get\(\s*["']text["']""",
     FIELD_SHAPE_ALL),
    ("wrong char-ctx key `identity_mode`",
     r"""["']identity_mode["']""",
     FIELD_SHAPE_ALL),
    ("wrong drift key `drift` (must be drift_score/drift_summary)",
     r"""\.get\(\s*["']drift["']\s*\)""",
     FIELD_SHAPE_ALL),
    ("wrong identity path `/character/identity`",
     r"""/character/identity""",
     FIELD_SHAPE_ALL),
    ("doctrinal violation: firstLine seed-trait laundering",
     r"""\bfirstLine\b""",
     DOCTRINAL_SOLO_LIKE),
    ("doctrinal violation: 'Stay true to who you are' scaffolding",
     r"""Stay true to who you are""",
     DOCTRINAL_SOLO_LIKE),
    ("lazy ingest summary `responded about the topic`",
     r"""responded about the topic""",
     DOCTRINAL_SOLO_LIKE),

    # ---- basic_hive mode (BASIC_HIVE_AGENT_SPEC §4d) ----
    ("basic_hive must not expose /switch slash command",
     r'''if\s+op\s*==\s*["\']/switch["\']''',
     ["hivemind_basic_hive"]),
    ("basic_hive must not expose /agents slash command",
     r'''if\s+op\s*==\s*["\']/agents["\']''',
     ["hivemind_basic_hive"]),
    ("basic_hive must not expose /help slash command",
     r'''if\s+op\s*==\s*["\']/help["\']''',
     ["hivemind_basic_hive"]),
    ("basic_hive --agent must be required (no default=sorted(AGENTS.keys))",
     r"""default=sorted\(AGENTS\.keys""",
     ["hivemind_basic_hive"]),
    ("basic_hive banner must not advertise /switch command",
     r"""/switch\s+<agent_id>""",
     ["hivemind_basic_hive"]),

    # ---- broadcast mode (BASIC_HIVE_AGENT_SPEC §4c) ----
    ("broadcast must not expose /switch slash command",
     r'''if\s+op\s*==\s*["\']/switch["\']''',
     ["hivemind_broadcast"]),
]

# Patterns that MUST appear.
REQUIRED: List[Tuple[str, str, List[str]]] = [
    # ---- shared field-shape contracts ----
    ("format_memories reads `summary` key",
     r"""h(?:it)?\.get\(\s*["']summary["']""",
     FIELD_SHAPE_ALL),
    ("format_character_context reads `seed_preamble`",
     r"""["']seed_preamble["']""",
     FIELD_SHAPE_ALL),
    ("format_character_context reads `recommendations`",
     r"""["']recommendations["']""",
     FIELD_SHAPE_ALL),
    ("format_drift_note reads `drift_score`",
     r"""["']drift_score["']""",
     FIELD_SHAPE_ALL),
    ("format_drift_note reads `drift_summary`",
     r"""["']drift_summary["']""",
     FIELD_SHAPE_ALL),
    ("retrieval tries `hits` before `results`",
     r"""\.get\(\s*["']hits["']""",
     FIELD_SHAPE_ALL),
    # Preserve the historical Hivemind window/basic_hive identity endpoint.
    # Native Solo uses health-only setup and ordinary query character_context.
    ("identity endpoint uses `/agent/{id}/identity`",
     r"""/agent/[^/\s"']+/identity(?!\w)""",
     ["hivemind_window", "hivemind_basic_hive"]),

    # ---- hivemind shared (COLLECTIVE_ROSTER) ----
    ("hivemind scripts include COLLECTIVE_ROSTER block",
     r"""COLLECTIVE_ROSTER\s*=\s*textwrap\.dedent""",
     ["hivemind_window", "hivemind_basic_hive", "hivemind_broadcast"]),

    # ---- window mode (BASIC_HIVE_AGENT_SPEC §4b) ----
    ("window mode exposes /switch slash command",
     r'''if\s+op\s*==\s*["\']/switch["\']''',
     ["hivemind_window"]),
    ("window mode exposes /agents slash command",
     r'''if\s+op\s*==\s*["\']/agents["\']''',
     ["hivemind_window"]),
    ("window mode --agent defaults to first agent",
     r"""default=sorted\(AGENTS\.keys\(\)\)\[0\]""",
     ["hivemind_window"]),

    # ---- basic_hive mode (BASIC_HIVE_AGENT_SPEC §4d) ----
    ("basic_hive --agent is required=True",
     r"""required\s*=\s*True""",
     ["hivemind_basic_hive"]),
    ("basic_hive banner/docstring mentions 'one terminal per agent' or 'basic'",
     r"""(?:one terminal per agent|Basic Hive Agent|basic mode)""",
     ["hivemind_basic_hive"]),

    # ---- broadcast mode (BASIC_HIVE_AGENT_SPEC §4c) ----
    ("broadcast iterates AGENTS.items() for broadcast loop",
     r"""for\s+\w+\s*,\s*\w+\s+in\s+AGENTS\.items\(\)""",
     ["hivemind_broadcast"]),
    ("broadcast banner mentions Broadcast or every agent",
     r"""(?:Broadcast|every agent)""",
     ["hivemind_broadcast"]),
]

# The pure assembly helper belongs only to Solo. Hivemind keeps its existing contract.
SOLO_GENESIS_REQUIRED = (
    "TORMENT_NATIVE_GENESIS_ONBOARDING_REQUEST", "data_root_identity", "ordered_domains",
    "identity_seed", "initial_overlay", "private_motif_domain_id", "profile_choice",
    "representation_lane", "python -m torment_service.native_genesis create",
    "--request", "--intent", "--profile-out", "--confirm-all-offline-conditions",
    "TORMENT_DATA_DIR", "TORMENT_DEPLOYMENT_PROFILE_JSON", "python -m torment_service",
)
REQUIRED.extend((term, re.escape(term), ["solo"]) for term in SOLO_GENESIS_REQUIRED)
REQUIRED.append(("onboarding version 1", r'(?:"version"|\bversion):\s*1\b', ["solo"]))
REQUIRED.extend([
    ("Solo initial policy owner command", r'torment_service\.domain_policy_setup', ["solo"]),
    ("Solo named policy posture", r'solo_private_v1', ["solo"]),
    ("Solo policy prepare/create/verify order", r"(?:\['prepare', 'create', 'verify'\]|domain_policy_setup prepare[\s\S]*domain_policy_setup create[\s\S]*domain_policy_setup verify)", ["solo"]),
    ("Solo saved policy request", r'torment_solo_policy_request\.json', ["solo"]),
    ("Solo startup follows policy commands", r"(?:commands\.push\('python -m torment_service'\)|domain_policy_setup verify[^\n]* && python -m torment_service)", ["solo"]),
    ("Solo policy failure gates startup", r"(?:commands\.join\(' && '\)|domain_policy_setup verify[^\n]* && )", ["solo"]),
    ("Solo ingest transports the caller mutation key", r'Idempotency-Key', ["solo"]),
    ("Solo allocates a fresh key for each new memory", r'uuid\.uuid4\(\)\.hex', ["solo"]),
    ("Solo ingest requires an explicit retry key", r'idempotency_key:\s*str', ["solo"]),
    ("Solo retries the retained write", r't_ingest\(\*\*pending_write\)', ["solo"]),
    ("curl explains retry-set identity", r'Reuse the same key only when retrying the same write', ["solo"]),
])


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def check_section(name: str, source: str) -> List[str]:
    failures: List[str] = []

    for label, pattern, applies in FORBIDDEN:
        if name not in applies:
            continue
        m = re.search(pattern, source)
        if m:
            prefix = source[: m.start()]
            rel_line = prefix.count("\n") + 1
            failures.append(
                f"  FORBIDDEN matched: {label}\n"
                f"    pattern: {pattern}\n"
                f"    hit (~section line {rel_line}): {m.group(0)!r}"
            )

    for label, pattern, applies in REQUIRED:
        if name not in applies:
            continue
        if not re.search(pattern, source):
            failures.append(
                f"  REQUIRED missing: {label}\n"
                f"    pattern: {pattern}"
            )

    return failures


def main() -> int:
    if not HTML_PATH.exists():
        print(f"error: forge HTML not found at {HTML_PATH}", file=sys.stderr)
        return 2

    raw = HTML_PATH.read_bytes()
    failures = check_whole_file(raw)
    if failures:
        print("[FAIL] whole_file:")
        for failure in failures:
            print(failure)
        return 1
    print("[PASS] whole_file")

    text = raw.decode("utf-8")
    lines = text.splitlines()
    fn_sections = find_function_sections(lines)
    split = "generateNativeSolo" in text or "generateNativeHivemind" in text
    native_hive = '// <<< BEGIN native_hive_client >>>' in text
    solo_name = "generateNativeSolo" if split else "generateSolo"
    hive_name = "generateNativeHivemind" if split else "generateHivemind"
    prefix = "buildNativeHivemind" if split else "buildHivemind"
    required = {"generateSolo", "generateHivemind", solo_name, hive_name}
    if split:
        required.add("creatorLanguageVars")
        if not native_hive:
            print("error: missing native_hive_client fence", file=sys.stderr)
            return 2
    if native_hive:
        required.update((prefix + "GenesisRequest", prefix + "Client"))
    missing = required.difference(fn_sections)
    if missing:
        print(f"error: missing Forge functions: {sorted(missing)}", file=sys.stderr)
        return 2
    functions = {name: "\n".join(lines[s - 1:e]) for name, (s, e) in fn_sections.items()}
    failures = check_provider_secrets(text, functions)
    if failures:
        print("[FAIL] provider_secrets:")
        for failure in failures:
            print(failure)
        return 1
    print("[PASS] provider_secrets")
    legacy_hive = split or not native_hive
    fence_sections = find_fence_sections(lines, fn_sections["generateHivemind"]) if legacy_hive else {}
    expected_fenced = {name for name, _, _ in HIVEMIND_FENCES} if legacy_hive else set()
    missing_fences = expected_fenced - set(fence_sections.keys())
    if missing_fences:
        print(f"error: missing fence sub-sections inside generateHivemind: "
              f"{sorted(missing_fences)}", file=sys.stderr)
        return 2

    sections: Dict[str, Tuple[int, int]] = {
        "solo": fn_sections[solo_name],
        **fence_sections,
    }
    if split:
        sections["legacy_solo"] = fn_sections["generateSolo"]

    print(f"Checking {HTML_PATH.name}")
    for n, (s, e) in sections.items():
        print(f"  section {n}: lines {s}-{e}")
    print()

    all_pass = True
    if native_hive:
        hive = "\n".join(functions[name] for name in (prefix + "GenesisRequest", hive_name, prefix + "Client"))
        required = ['version:2', 'hivemind_initial_v1', 'class HiveClient:',
            '"PENDING_WRITE"', '"NOT_ATTEMPTED"', '"COMPLETE"', 'Idempotency-Key',
            'def retry(self)', 'self.mode == "broadcast"', 'self.mode != "window"',
            'self.mode == "basic_hive" and not agent_id', 'stored', 'collective_context',
            'key_factory']
        # Mode behavior, wire shapes, retries and provider failures are executed
        # by check_forge_hivemind.py against the actual emitted clients.
        missing = [value for value in required if value not in hive]
        forbidden = [value for value in ('/workspace/create','/agent/create','/collective/events',
            '/collective/reingest','/proposals/status','/character/state','[LLM ERROR]') if value in hive]
        if missing or forbidden:
            all_pass = False
            print(f'[FAIL] native_hive: missing={missing}; forbidden={forbidden}')
        else:
            print('[PASS] native_hive shared three-mode client; run check_forge_hivemind.py for behavioral qualification')
    for name, (start, end) in sections.items():
        source = "\n".join(lines[start - 1:end])
        if name == "solo":
            helper = re.search(r"// <<< BEGIN solo_genesis >>>(.*?)// <<< END solo_genesis >>>", text, re.S)
            if helper is None:
                print("error: missing Solo Genesis helper fence", file=sys.stderr)
                return 2
            source = helper.group(1) + source
        failures = check_section(name, source)
        if failures:
            all_pass = False
            print(f"[FAIL] {name} (lines {start}-{end}):")
            for f in failures:
                print(f)
            print()
        else:
            print(f"[PASS] {name} (lines {start}-{end})")

    print()
    if all_pass:
        print("All sections pass.")
        return 0
    print("One or more sections failed. See above.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
