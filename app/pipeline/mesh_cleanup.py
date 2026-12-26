"""UV-welded connected-component floater pruning for textured triangle meshes."""

from __future__ import annotations

from typing import Any

import numpy as np
import trimesh


def prune_floater_components(
    mesh: trimesh.Trimesh,
    *,
    min_fraction: float = 0.015,
    min_faces: int = 500,
    min_total_faces: int = 5000,
) -> tuple[trimesh.Trimesh, dict[str, Any]]:
    """Drop tiny detached mesh scrap islands while keeping UV seams and materials intact.

    Welds vertices on a temporary geometry-only copy so UV-split texture charts on the
    same physical shell are treated as one connected component. Always keeps at least
    the largest connected component. No-op when `len(mesh.faces) < min_total_faces`.
    """
    total_faces = len(mesh.faces)
    if total_faces == 0 or total_faces < min_total_faces:
        return mesh, {
            "applied": False,
            "reason": f"Mesh has {total_faces} faces (< {min_total_faces})",
            "faces_before": total_faces,
            "faces_after": total_faces,
            "faces_removed": 0,
        }

    # Weld vertices on a copy so UV splits don't shatter connected geometry into thousands of islands.
    m_geo = trimesh.Trimesh(vertices=mesh.vertices.copy(), faces=mesh.faces.copy(), process=False)
    m_geo.merge_vertices()

    if len(m_geo.faces) == 0:
        return mesh, {
            "applied": False,
            "reason": "No valid faces after welding check",
            "faces_before": total_faces,
            "faces_after": total_faces,
            "faces_removed": 0,
        }

    adjacency = m_geo.face_adjacency
    components = trimesh.graph.connected_components(
        adjacency,
        nodes=np.arange(total_faces, dtype=np.int64),
        min_len=1,
    )
    if len(components) <= 1:
        return mesh, {
            "applied": False,
            "reason": "Single connected component",
            "faces_before": total_faces,
            "faces_after": total_faces,
            "faces_removed": 0,
            "components_before": len(components),
            "components_after": len(components),
        }

    sizes = np.array([len(comp) for comp in components], dtype=np.int64)
    largest_idx = int(np.argmax(sizes))
    keep_threshold = max(int(min_faces), int(np.floor(total_faces * min_fraction)))

    kept_components = [comp for idx, comp in enumerate(components) if idx == largest_idx or len(comp) >= keep_threshold]
    if len(kept_components) == len(components):
        return mesh, {
            "applied": False,
            "reason": "No floater components below threshold",
            "faces_before": total_faces,
            "faces_after": total_faces,
            "faces_removed": 0,
            "components_before": len(components),
            "components_after": len(components),
        }

    keep_indices = np.sort(np.concatenate(kept_components).astype(np.int64))
    submesh_result = mesh.submesh([keep_indices], append=True, repair=False)
    cleaned = submesh_result[0] if isinstance(submesh_result, list) else submesh_result

    # Preserve metadata flags (such as COLMAP provenance) across submesh slicing.
    if hasattr(mesh, "metadata") and isinstance(mesh.metadata, dict):
        cleaned.metadata.update(mesh.metadata)

    faces_after = len(cleaned.faces)
    return cleaned, {
        "applied": True,
        "faces_before": total_faces,
        "faces_after": faces_after,
        "faces_removed": total_faces - faces_after,
        "components_before": len(components),
        "components_after": len(kept_components),
        "components_removed": len(components) - len(kept_components),
        "keep_threshold_faces": keep_threshold,
    }
