const SCALE = 10_000;
const MAX_GPA = 4 * SCALE;
const HALF_HUNDREDTH = 50;

// Keep grade points as integers until display so an exact 3.595 rounds to 3.60.
function units(value, decimals, max) {
  const text = String(value ?? '').trim();
  if (!text) return null;
  const parts = /^(\d+)(?:[.,](\d+))?$/.exec(text);
  if (!parts || (parts[2]?.length || 0) > decimals) return NaN;
  const number = Number(parts[1]) * 10 ** decimals + Number((parts[2] || '').padEnd(decimals, '0'));
  return Number.isSafeInteger(number) && number <= max ? number : NaN;
}

function displayedGpa(points, credits) {
  return Math.floor((points + HALF_HUNDREDTH * credits) / (100 * credits)) / 100;
}

export function projectGpa(values) {
  const fields = {
    current: units(values.current, 4, MAX_GPA),
    target: units(values.target, 2, 400),
    earned: units(values.earned, 0, 9999),
    total: units(values.total, 0, 9999),
    counted: units(values.counted, 0, 9999),
    remaining: units(values.remaining, 0, 9999),
    points: units(values.points, 4, MAX_GPA * 9999),
  };
  const {current, target, earned, total, counted, remaining, points} = fields;
  const invalid = Object.keys(fields).filter(key => Number.isNaN(fields[key]));
  if (total === 0) invalid.push('total');
  const progress = Number.isInteger(earned) && total > 0
    ? {earned, total, remaining: Math.max(0, total - earned)}
    : null;
  const past = counted ?? earned;
  const future = remaining ?? progress?.remaining ?? null;
  if (Number.isInteger(counted) && points > MAX_GPA * counted) invalid.push('points');
  if (past === 0 && current > 0 && points === null) invalid.push('current');
  if (invalid.length) return {state: 'invalid', invalid, progress};
  if (points !== null && counted === null) return {state: 'points-need-credits', progress};
  if (past === null || future === null || target === null || (past > 0 && current === null && points === null)) {
    return {state: 'waiting', progress};
  }
  if (past + future === 0) return {state: 'no-credits', progress};

  const credits = past + future;
  const targetUnits = target * 100;
  const threshold = Math.max(0, targetUnits - HALF_HUNDREDTH);
  const currentPoints = points ?? (current ?? 0) * past;
  // The display GPA can already be rounded. Using its possible range keeps
  // borderline projections from turning into definitive eligibility claims.
  const uncertainty = points === null && past > 0 ? HALF_HUNDREDTH * past : 0;
  const extra = MAX_GPA * future;
  const best = currentPoints + extra;
  const lower = Math.max(0, currentPoints - uncertainty) + extra;
  const upper = Math.min(MAX_GPA * past, currentPoints + uncertainty) + extra;
  const state = upper < threshold * credits ? 'unreachable'
    : lower < targetUnits * credits ? 'borderline' : 'reachable';

  return {
    state, progress, future, past,
    estimatedCounts: counted === null || remaining === null,
    estimatedPoints: uncertainty > 0,
    maximum: displayedGpa(best, credits),
    unroundedMaximum: best / credits / SCALE,
    required: future ? Math.max(0, Math.ceil((threshold * credits - currentPoints) / future)) / SCALE : null,
  };
}
