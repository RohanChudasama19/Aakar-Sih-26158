import numpy as np

from .georef import transform


def build_mesh(points, colors, geo, sfm, k, directory, out_dir=None, options=None):
    from .surface import reconstruct_surface
    from .texture import texture_mesh

    if options is None:
        options = {}

    local = transform(points, geo)
    cameras = np.array([-p[:, :3].T @ p[:, 3] for p in sfm["poses"].values()])
    cameras = transform(cameras, geo)

    # 1. Reconstruct Surface
    surf_options = {**options, "_geo": geo}
    surface, report = reconstruct_surface(
        local, colors, cameras, max_points=options.get("max_points", 5000000), options=surf_options
    )

    # Check if surface is valid
    if len(surface.faces) == 0:
        raise ValueError("Reconstructed surface is empty.")

    # Automatic geometry gate: switch photometric-noisy Delaunay ghost sheets to clean DSM_2.5D.
    if (
        options.get("auto_dsm_fallback", True)
        and report.get("mesh_backend") == "COLMAP_DELAUNAY"
        and len(surface.faces) >= 5000
    ):
        from .dsm_surface import build_dsm_surface_mesh, measure_mesh_overlap_and_normals

        gate = measure_mesh_overlap_and_normals(surface)
        if gate["overlap_pct"] > 15.0 or gate["down_normals_pct"] > 10.0:
            prev_sfm_path = surface.metadata.get("colmap_mesh_sfm_path")
            dsm_mesh, dsm_report = build_dsm_surface_mesh(
                local,
                colors,
                grid_res=int(options.get("dsm_grid_res", 760)),
            )
            if prev_sfm_path:
                dsm_mesh.metadata["colmap_mesh_sfm_path"] = prev_sfm_path
            dsm_report["geometry_gate"] = {
                "triggered": True,
                "reason": "Delaunay exceeded overlap or inverted-normal threshold",
                "delaunay_metrics": gate,
            }
            surface, report = dsm_mesh, dsm_report
        else:
            report["geometry_gate"] = {"triggered": False, "delaunay_metrics": gate}

    mesh_raw = surface
    if out_dir is not None:
        mesh_raw.export(out_dir / "mesh_raw.ply")
        # Currently no dedicated filter pass in mesh.py, so filtered is same as raw
        mesh_raw.export(out_dir / "mesh_filtered.ply")

    # 2. Texturing
    tex_options = {**options}
    tex_options["occlusion_test"] = tex_options.get("occlusion_test", True)
    if mesh_raw.metadata.get("colmap_mesh_sfm_path") and "texture_backend" not in tex_options:
        tex_options["texture_backend"] = "COLMAP_MESH_TEXTURER"

    try:
        result = texture_mesh(mesh_raw, geo, sfm, k, directory, tex_options)
        report["textured_face_fraction"] = float(result.metadata.get("textured_face_fraction", 0.0))
        report["untextured_face_fraction"] = 1.0 - report["textured_face_fraction"]
        report["texture_status"] = "TEXTURED"
        report["occlusion_enabled"] = tex_options["occlusion_test"]
        report["exposure_normalization"] = tex_options.get("exposure_normalization", True)
        report["seam_reduction_method"] = result.metadata.get(
            "seam_reduction_method", "NONE (Single-best-view hard assignment)"
        )
        report["atlas_resolution"] = result.metadata.get("atlas_resolution", "unknown")

        if report["textured_face_fraction"] < 0.5:
            report["texture_status"] = "LOW_TEXTURE_SUPPORT"

        if options.get("prune_floaters", True):
            from .mesh_cleanup import prune_floater_components

            result, cleanup_stats = prune_floater_components(result)
            report["cleanup"] = cleanup_stats

        if out_dir is not None:
            # We save the unsimplified textured mesh for analysis
            result.export(out_dir / "mesh_analysis.ply")

    except Exception as e:
        report["texture_status"] = f"TEXTURE_FAILED: {str(e)}"
        report["textured_face_fraction"] = 0.0
        result = mesh_raw  # Fallback to untextured mesh

    # 3. Simplification for Display
    if options.get("simplify", True) and len(result.faces) > options.get("display_max_faces", 60000):
        # Simplification for display. Usually display mesh should be textured but quadric simplification breaks UVs.
        # Since GLB supports colors, we use quadric decimation on the color mesh if available, or just downsample.
        pass

    if out_dir is not None:
        result.export(out_dir / "mesh_display.ply")

    return result, report
