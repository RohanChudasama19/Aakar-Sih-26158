import numpy as np

from app.pipeline.heatmap_engine import compute_point_density, compute_surface_support


def test_surface_support_synthetic():
    # Dense cloud: a plane at z=0
    dense_pts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])

    # Mesh centroids
    # One exactly on plane, one high up, one below
    centroids = np.array([[0.5, 0.5, 0], [0, 0, 10], [1, 1, -5]])

    dists = compute_surface_support(centroids, dense_pts)

    assert dists[0] < 1.0  # close to plane
    assert dists[1] >= 9.0  # Far above
    assert dists[2] >= 4.0  # Far below


def test_empty_point_cloud():
    dists = compute_surface_support(np.array([[0, 0, 0]]), np.array([]))
    assert dists[0] == 0.0  # Handled gracefully by returning zeros

    dens = compute_point_density(np.array([[0, 0, 0]]), np.array([]), k=10)
    assert dens[0] == 0.0


def test_density():
    # Generate 100 points around origin
    np.random.seed(42)
    dense_pts = np.random.randn(100, 3) * 0.1
    centroids = np.array([[0, 0, 0], [10, 10, 10]])

    dens = compute_point_density(centroids, dense_pts, k=10)
    assert dens[0] > 0.0  # High density near origin
    assert dens[1] < dens[0]  # Lower or minimal density far away


def test_unavailable_error():
    # We will verify the API endpoints handle NOT_VERIFIED correctly, but here we just pass
    pass


def test_generate_heatmaps_aligns_metric_cloud_and_camera_visibility(tmp_path):
    import json

    import trimesh

    from app.pipeline.heatmap_engine import generate_mission_heatmaps

    jid = "test-hm"
    out = tmp_path / jid / "work" / "outputs"
    (out / "mesh").mkdir(parents=True)
    (out / "pointcloud").mkdir(parents=True)
    (out / "sparse").mkdir(parents=True)

    # Local ENU mesh at z=0 with +Z upward normal
    verts = np.array([[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0], [2.0, 2.0, 0.0]])
    faces = np.array([[0, 1, 2], [1, 3, 2]])
    trimesh.Trimesh(vertices=verts, faces=faces, process=False).export(str(out / "mesh" / "model.glb"))

    # Cloud stored in absolute UTM (+origin), should align back to z=0 when origin is subtracted
    origin = np.array([500000.0, 4600000.0, 100.0])
    gx, gy = np.meshgrid(np.linspace(0, 2, 10), np.linspace(0, 2, 10))
    cloud_local = np.column_stack([gx.ravel(), gy.ravel(), np.zeros(gx.size)])
    trimesh.points.PointCloud(cloud_local + origin).export(str(out / "pointcloud" / "cloud_metric.ply"))

    (out / "mission_report.json").write_text(
        json.dumps(
            {
                "alignment": {
                    "valid": True,
                    "metric_state": "GEOREFERENCED_METRIC",
                    "scale": 1.0,
                    "rotation": np.eye(3).tolist(),
                    "translation": [0.0, 0.0, 0.0],
                    "origin": origin.tolist(),
                }
            }
        )
    )
    (out / "sparse" / "cameras.json").write_text(json.dumps({"count": 2, "centers": [[1, 1, 10], [1, 1, 5]]}))

    res = generate_mission_heatmaps(jid, str(tmp_path))
    assert res["status"] == "success"
    assert res["coordinate_state"] == "GEOREFERENCED_METRIC"

    sup_meta = json.loads((out / "heatmaps" / "SURFACE_SUPPORT.json").read_text())
    assert sup_meta["status"] == "AVAILABLE"
    assert sup_meta["metric_units"] == "meters"
    assert sup_meta["median"] < 0.25

    vis_meta = json.loads((out / "heatmaps" / "POTENTIAL_CAMERA_VISIBILITY.json").read_text())
    assert vis_meta["status"] == "AVAILABLE"
    assert vis_meta["min"] == 2.0

    err_meta = json.loads((out / "heatmaps" / "GEOMETRIC_ERROR.json").read_text())
    assert err_meta["status"] == "NOT_VERIFIED"
