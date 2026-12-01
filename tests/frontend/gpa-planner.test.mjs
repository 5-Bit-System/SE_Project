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

test('a precise half-hundredth rounds up and no remaining credits never divides by zero', () => {
  const result = projectGpa({counted: '100', remaining: '0', points: '359,5', target: '3.60'});
  assert.equal(result.maximum, 3.60);
  assert.equal(result.state, 'borderline');
  assert.equal(result.required, null);
  const below = projectGpa({counted: '100', remaining: '0', points: '359.4999', target: '3.60'});
  assert.equal(below.maximum, 3.59);
  assert.equal(below.state, 'unreachable');
});

test('supports new students, impossible goals and invalid credits or grade totals', () => {
  const first = projectGpa({earned: '0', total: '132', target: '3.20'});
  assert.equal(first.maximum, 4);
  assert.equal(first.state, 'reachable');
  assert.equal(projectGpa({...example, current: '3.00'}).state, 'unreachable');
  assert.equal(projectGpa({...example, current: '4.01'}).state, 'invalid');
  assert.equal(projectGpa({...example, remaining: '1.5'}).state, 'invalid');
  assert.equal(projectGpa({...example, counted: '20', points: '80.01'}).state, 'invalid');
  assert.equal(projectGpa({...example, points: '1'}).state, 'points-need-credits');
  assert.equal(projectGpa({counted: '0', remaining: '0', target: '3.20'}).state, 'no-credits');
});
