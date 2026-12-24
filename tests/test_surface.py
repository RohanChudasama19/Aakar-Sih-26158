import numpy as np
from scipy.spatial import cKDTree

from app.pipeline.surface import _fill_small_interior_holes, reconstruct_surface


def test_vertical_facade_preserved_in_three_dimensions():
    # An XY-projected mesher collapses this entire wall to a line.
    y, z = np.meshgrid(np.linspace(-2, 2, 65), np.linspace(0, 3, 50))
    points = np.c_[np.zeros(y.size), y.ravel(), z.ravel()]
    colors = np.full((len(points), 3), 170, np.uint8)
    mesh, report = reconstruct_surface(points, colors, np.array([[5.0, 0, 1.5]]))
    assert len(mesh.faces) > 500
    assert np.ptp(mesh.vertices[:, 1]) > 3.5
    assert np.ptp(mesh.vertices[:, 2]) > 2.5
    assert np.quantile(abs(mesh.vertices[:, 0]), 0.95) < 0.1
    assert report["largest_component_fraction"] > 0.9
    assert report["method"].startswith("3D_")


def test_fill_small_interior_holes_respects_support_and_span():
    # 3x3 grid of quads (indices 0..15) with the center quad (5,6,10,9) missing -> 4-edge interior hole.
    xs, ys = np.meshgrid(np.linspace(0, 3, 4), np.linspace(0, 3, 4))
    verts = np.c_[xs.ravel(), ys.ravel(), np.zeros(16)]
    faces = []
    for r in range(3):
        for c in range(3):
            if r == 1 and c == 1:
                continue  # leave center interior hole
            i0 = r * 4 + c
            i1 = i0 + 1
            i2 = i0 + 4
            i3 = i2 + 1
            faces.append([i0, i1, i3])
            faces.append([i0, i3, i2])
    faces_arr = np.asarray(faces, dtype=np.int32)

    # Dense support covers both outer frame and center hole -> hole is filled
    dense_xs, dense_ys = np.meshgrid(np.linspace(0, 3, 25), np.linspace(0, 3, 25))
    dense_pts = np.c_[dense_xs.ravel(), dense_ys.ravel(), np.zeros(dense_xs.size)]
    tree_supported = cKDTree(dense_pts)

    filled_verts, filled_faces = _fill_small_interior_holes(
        verts,
        faces_arr,
        verts,
        tree_supported,
        max_hole_edges=8,
        max_hole_span=1.5,
        max_cloud_dist=0.5,
    )
    assert len(filled_verts) == len(verts) + 1
    assert len(filled_faces) == len(faces_arr) + 4

    # Without dense support near the center hole, hole filling must refuse to bridge it
    sparse_pts = dense_pts[np.linalg.norm(dense_pts[:, :2] - 1.5, axis=1) > 0.65]
    tree_unsupported = cKDTree(sparse_pts)
    unfilled_verts, unfilled_faces = _fill_small_interior_holes(
        verts,
        faces_arr,
        verts,
        tree_unsupported,
        max_hole_edges=8,
        max_hole_span=1.5,
        max_cloud_dist=0.25,
    )
    assert len(unfilled_verts) == len(verts)
    assert len(unfilled_faces) == len(faces_arr)
