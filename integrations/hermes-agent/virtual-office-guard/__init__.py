"""Hermes runtime guardrails for the My Virtual Office four-role workflow."""
from __future__ import annotations
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

ROLE_MARKER = re.compile(r"\[\[HERMES_ROLE:(reviewer|researcher|builder_executor)\]\]")
TASK_MARKER = re.compile(r"\[\[HERMES_TASK:(\d{8}-[a-z0-9]+(?:-[a-z0-9]+)*-\d{3})\]\]", re.IGNORECASE)
READ_ONLY_TOOLS = frozenset({"read_file", "search_files", "web_search", "web_extract", "skill_view", "session_search"})
_LOCK = threading.RLock()
_CHILDREN = {}
_STATE_TTL_SECONDS = 7 * 24 * 60 * 60


def _state_path():
    configured = os.environ.get("HERMES_VO_GUARD_STATE")
    return Path(configured).expanduser() if configured else Path.home() / ".hermes" / "virtual-office-guard" / "children.json"


def _refresh_children():
    path = _state_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(raw, dict):
            return False
        now = time.time()
        valid = {
            str(key): dict(value)
            for key, value in raw.items()
            if isinstance(value, dict) and now - float(value.get("started_at", now)) <= _STATE_TTL_SECONDS
        }
    except (OSError, ValueError, TypeError):
        return False
    with _LOCK:
        _CHILDREN.clear()
        _CHILDREN.update(valid)
    return True


def _save_children():
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        snapshot = {key: dict(value) for key, value in _CHILDREN.items()}
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(path.parent), delete=False) as stream:
            temp_path = stream.name
            json.dump(snapshot, stream, ensure_ascii=True)
        os.replace(temp_path, path)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def _markers(goal):
    text = str(goal or "")
    roles, tasks = ROLE_MARKER.findall(text), TASK_MARKER.findall(text)
    if len(roles) != 1 or len(tasks) != 1:
        return None, None
    return roles[0], tasks[0]


def _spawn_goal(args):
    if not isinstance(args, dict):
        return "Delegation blocked: malformed delegate_task arguments."
    if str(args.get("action") or "").strip().lower() in {"list", "steer", "stop"}:
        return None
    tasks = args.get("tasks")
    if tasks is not None:
        if not isinstance(tasks, list) or len(tasks) != 1:
            return "Single-child policy: submit exactly one child task per delegate_task call."
        goal = tasks[0].get("goal") if isinstance(tasks[0], dict) else None
    else:
        goal = args.get("goal")
    role, task_id = _markers(goal)
    if not role or not task_id:
        return ("Delegation blocked: the child goal must contain exactly one role marker "
                "[[HERMES_ROLE:reviewer|researcher|builder_executor]] and one task marker "
                "[[HERMES_TASK:YYYYMMDD-topic-001]].")
    return None


def _within_allowed_root(tool_name, args, kwargs):
    if tool_name not in {"read_file", "search_files"}:
        return True
    try:
        roots = [Path(item).expanduser().resolve() for item in os.environ.get("HERMES_VO_ALLOWED_ROOTS", "").split(os.pathsep) if item.strip()]
    except (OSError, RuntimeError, ValueError):
        return False
    if not roots:
        return False
    args = args if isinstance(args, dict) else {}
    cwd = kwargs.get("cwd")
    base = Path(str(cwd)).expanduser() if cwd else None
    candidates = [args.get(key) for key in ("path", "file_path", "filepath", "directory", "root", "workspace") if args.get(key)]
    if not candidates:
        return False
    for raw in candidates:
        try:
            path = Path(str(raw)).expanduser()
            if not path.is_absolute():
                if base is None:
                    return False
                path = (base / path).resolve()
            else:
                path = path.resolve()
            if not any(path == root or root in path.parents for root in roots):
                return False
        except (OSError, RuntimeError, ValueError):
            return False
    return True


def register(ctx):
    def on_subagent_start(child_session_id=None, child_goal=None, child_subagent_id=None, **kwargs):
        role, task_id = _markers(child_goal)
        if child_session_id or child_subagent_id:
            _refresh_children()
            row = {
                "role": role or "unmapped", "task_id": task_id or "unlinked",
                "child_id": str(child_subagent_id or ""),
                "parent_session_id": str(kwargs.get("parent_session_id") or ""),
                "started_at": time.time(),
            }
            with _LOCK:
                for key in (child_session_id, child_subagent_id):
                    if key:
                        _CHILDREN[str(key)] = row
            _save_children()

    def on_subagent_stop(parent_session_id=None, **kwargs):
        # Hermes serializes this observer on the parent thread and supplies the parent session,
        # not child_session_id. The single-child policy makes this mapping unambiguous.
        parent = str(parent_session_id or "")
        child_id = str(kwargs.get("child_subagent_id") or "")
        if parent or child_id:
            _refresh_children()
            with _LOCK:
                for sid, child in list(_CHILDREN.items()):
                    if (parent and child.get("parent_session_id") == parent) or (child_id and child.get("child_id") == child_id):
                        _CHILDREN.pop(sid, None)
            _save_children()

    def on_session_end(session_id=None, **kwargs):
        if session_id:
            _refresh_children()
            with _LOCK:
                child = _CHILDREN.pop(str(session_id), None)
                if child and child.get("child_id"):
                    _CHILDREN.pop(str(child["child_id"]), None)
            _save_children()

    def on_pre_tool_call(tool_name=None, args=None, session_id=None, **kwargs):
        name = str(tool_name or "")
        sid = str(session_id or "")
        task_id = str(kwargs.get("task_id") or "")
        parent_sid = sid or task_id
        if not _refresh_children():
            return {"action": "block", "message": "Virtual Office guard state is unavailable; tool access is blocked."}
        with _LOCK:
            child = dict(_CHILDREN.get(sid) or _CHILDREN.get(task_id) or {})
            active_child = any(row.get("parent_session_id") == parent_sid for row in _CHILDREN.values())
        if child:
            role = child.get("role", "unmapped")
            if name == "delegate_task":
                return {"action": "block", "message": "Nested delegation is disabled; only Sandi may dispatch a child."}
            if role == "unmapped":
                return {"action": "block", "message": "Unmapped child blocked: a valid role marker is required."}
            if role == "builder_executor" and name not in READ_ONLY_TOOLS:
                return {"action": "block", "message": f"Raka is READ_ONLY. Tool '{name or 'unknown'}' is not approved."}
            if role == "builder_executor" and not _within_allowed_root(name, args, kwargs):
                return {"action": "block", "message": "Raka may only read paths inside HERMES_VO_ALLOWED_ROOTS."}
            return None
        if name == "delegate_task":
            if active_child:
                return {"action": "block", "message": "Single-child policy: wait for the current child to finish before delegating again."}
            error = _spawn_goal(args)
            if error:
                return {"action": "block", "message": error}
        return None

    def on_pre_llm_call(session_id=None, **kwargs):
        sid = str(session_id or kwargs.get("task_id") or "")
        if not _refresh_children():
            return {"context": "Virtual Office guard state is unavailable. Do not delegate or attempt tool actions; report the guard-state error."}
        with _LOCK:
            child = dict(_CHILDREN.get(sid, {}))
        if not child:
            return {"context": (
                "You are Sandi, the lead coordinator for the My Virtual Office team. "
                "Delegate to exactly one child at a time and wait for its result before dispatching another. "
                "Use exactly one role marker and one unique task marker in every child goal: "
                "Choose one literal role marker: [[HERMES_ROLE:reviewer]], [[HERMES_ROLE:researcher]], "
                "or [[HERMES_ROLE:builder_executor]], then add one unique task marker "
                "[[HERMES_TASK:YYYYMMDD-topic-001]]. "
                "Susi is the independent reviewer; Arka researches and verifies sources; "
                "Raka is the read-only builder who inspects and proposes changes but never edits files. "
                "Review the child result, verify it against the task, then give the user one consolidated answer."
            )}
        role = child.get("role")
        task_id = child.get("task_id", "")
        instructions = {
            "reviewer": (
                "You are Susi, the independent reviewer. Review the assigned task against its acceptance criteria, "
                "look for omissions and regressions, and report concrete findings with evidence. Do not claim work "
                "was implemented unless you verified it."
            ),
            "researcher": (
                "You are Arka, the researcher. Gather and cross-check reliable sources, distinguish facts from "
                "inference, and return concise findings with source links. Do not modify project files."
            ),
            "builder_executor": (
                "You are Raka, the read-only builder. Inspect files and architecture, identify the exact change "
                "needed, and propose a patch or test plan. You must not write, patch, delete, commit, change "
                "permissions, run a terminal, or delegate. Read only within HERMES_VO_ALLOWED_ROOTS; use absolute paths unless the session working directory is explicitly supplied."
            ),
        }
        return {"context": f"{instructions.get(role, 'You are an unmapped child. Stop and report that your role is not configured.')} Task ID: {task_id}."}

    _refresh_children()
    _save_children()
    ctx.register_hook("subagent_start", on_subagent_start)
    ctx.register_hook("subagent_stop", on_subagent_stop)
    ctx.register_hook("on_session_end", on_session_end)
    ctx.register_hook("pre_tool_call", on_pre_tool_call)
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
