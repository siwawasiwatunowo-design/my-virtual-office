"""Hermes runtime guardrails for the My Virtual Office four-role workflow."""
from __future__ import annotations
import re
import threading

ROLE_MARKER = re.compile(r"\[\[HERMES_ROLE:(reviewer|researcher|builder_executor)\]\]")
TASK_MARKER = re.compile(r"\[\[HERMES_TASK:(\d{8}-[a-z0-9]+(?:-[a-z0-9]+)*-\d{3})\]\]", re.IGNORECASE)
READ_ONLY_TOOLS = frozenset({"read_file", "search_files", "web_search", "web_extract", "skill_view", "session_search"})
_LOCK = threading.RLock()
_CHILDREN = {}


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


def register(ctx):
    def on_subagent_start(child_session_id=None, child_goal=None, child_subagent_id=None, **kwargs):
        role, task_id = _markers(child_goal)
        if child_session_id:
            with _LOCK:
                _CHILDREN[str(child_session_id)] = {
                    "role": role or "unmapped", "task_id": task_id or "unlinked",
                    "child_id": str(child_subagent_id or ""),
                }

    def on_subagent_stop(parent_session_id=None, **kwargs):
        # Hermes serializes this observer on the parent thread and supplies the parent session,
        # not child_session_id. The single-child policy makes this mapping unambiguous.
        parent = str(parent_session_id or "")
        if parent:
            with _LOCK:
                for sid, child in list(_CHILDREN.items()):
                    if child.get("parent_session_id") == parent:
                        _CHILDREN.pop(sid, None)

    def on_session_end(session_id=None, **kwargs):
        if session_id:
            with _LOCK:
                _CHILDREN.pop(str(session_id), None)

    def on_pre_tool_call(tool_name=None, args=None, session_id=None, **kwargs):
        name, sid = str(tool_name or ""), str(session_id or kwargs.get("task_id") or "")
        with _LOCK:
            child = dict(_CHILDREN.get(sid, {}))
        if child:
            role = child.get("role", "unmapped")
            if name == "delegate_task":
                return {"action": "block", "message": "Nested delegation is disabled; only Sandi may dispatch a child."}
            if role == "unmapped":
                return {"action": "block", "message": "Unmapped child blocked: a valid role marker is required."}
            if role == "builder_executor" and name not in READ_ONLY_TOOLS:
                return {"action": "block", "message": f"Raka is READ_ONLY. Tool '{name or 'unknown'}' is not approved."}
            return None
        if name == "delegate_task":
            error = _spawn_goal(args)
            if error:
                return {"action": "block", "message": error}
        return None

    ctx.register_hook("subagent_start", on_subagent_start)
    ctx.register_hook("subagent_stop", on_subagent_stop)
    ctx.register_hook("on_session_end", on_session_end)
    ctx.register_hook("pre_tool_call", on_pre_tool_call)
