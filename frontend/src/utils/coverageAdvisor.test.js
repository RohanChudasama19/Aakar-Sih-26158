import { describe, it, expect } from 'vitest';
import { computeAzimuthCoverage } from './coverageAdvisor.js';

describe('computeAzimuthCoverage', () => {
  it('identifies the least observed sector honestly from camera centers', () => {
    // 6 cameras on East (+X), 2 on North (+Y), 2 on South (-Y), 0 on West (-X)
    const centers = [
      [10, 0, 5], [10, 1, 5], [10, -1, 5], [11, 0, 5], [11, 2, 5], [11, -2, 5],
      [0, 12, 5], [1, 12, 5],
      [0, -12, 5], [1, -12, 5],
    ];
    const out = computeAzimuthCoverage(centers);
    expect(out.available).toBe(true);
    expect(out.cameraCount).toBe(10);
    expect(out.weakest.id).toBe('W');
    expect(out.recommendation).toContain('West side');
  });

  it('handles insufficient camera data gracefully', () => {
    const out = computeAzimuthCoverage([]);
    expect(out.available).toBe(false);
    expect(out.weakest).toBeNull();
  });
});
