import test from 'node:test';
import assert from 'node:assert/strict';
import { roleOf, taskOf } from '../app/provider-layer/server/providers/hermes/tasks.js';

test('one role marker and one canonical task marker map a Hermes child', () => {
  const goal = '[[HERMES_ROLE:researcher]][[HERMES_TASK:20261129-hermes-research-001]] Research provider events';
  assert.deepEqual(roleOf(goal), { roleId: 'researcher', taskKey: '20261129-hermes-research-001' });
  const task = taskOf({ subagent_id: 'sa-1', status: 'running', goal, tool_name: 'web_search', tool_preview: 'Checking official docs' });
  assert.equal(task.roleId, 'researcher');
  assert.equal(task.taskKey, '20261129-hermes-research-001');
  assert.equal(task.lastToolName, 'web_search');
});

test('missing or duplicate markers are never guessed', () => {
  assert.deepEqual(roleOf('just a child task'), { roleId: 'unmapped', taskKey: 'unlinked' });
  assert.deepEqual(roleOf('[[HERMES_ROLE:researcher]][[HERMES_ROLE:reviewer]][[HERMES_TASK:20261129-topic-001]]'),
    { roleId: 'unmapped', taskKey: '20261129-topic-001' });
  assert.deepEqual(roleOf('[[HERMES_ROLE:researcher]][[HERMES_TASK:20261129-topic-001]][[HERMES_TASK:20261129-topic-002]]'),
    { roleId: 'researcher', taskKey: 'unlinked' });
});
