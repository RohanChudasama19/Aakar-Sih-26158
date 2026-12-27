import { describe, it, expect } from 'vitest';
import { sanitizeCameraCenters, buildArcLengthTable, interpolateAlongPath } from './flightPath.js';

describe('flightPath helpers', () => {
  it('filters invalid camera centers safely', () => {
    const out = sanitizeCameraCenters([[0, 0, 1], null, [NaN, 1, 2], [3, 4], [1, 2, 3]]);
    expect(out).toEqual([[0, 0, 1], [1, 2, 3]]);
  });

  it('computes arc length and interpolates smoothly at constant speed', () => {
    const table = buildArcLengthTable([[0, 0, 0], [10, 0, 0], [10, 10, 0]]);
    expect(table.totalLength).toBeCloseTo(20, 6);

    const start = interpolateAlongPath(table, 0);
    expect(start.position).toEqual([0, 0, 0]);

    const mid = interpolateAlongPath(table, 0.5);
    expect(mid.position[0]).toBeCloseTo(10, 5);
    expect(mid.position[1]).toBeCloseTo(0, 5);

    const threeQuarter = interpolateAlongPath(table, 0.75);
    expect(threeQuarter.position[0]).toBeCloseTo(10, 5);
    expect(threeQuarter.position[1]).toBeCloseTo(5, 5);

    const end = interpolateAlongPath(table, 1);
    expect(end.position).toEqual([10, 10, 0]);
  });

  it('handles empty and single-camera trajectories without throwing', () => {
    expect(interpolateAlongPath(buildArcLengthTable([]), 0.5)).toBeNull();
    const single = interpolateAlongPath(buildArcLengthTable([[2, 3, 4]]), 0.5);
    expect(single.position).toEqual([2, 3, 4]);
  });
});
