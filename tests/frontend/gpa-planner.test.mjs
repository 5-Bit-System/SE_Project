import assert from 'node:assert/strict';
import test from 'node:test';
import { projectGpa, summarizeTranscript } from '../../app/static/gpa-planner.mjs';

const example = {current: '3,42', earned: '92', total: '132', target: '3,60'};

test('the sample has a rounded maximum of 3.60 without a definite verdict', () => {
  const result = projectGpa(example);
  assert.equal(result.state, 'borderline');
  assert.equal(result.maximum, 3.60);
  assert.equal(result.required, 3.9975);
  assert.equal(result.requiresFullScore, false);
  assert.equal(result.unroundedMaximum.toFixed(4), '3.5958');
  assert.equal(result.estimatedCounts, true);
  assert.equal(result.estimatedPoints, true);
  assert.deepEqual(result.progress, {earned: 92, total: 132, remaining: 40});
});

test('borderline projections never report a required GPA above 4.00', () => {
  const tight = projectGpa({current: '3,51', earned: '100', total: '120', target: '3,60'});
  assert.equal(tight.state, 'borderline');
  assert.equal(tight.maximum, 3.59);
  assert.equal(tight.required, 4);
  assert.equal(tight.requiresFullScore, true);

  const tight2 = projectGpa({current: '3,50', earned: '100', total: '120', target: '3,59'});
  assert.equal(tight2.state, 'borderline');
  assert.equal(tight2.required, 4);
  assert.equal(tight2.requiresFullScore, true);
});

test('reachable projections use safe required GPA accounting for rounding uncertainty', () => {
  const maintain = projectGpa({current: '3,20', earned: '100', total: '120', target: '3,20'});
  assert.equal(maintain.state, 'reachable');
  assert.equal(maintain.required, 3.225);
  assert.ok(maintain.required <= 4);

  const khmtt = projectGpa({current: '2,98', earned: '107', total: '129', target: '3,00'});
  assert.equal(khmtt.state, 'reachable');
  assert.equal(khmtt.required, 3.1216);
  assert.equal(khmtt.maximum, 3.15);

  const unreachable = projectGpa({current: '2,98', earned: '107', total: '129', target: '3,20'});
  assert.equal(unreachable.state, 'unreachable');
  assert.equal(unreachable.required, null);
  assert.equal(unreachable.maximum, 3.15);
});

test('explicit GPA credits and grade points are separate from graduation progress', () => {
  const result = projectGpa({...example, target: '3.20', counted: '80', remaining: '20', points: '272'});
  assert.equal(result.state, 'reachable');
  assert.equal(result.maximum, 3.52);
  assert.equal(result.required, 2.4);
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
  assert.equal(below.required, null);
});

test('supports new students, impossible goals and invalid credits or grade totals', () => {
  const first = projectGpa({earned: '0', total: '132', target: '3.20'});
  assert.equal(first.maximum, 4);
  assert.equal(first.state, 'reachable');
  assert.equal(first.required, 3.2);
  assert.equal(projectGpa({...example, current: '3.00'}).state, 'unreachable');
  assert.equal(projectGpa({...example, current: '4.01'}).state, 'invalid');
  assert.equal(projectGpa({...example, remaining: '1.5'}).state, 'invalid');
  assert.equal(projectGpa({...example, counted: '20', points: '80.01'}).state, 'invalid');
  assert.equal(projectGpa({...example, points: '1'}).state, 'points-need-credits');
  assert.equal(projectGpa({counted: '0', remaining: '0', target: '3.20'}).state, 'no-credits');
});

test('summarizeTranscript counts unpassed F courses and ignores cleared retakes', () => {
  const summary = summarizeTranscript([
    {code: 'MAT3533', credits: '3', letter: 'F', grade4: '0'},
    {code: 'MAT1041', credits: '4', letter: 'F', grade4: '0'},
    {code: 'MAT1041', credits: '4', letter: 'B', grade4: '3.0'},
    {code: 'PES1010', credits: '1', letter: 'Đạt', grade4: ''},
  ]);
  assert.deepEqual(summary, {failedCourses: 1, failedCredits: 3, nonGpaAttempts: 1});
});
