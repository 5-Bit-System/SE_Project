import assert from 'node:assert/strict';
import test from 'node:test';
import { projectGpa } from '../../app/static/gpa-planner.mjs';

const example = {current: '3,42', earned: '92', total: '132', target: '3,60'};

test('the sample has a rounded maximum of 3.60 without a definite verdict', () => {
  const result = projectGpa(example);
  assert.equal(result.state, 'borderline');
  assert.equal(result.maximum, 3.60);
  assert.equal(result.required, 3.9975);
  assert.equal(result.unroundedMaximum.toFixed(4), '3.5958');
  assert.equal(result.estimatedCounts, true);
  assert.equal(result.estimatedPoints, true);
  assert.deepEqual(result.progress, {earned: 92, total: 132, remaining: 40});
});
