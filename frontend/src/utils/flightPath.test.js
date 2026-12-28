import { describe, it, expect } from 'vitest';
import {
  sanitizeCameraCenters,
  buildArcLengthTable,
  interpolateAlongPath,
  computeFlightStats,
  headingToCardinal,
} from './flightPath.js';

describe('flightPath helpers', () => {
  it('filters invalid camera centers safely', () => {
    const out = sanitizeCameraCenters([[0, 0, 1], null, [NaN, 1, 2], [3, 4], [1, 2, 3]]);
    expect(out).toEqual([[0, 0, 1], [1, 2, 3]]);
  });

  it('computes arc length, position, heading, and pitch at constant speed', () => {
    const table = buildArcLengthTable([[0, 0, 0], [10, 0, 0], [10, 10, 0]]);
    expect(table.totalLength).toBeCloseTo(20, 6);

    const start = interpolateAlongPath(table, 0);
    expect(start.position).toEqual([0, 0, 0]);
    expect(start.headingDeg).toBeCloseTo(90, 4); // +X = East
    expect(start.pitchDeg).toBeCloseTo(0, 4);
    expect(start.cameraIndex).toBe(1);

    const mid = interpolateAlongPath(table, 0.5);
    expect(mid.position[0]).toBeCloseTo(10, 5);
    expect(mid.position[1]).toBeCloseTo(0, 5);
    expect(mid.traveledLength).toBeCloseTo(10, 5);

    const threeQuarter = interpolateAlongPath(table, 0.75);
    expect(threeQuarter.position[0]).toBeCloseTo(10, 5);
    expect(threeQuarter.position[1]).toBeCloseTo(5, 5);
    expect(threeQuarter.headingDeg).toBeCloseTo(0, 4); // +Y = North

    const end = interpolateAlongPath(table, 1);
    expect(end.position).toEqual([10, 10, 0]);
    expect(end.cameraIndex).toBe(3);
  });

  it('handles empty and single-camera trajectories without throwing', () => {
    expect(interpolateAlongPath(buildArcLengthTable([]), 0.5)).toBeNull();
    const single = interpolateAlongPath(buildArcLengthTable([[2, 3, 4]]), 0.5);
    expect(single.position).toEqual([2, 3, 4]);
    expect(single.headingDeg).toBe(0);
  });

  it('computes mission flight stats and cardinal headings', () => {
    const table = buildArcLengthTable([[0, 0, 10], [0, 10, 12], [10, 10, 14]]);
    const stats = computeFlightStats(table, 8);
    expect(stats.cameraCount).toBe(3);
    expect(stats.totalLength).toBeCloseTo(Math.hypot(10, 2) + Math.hypot(10, 2), 5);
    expect(stats.minZ).toBeCloseTo(10, 5);
    expect(stats.maxZ).toBeCloseTo(14, 5);
    expect(stats.altitudeSpan).toBeCloseTo(4, 5);
    expect(stats.elevationSamples.length).toBe(3);
    expect(headingToCardinal(0)).toBe('N');
    expect(headingToCardinal(90)).toBe('E');
    expect(headingToCardinal(225)).toBe('SW');
  });
});
