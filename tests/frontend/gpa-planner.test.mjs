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

test('explicit GPA credits and grade points are separate from graduation progress', () => {
  const result = projectGpa({...example, target: '3.20', counted: '80', remaining: '20', points: '272'});
  assert.equal(result.state, 'reachable');
  assert.equal(result.maximum, 3.52);
  assert.equal(result.required, 2.375);
  assert.equal(result.estimatedCounts, false);
  assert.equal(result.estimatedPoints, false);
  assert.equal(result.progress.remaining, 40);
});
