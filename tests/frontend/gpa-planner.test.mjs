import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  DEFAULT_THESIS_MIN_GPA4,
  buildGpaLedger,
  parseThesisThreshold,
  projectGpa,
  solveImprovement,
  summarizeTranscript,
  whatIf,
} from '../../app/static/gpa-planner.mjs';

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

const fixture = JSON.parse(
  readFileSync(new URL('../fixtures/gpa_solver_cases.json', import.meta.url), 'utf8'),
);

test('gpa_solver_cases.json contains all 13 parity cases', () => {
  assert.equal(fixture.cases.length, 13);
});

for (const tc of fixture.cases) {
  test(`fixture parity: ${tc.id}`, () => {
    if (tc.expect_error) {
      assert.throws(
        () => whatIf(tc.attempts, {
          target: tc.target,
          assumptions: tc.assumptions,
          futureCredits: tc.future_credits,
        }),
        {message: tc.expect_error},
      );
      return;
    }
    const result = tc.assumptions
      ? whatIf(tc.attempts, {
        target: tc.target,
        assumptions: tc.assumptions,
        futureCredits: tc.future_credits,
      })
      : solveImprovement(
        buildGpaLedger(tc.attempts, {futureCredits: tc.future_credits}),
        tc.target,
      );
    assert.equal(result.state, tc.expect.state);
    assert.equal(result.requiredLevel, tc.expect.required_level);
    assert.equal(result.currentGpa4, tc.expect.current_gpa4);
    assert.equal(result.maxGpa4, tc.expect.max_gpa4);
    assert.equal(result.countedCredits, tc.expect.counted_credits);
    assert.deepEqual(
      result.items.map(item => ({
        code: item.code,
        min_letter: item.minLetter,
        impact: item.impact,
      })),
      tc.expect.items,
    );
  });
}

test('integer GPA targets (2, 3, 4) are not confused with hundredths and invalid targets throw', () => {
  const ledger = buildGpaLedger([
    {code: 'MAT101', name: 'Giai tich', credits: 3, letter: 'D', grade4: 1.0},
    {code: 'MAT102', name: 'Dai so', credits: 3, letter: 'C', grade4: 2.0},
  ], {futureCredits: 3});
  const at3 = solveImprovement(ledger, 3);
  assert.equal(at3.target, 3.0);
  assert.equal(at3.state, 'needs_improvement');
  assert.equal(solveImprovement(ledger, '3.00').state, 'needs_improvement');
  assert.equal(solveImprovement(ledger, 4).state, 'unreachable');
  for (const bad of [0, -1, 4.5, Number.NaN, Number.POSITIVE_INFINITY]) {
    assert.throws(() => solveImprovement(ledger, bad), {message: 'target_invalid'});
  }
});

test('buildGpaLedger prefers repaired displayNames by row_key over mojibake raw names', () => {
  const attempts = [
    {row_key: 'rk-1', code: 'MAT1202', name: 'Láº­p trÃ¬nh hÆ°á»›ng Ä‘á»‘i tÆ°á»£ng', credits: 3, letter: 'D', grade4: '1.0'},
  ];
  const displayNames = {'rk-1': 'Lập trình hướng đối tượng'};
  const ledger = buildGpaLedger(attempts, {futureCredits: 3, displayNames});
  assert.equal(ledger.improvable[0].name, 'Lập trình hướng đối tượng');
});

test('parseThesisThreshold defaults to 2.70 and validates custom bounds', () => {
  assert.equal(DEFAULT_THESIS_MIN_GPA4, 2.7);
  assert.deepEqual(parseThesisThreshold(''), {
    units: 27_000,
    value: 2.7,
    valid: true,
    isDefault: true,
  });
  assert.deepEqual(parseThesisThreshold('2,70'), {
    units: 27_000,
    value: 2.7,
    valid: true,
    isDefault: true,
  });
  assert.deepEqual(parseThesisThreshold('3.00'), {
    units: 30_000,
    value: 3.0,
    valid: true,
    isDefault: false,
  });
  assert.deepEqual(parseThesisThreshold('4.00'), {
    units: 40_000,
    value: 4.0,
    valid: true,
    isDefault: false,
  });
  for (const invalid of ['0', '4.5', 'abc']) {
    assert.deepEqual(parseThesisThreshold(invalid), {
      units: 27_000,
      value: 2.7,
      valid: false,
      isDefault: true,
    });
  }
});
