"""Compiled DSPy programs for the live agents and the prep writers: save, load, build.

A program file `compiled/<program_id>.json` holds the `dspy.Predict` state (few-shot
demos and the signature, instructions included) of each compiled module, plus metadata:

    {"program_id": "...", "created_at": "...", "dspy_version": "...",
     "modules": {"analyst": <Predict.dump_state()>, ...},
     "meta": {"trainset": [...], "metric": "...", ...}}

Modules missing from `modules` stay uncompiled. The program id is the `prompt_version`
of the LLM-call trace records. `llm.compiled_program` (live: analyst, responder,
guardian) and `prep.compiled_program` (prep tasks, Stage 9) pick the program at runtime;
null = uncompiled. A program holds modules of one side only. A loaded program keeps the
instructions it was compiled with, even if the signature in code changes later. Saved
states never carry an LM (the agents set the LM per call), so no model or account values
reach `compiled/`.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import dspy

from classpilot.agents.prep_program import DSPyPrepAgents
from classpilot.agents.prep_signatures import PREP_SIGNATURES
from classpilot.agents.program import DSPyAgents
from classpilot.agents.signatures import SIGNATURES
from classpilot.settings import PROJECT_ROOT, Settings

COMPILED_DIR = PROJECT_ROOT / "compiled"
KNOWN_MODULES = set(SIGNATURES) | set(PREP_SIGNATURES)
WRITER_TASKS = ("script_writer", "poll_writer", "explanation_writer")


class CompiledProgramError(Exception):
    """The program file is missing, malformed, or does not match its id."""


def program_path(program_id: str, directory: Path = COMPILED_DIR) -> Path:
    if not program_id or "/" in program_id or program_id.startswith("."):
        raise CompiledProgramError(f"bad program id {program_id!r}")
    return directory / f"{program_id}.json"


def save_program(
    program_id: str,
    modules: dict[str, dspy.Predict],
    meta: dict,
    directory: Path = COMPILED_DIR,
) -> Path:
    unknown = set(modules) - KNOWN_MODULES
    if unknown:
        raise CompiledProgramError(f"unknown modules {sorted(unknown)}")
    states = {}
    for task, module in modules.items():
        # Never store an LM (model names, engine settings). A copy without it also
        # avoids dump_state() failing on our custom Cortex engine (DSPy 3.4).
        module = module.deepcopy()
        module.lm = None
        states[task] = module.dump_state()
    data = {
        "program_id": program_id,
        "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dspy_version": dspy.__version__,
        "modules": states,
        "meta": meta,
    }
    path = program_path(program_id, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_program(program_id: str, directory: Path = COMPILED_DIR) -> dict:
    path = program_path(program_id, directory)
    if not path.is_file():
        raise CompiledProgramError(f"no compiled program at {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("program_id") != program_id:
        raise CompiledProgramError(f"{path} holds program {data.get('program_id')!r}")
    modules = data.get("modules") or {}
    unknown = set(modules) - KNOWN_MODULES
    if unknown:
        raise CompiledProgramError(f"{path}: unknown modules {sorted(unknown)}")
    if any(state.get("lm") for state in modules.values()):
        raise CompiledProgramError(f"{path}: a module state carries an LM")
    return data


def derive_program(
    base_id: str,
    program_id: str,
    instructions: dict[str, str],
    note: str,
    directory: Path = COMPILED_DIR,
) -> Path:
    """A copy of program `base_id` whose modules in `instructions` get new instructions
    (demos kept), saved as `program_id` (Stage 13: a Guardian rule changed in code)."""
    data = load_program(base_id, directory)
    for task, text in instructions.items():
        if task not in data["modules"]:
            raise CompiledProgramError(f"program {base_id!r} has no module {task!r}")
        data["modules"][task]["signature"]["instructions"] = text
    data["program_id"] = program_id
    data["created_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    data["meta"] = {"base_program": base_id, "note": note, "base_meta": data.get("meta")}
    path = program_path(program_id, directory)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def apply_program[A: (DSPyAgents, DSPyPrepAgents)](agents: A, data: dict) -> A:
    other = set(data["modules"]) - set(agents.modules)
    if other:
        raise CompiledProgramError(
            f"program {data['program_id']!r} has modules {sorted(other)} of the other side"
        )
    for task, state in data["modules"].items():
        # DSPy maps saved field labels by position, so a signature that gained or lost a
        # field would get the wrong labels (Stage 12: the Analyst gained `chunks`).
        expected = list(agents.modules[task].signature.fields)
        saved = state.get("signature", {}).get("fields", [])
        if len(saved) != len(expected):
            raise CompiledProgramError(
                f"program {data['program_id']!r}: {task} was compiled with {len(saved)} "
                f"fields, the signature now has {len(expected)} ({', '.join(expected)}); "
                "recompile it"
            )
        agents.modules[task].load_state(state)
    agents.prompt_version = data["program_id"]
    return agents


def live_agents(
    settings: Settings,
    lm: dspy.LM,
    directory: Path = COMPILED_DIR,
    guardian_lm: dspy.LM | None = None,
) -> DSPyAgents:
    """The live Analyst, Responder, and Guardian; compiled when `llm.compiled_program`
    names a program. `guardian_lm`, if given, runs the Guardian (its own timeout)."""
    agents = DSPyAgents(lm, task_lms={"guardian": guardian_lm} if guardian_lm else None)
    if settings.llm.compiled_program:
        apply_program(agents, load_program(settings.llm.compiled_program, directory))
    return agents


def cortex_live_agents(settings: Settings) -> DSPyAgents:
    """Live agents on Cortex: the Guardian on its own connection whose statement timeout
    is `question.guardian_timeout_seconds` (Stage 12); the graph caps it further by the
    question's deadline."""
    from classpilot.adapters.cortex_engine import make_cortex_lm

    guardian_lm = make_cortex_lm(settings, timeout_s=settings.question.guardian_timeout_seconds)
    return live_agents(settings, make_cortex_lm(settings), guardian_lm=guardian_lm)


def prep_agents(
    settings: Settings,
    lm: dspy.LM,
    directory: Path = COMPILED_DIR,
    writer_lm: dspy.LM | None = None,
    task_lms: dict[str, dspy.LM] | None = None,
) -> DSPyPrepAgents:
    """The prep generators and Guardians; compiled when `prep.compiled_program` names a
    program. `writer_lm` runs the three writers and `task_lms` other generators (the
    Segmenter and the PollPlacer, Stage 13); the Guardians always use `lm`."""
    if task_lms and any(t.endswith("guardian") for t in task_lms):
        raise ValueError("the prep Guardians keep the main prep model")
    lms = dict.fromkeys(WRITER_TASKS, writer_lm) if writer_lm else {}
    lms |= task_lms or {}
    agents = DSPyPrepAgents(lm, task_lms=lms or None)
    if settings.prep.compiled_program:
        apply_program(agents, load_program(settings.prep.compiled_program, directory))
    return agents
