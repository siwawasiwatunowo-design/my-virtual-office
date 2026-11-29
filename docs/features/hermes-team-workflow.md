# Hermes team workflow for My Virtual Office

This contract connects **real Hermes child executions** to the named team. It does not create fake Hermes profiles or synthetic activity.

## Roles

| Identity | Responsibility | Delegation tag |
|---|---|---|
| Sandi | Lead Agent: plans, coordinates, integrates results | Parent/default Hermes profile; never a child role |
| Susi | Reviewer: reviews work and reports findings | `[role:reviewer]` |
| Arka | Researcher: gathers evidence and reports sources | `[role:researcher]` |
| Raka | Builder Executor: implements approved changes | `[role:builder]` |

Hermes currently exposes the parent profile separately from child subagent executions. The Office therefore identifies a child only when its native `delegate_task` goal begins with one of the exact tags above. Untagged child runs remain unassigned. It must never infer a role from a name, model, tool, or task wording.

## Required orchestration contract for Sandi

1. Receive the Discord request and restate the deliverable, acceptance checks, and constraints.
2. Choose exactly one child role for the next step. Do not start another child while one is queued or running.
3. Call Hermes native `delegate_task` with a goal beginning with the matching role tag, e.g. `[role:researcher] Find...`.
4. Wait for that child to complete. Read its result, verify it against the acceptance checks, and record the outcome.
5. Only then delegate the next child, if needed. Sandi owns integration and the final response.
6. Record each step in the project's persistent `HANDOFF.md`: request, active role, child task id, status, evidence/result, next action, and timestamp. Update it after every completion and before handing off.

## Safety boundaries

- Raka is **READ_ONLY**. The builder role label is not an authorization grant. Do not change Raka's permissions, tool policy, filesystem policy, or credentials.
- Susi and Arka must not be granted write access merely because they have named roles.
- Role tags are attribution metadata only; they do not grant permissions.
- Do not modify or restart the Hermes Gateway or its credentials as part of Office setup.
- Do not use the separate legacy dashboard on port 8090. My Virtual Office remains on port 8092.

## What the Office reports

The Hermes adapter continues to use native `subagent.list` and `subagent.*` events. Tagged tasks carry `agentKey`, `agentName`, `agentRole`, and `roleKey`; task status, tool activity, output, and transcript remain sourced from Hermes. A task without a recognized tag has no named role attribution.

## Acceptance checks

- A tagged child appears only after Hermes emits/returns that real child execution.
- Reviewer, researcher, and builder tags map to Susi, Arka, and Raka respectively.
- Untagged/unknown role tags do not produce a guessed identity.
- Two active children for the same parent session are treated as an orchestration violation; Sandi must prevent this by waiting before delegating again.
- Completion/result are captured in the project's persistent HANDOFF.md by the orchestrator.
- Raka's READ_ONLY permissions remain unchanged.
