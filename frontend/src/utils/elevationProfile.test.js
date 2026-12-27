import { describe, it, expect } from 'vitest';
import {
  buildProfileStats,
  sampleElevationAlongSegment,
  computeHorizontalArea2d,
  computeStructureHeightAndVolume,
} from './elevationProfile.js';

describe('elevationProfile & volume helpers', () => {
  it('samples elevation profile and ignores missing raycast hits', () => {
    const p1 = { x: 0, y: 0, z: 0 };
    const p2 = { x: 10, y: 0, z: 0 };
    const profile = sampleElevationAlongSegment(p1, p2, (x) => (x === 5 ? NaN : x * 0.5), 10);
    expect(profile.samples.length).toBe(10);
    expect(profile.minZ).toBeCloseTo(0, 5);
    expect(profile.maxZ).toBeCloseTo(5, 5);
    expect(profile.relief).toBeCloseTo(5, 5);
    expect(profile.totalHorizontal).toBeCloseTo(10, 5);
  });

  it('handles empty profile safely', () => {
    expect(buildProfileStats([]).samples).toEqual([]);
    expect(sampleElevationAlongSegment(null, null, () => 0).relief).toBe(0);
  });

  it('computes 2D footprint area and building height/volume accurately', () => {
    const square = [
      { x: 0, y: 0, z: 10 },
      { x: 4, y: 0, z: 10 },
      { x: 4, y: 3, z: 10 },
      { x: 0, y: 3, z: 10 },
    ];
    expect(computeHorizontalArea2d(square)).toBeCloseTo(12, 6);

    const hv = computeStructureHeightAndVolume(square, 2);
    expect(hv.valid).toBe(true);
    expect(hv.height).toBeCloseTo(8, 6);
    expect(hv.footprintArea).toBeCloseTo(12, 6);
    expect(hv.volume).toBeCloseTo(96, 6);
  });
});
