import json
import warnings
from abc import ABC, abstractmethod
from pathlib import Path

import cv2
import numpy as np
import trimesh
from PIL import Image


def _load_preprocess_frames(directory: Path):
    pp_path = directory.parent / "preprocess.json"
    if pp_path.exists():
        try:
            return json.loads(pp_path.read_text()).get("frames")
        except Exception:
            return None
    return None


def _resolve_frame_path(directory: Path, pose_idx: int, preprocess_frames, sorted_images: list[Path]):
    if preprocess_frames and 0 <= pose_idx < len(preprocess_frames):
        candidate = directory / preprocess_frames[pose_idx]["name"]
        if candidate.exists():
            return candidate
    for ext in (".png", ".jpg", ".jpeg"):
        candidate = directory / f"{pose_idx:06d}{ext}"
        if candidate.exists():
            return candidate
    if 0 <= pose_idx < len(sorted_images):
        return sorted_images[pose_idx]
    return None


class TextureBackend(ABC):
    @abstractmethod
    def run(self, mesh, geo, sfm, k, directory, options):
        pass


class aakarTextureBackend(TextureBackend):
    def run(self, mesh, geo, sfm, k, directory, options):
        directory = Path(directory)
        xyz = mesh.vertices
        if geo["metric_state"] != "RELATIVE":
            xyz = (mesh.vertices - geo["translation"]) @ geo["rotation"] / geo["scale"]

        cam_centers = np.array([-pose[:, :3].T @ pose[:, 3] for pose in sfm["poses"].values()])
        c_min, c_max = cam_centers.min(0), cam_centers.max(0)
        m_min, m_max = xyz.min(0), xyz.max(0)

        # Sane bounds check (camera centers should be reasonably close to the scene)
        if np.any(m_max < c_min - 1000) or np.any(m_min > c_max + 1000):
            raise ValueError("Coordinate-frame mismatch detected in texture projection.")

        triangles = xyz[mesh.faces]
        centroids = triangles.mean(1)

        # Calculate face normals
        normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        normal_norm = np.linalg.norm(normal, axis=1, keepdims=True) + 1e-12
        normal /= normal_norm

        poses_int: dict = {int(key): val for key, val in sfm["poses"].items()}
        preprocess_frames = _load_preprocess_frames(directory)
        sorted_images = (
            sorted([f for f in directory.iterdir() if f.is_file() and f.suffix.lower() in {".png", ".jpg", ".jpeg"}])
            if directory.exists()
            else []
        )

        score = np.zeros(len(triangles))
        selected = np.full(len(triangles), -1, int)
        projections = {}
        loaded = {}

        for j, pose in poses_int.items():
            image_path = _resolve_frame_path(directory, int(j), preprocess_frames, sorted_images)
            if image_path is None:
                continue

            image = cv2.imread(str(image_path))
            if image is None:
                continue
            loaded[j] = image

            h, w = image.shape[:2]
            cam = xyz @ pose[:, :3].T + pose[:, 3]
            p = cam @ k.T
            uv = p[:, :2] / np.maximum(p[:, 2:3], 1e-8)
            triuv = uv[mesh.faces]

            # Base inside checks
            inside = (
                (triuv[:, :, 0] >= 1)
                & (triuv[:, :, 0] < w - 1)
                & (triuv[:, :, 1] >= 1)
                & (triuv[:, :, 1] < h - 1)
                & (cam[mesh.faces, 2] > 0)
            ).all(1)

            # Dynamic masks
            mask_path = directory.parent / "masks" / f"{image_path.name}.png"
            if mask_path.exists():
                mask = cv2.imread(str(mask_path), 0)
                if mask is not None and mask.shape[:2] == (h, w):
                    check = np.concatenate([triuv, triuv.mean(1, keepdims=True)], axis=1).astype(int)
                    inside &= (mask[np.clip(check[:, :, 1], 0, h - 1), np.clip(check[:, :, 0], 0, w - 1)] > 0).all(1)

            # Occlusion testing using Open3D RaycastingScene (very fast)
            if inside.any() and options.get("occlusion_test", False):
                try:
                    # Initialize Open3D raycaster once per mesh if not already done
                    if getattr(mesh, "_o3d_ray_scene", None) is None:
                        import open3d as o3d

                        o3d_mesh = o3d.t.geometry.TriangleMesh()
                        o3d_mesh.vertex.positions = o3d.core.Tensor(np.asarray(xyz, dtype=np.float32))
                        o3d_mesh.triangle.indices = o3d.core.Tensor(np.asarray(mesh.faces, dtype=np.uint32))
                        scene = o3d.t.geometry.RaycastingScene()
                        scene.add_triangles(o3d_mesh)
                        mesh._o3d_ray_scene = scene

                    ray_origins = (-pose[:, :3].T @ pose[:, 3]).reshape(1, 3)
                    ray_origins = np.repeat(ray_origins, np.sum(inside), axis=0)
                    ray_directions = centroids[inside] - ray_origins

                    # Construct rays tensor [origins, directions]
                    rays = np.concatenate([ray_origins, ray_directions], axis=1).astype(np.float32)
                    rays_tensor = o3d.core.Tensor(rays)

                    # Cast rays
                    ans = mesh._o3d_ray_scene.cast_rays(rays_tensor)
                    index_ray = ans["primitive_ids"].numpy()

                    visible_faces = np.where(inside)[0]

                    # It intersects the target face first
                    occluded = index_ray != visible_faces

                    # Update inside mask
                    inside[visible_faces[occluded]] = False
                except Exception as e:
                    warnings.warn(f"Occlusion testing failed: {e}")
                    pass  # Fallback to no occlusion test

            view = (-pose[:, :3].T @ pose[:, 3]) - centroids
            distance = np.linalg.norm(view, axis=1)
            angle = np.abs(np.sum(normal * view, axis=1)) / (distance + 1e-9)

            margin_x = np.minimum(triuv[:, :, 0], (w - 1) - triuv[:, :, 0]) / max(w * 0.5, 1.0)
            margin_y = np.minimum(triuv[:, :, 1], (h - 1) - triuv[:, :, 1]) / max(h * 0.5, 1.0)
            border_weight = np.clip(np.minimum(margin_x.min(axis=1), margin_y.min(axis=1)) * 4.0, 0.15, 1.0)

            # Weight by resolution, viewing angle, and interior frame margin
            weight = inside * angle * border_weight / (distance**2 + 1e-9)
            better = weight > score

            selected[better] = j
            score[better] = weight[better]
            projections[j] = uv

        n_faces = len(mesh.faces)
        grid = int(np.ceil(np.sqrt(max(1, n_faces))))
        max_atlas_size = int(options.get("max_atlas_size", 8192))
        tile = options.get("atlas_tile_size", max(4, min(32, max_atlas_size // max(1, grid))))
        atlas_size = grid * tile

        atlas = np.full((atlas_size, atlas_size, 3), 120, np.uint8)

        aa, bb = np.meshgrid(np.linspace(0, 1, tile), np.linspace(0, 1, tile))
        b = np.minimum(bb, 1 - aa)

        # Photometric exposure normalization
        if options.get("exposure_normalization", True) and len(loaded) > 0:
            means = {j: loaded[j].mean() for j in loaded}
            global_mean = np.mean(list(means.values()))
            for j in loaded:
                ratio = global_mean / (means[j] + 1e-5)
                ratio = np.clip(ratio, 0.5, 2.0)
                loaded[j] = cv2.convertScaleAbs(loaded[j], alpha=ratio, beta=0)

        # Batch-sample all faces per camera in one cv2.remap call (10x-30x faster than per-face loop)
        for j in np.unique(selected):
            if j < 0 or j not in loaded:
                continue
            face_indices = np.flatnonzero(selected == j)
            tri_all = projections[j][mesh.faces[face_indices]]  # (M, 3, 2)
            v0 = tri_all[:, 0, None, None, :]
            e1 = (tri_all[:, 1] - tri_all[:, 0])[:, None, None, :]
            e2 = (tri_all[:, 2] - tri_all[:, 0])[:, None, None, :]
            uv_all = v0 + aa[None, :, :, None] * e1 + b[None, :, :, None] * e2  # (M, tile, tile, 2)
            m_count = len(face_indices)
            sampled = cv2.remap(
                loaded[j],
                uv_all[:, :, :, 0].reshape(m_count * tile, tile).astype(np.float32),
                uv_all[:, :, :, 1].reshape(m_count * tile, tile).astype(np.float32),
                cv2.INTER_LINEAR,
            ).reshape(m_count, tile, tile, 3)
            rows, cols = np.divmod(face_indices, grid)
            for idx_m, (r_idx, c_idx) in enumerate(zip(rows, cols)):
                atlas[r_idx * tile : (r_idx + 1) * tile, c_idx * tile : (c_idx + 1) * tile] = sampled[idx_m, :, :, ::-1]

        # Fill untextured faces from mean vertex color
        untex_indices = np.flatnonzero((selected < 0) | (~np.isin(selected, list(loaded.keys()))))
        if len(untex_indices) > 0:
            vcols = np.asarray(mesh.visual.vertex_colors)
            face_cols = vcols[mesh.faces[untex_indices], :3].mean(axis=1).astype(np.uint8)
            rows, cols = np.divmod(untex_indices, grid)
            for idx_u, (r_idx, c_idx) in enumerate(zip(rows, cols)):
                atlas[r_idx * tile : (r_idx + 1) * tile, c_idx * tile : (c_idx + 1) * tile] = face_cols[idx_u]

        # Vectorized UV coordinate generation
        f_idx = np.arange(n_faces)
        rows_all, cols_all = np.divmod(f_idx, grid)
        x0 = cols_all * tile
        y0 = rows_all * tile
        coords = np.empty((n_faces * 3, 2), dtype=np.float64)
        coords[0::3, 0] = (x0 + 0.5) / atlas_size
        coords[0::3, 1] = 1.0 - (y0 + 0.5) / atlas_size
        coords[1::3, 0] = (x0 + tile - 0.5) / atlas_size
        coords[1::3, 1] = 1.0 - (y0 + 0.5) / atlas_size
        coords[2::3, 0] = (x0 + 0.5) / atlas_size
        coords[2::3, 1] = 1.0 - (y0 + tile - 0.5) / atlas_size

        result = trimesh.Trimesh(
            mesh.vertices[mesh.faces].reshape(-1, 3),
            np.arange(len(mesh.faces) * 3).reshape(-1, 3),
            vertex_normals=mesh.vertex_normals[mesh.faces].reshape(-1, 3),
            process=False,
        )

        material = trimesh.visual.material.PBRMaterial(
            baseColorTexture=Image.fromarray(atlas),
            baseColorFactor=[255, 255, 255, 255],
            metallicFactor=0.0,
            roughnessFactor=1.0,
            doubleSided=True,
        )

        result.visual = trimesh.visual.texture.TextureVisuals(uv=np.asarray(coords), material=material)
        result.metadata["textured_face_fraction"] = float(np.mean(selected >= 0))
        result.metadata["mean_viewing_angle"] = float(np.mean(score[selected >= 0]) if np.any(selected >= 0) else 0)
        result.metadata["atlas_resolution"] = f"{atlas_size}x{atlas_size}"
        result.metadata["seam_reduction_method"] = "NONE (Single-best-view hard assignment)"

        return result


def polish_texture_atlas(
    tex_np: np.ndarray,
    *,
    max_seam_pad_px: int = 6,
    neutral_rgb: tuple[int, int, int] = (132, 132, 136),
    sharpen_amount: float = 0.35,
    max_dim: int = 8192,
) -> tuple[np.ndarray, dict]:
    """Pad narrow UV chart seams cleanly without bleeding grass/sky onto unassigned walls.

    Empty texels beyond `max_seam_pad_px` (including unassigned UV=(0,0) backfaces) are
    filled with a clean neutral matte color instead of stretching neighboring lawns across
    house walls. Applies gentle unsharp masking only on real texels and caps size at `max_dim`.
    """
    from scipy.ndimage import distance_transform_edt

    arr = np.asarray(tex_np, dtype=np.uint8)
    valid_mask = np.any(arr > 8, axis=2)
    out = arr.copy()

    if np.any(valid_mask) and not np.all(valid_mask):
        dists, indices = distance_transform_edt(~valid_mask, return_distances=True, return_indices=True)
        seam_mask = (~valid_mask) & (dists <= float(max_seam_pad_px))
        far_mask = (~valid_mask) & (dists > float(max_seam_pad_px))
        out[seam_mask] = arr[indices[0][seam_mask], indices[1][seam_mask]]
        out[far_mask] = np.array(neutral_rgb, dtype=np.uint8)
    elif not np.any(valid_mask):
        out[:] = np.array(neutral_rgb, dtype=np.uint8)

    if sharpen_amount > 0.0 and np.any(valid_mask):
        blur = cv2.GaussianBlur(out, (0, 0), sigmaX=1.0, sigmaY=1.0)
        sharp = cv2.addWeighted(out, 1.0 + sharpen_amount, blur, -sharpen_amount, 0)
        out[valid_mask] = sharp[valid_mask]

    cur_max = max(out.shape[0], out.shape[1])
    if max_dim > 0 and cur_max > max_dim:
        scale = float(max_dim) / float(cur_max)
        new_w = max(1, int(round(out.shape[1] * scale)))
        new_h = max(1, int(round(out.shape[0] * scale)))
        out = np.asarray(cv2.resize(out, (new_w, new_h), interpolation=cv2.INTER_AREA), dtype=np.uint8)

    stats = {
        "valid_texel_fraction": round(float(np.mean(valid_mask)), 4),
        "max_seam_pad_px": int(max_seam_pad_px),
        "sharpen_amount": float(sharpen_amount),
        "final_resolution": f"{out.shape[1]}x{out.shape[0]}",
    }
    return out, stats


class ColmapMeshTexturerBackend(TextureBackend):
    def run(self, mesh, geo, sfm, k, directory, options):
        import subprocess

        from .colmap import get_colmap_env, resolve_colmap_executable
        from .georef import transform

        dense_ws = options.get("dense_workspace")
        colmap_mesh_sfm = mesh.metadata.get("colmap_mesh_sfm_path") if hasattr(mesh, "metadata") else None
        colmap_exe = resolve_colmap_executable()
        if not dense_ws or not colmap_mesh_sfm or not colmap_exe or not Path(colmap_mesh_sfm).exists():
            return aakarTextureBackend().run(mesh, geo, sfm, k, directory, options)

        dense_dir = Path(dense_ws)
        tex_dir = dense_dir / "textured"
        tex_dir.mkdir(parents=True, exist_ok=True)
        try:
            cmd = [
                colmap_exe,
                "mesh_texturer",
                "--workspace_path",
                str(dense_dir),
                "--input_path",
                str(colmap_mesh_sfm),
                "--output_path",
                str(tex_dir),
                "--MeshTextureMapping.min_cos_normal_angle",
                str(options.get("min_cos_normal_angle", 0.22)),
                "--MeshTextureMapping.min_visible_vertices",
                "2",
                "--MeshTextureMapping.view_selection_smoothing_iterations",
                str(options.get("view_selection_smoothing_iterations", 6)),
                "--MeshTextureMapping.apply_color_correction",
                "1",
                "--MeshTextureMapping.color_correction_regularization",
                "0.25",
                "--MeshTextureMapping.atlas_patch_padding",
                "4",
                "--MeshTextureMapping.inpaint_radius",
                "4",
            ]
            subprocess.run(cmd, check=True, capture_output=True, text=True, env=get_colmap_env())
            tex_ply = tex_dir / "mesh.ply"
            if not tex_ply.exists():
                raise FileNotFoundError("COLMAP mesh_texturer did not write mesh.ply")
            loaded = trimesh.load(str(tex_ply), process=False)
            if isinstance(loaded, trimesh.Scene) and loaded.geometry:
                loaded = next(iter(loaded.geometry.values()))
            if not hasattr(loaded.visual, "uv") or loaded.visual.uv is None or len(loaded.visual.uv) == 0:
                raise ValueError("COLMAP mesh_texturer output has no UVs")

            verts_local = transform(np.asarray(loaded.vertices, dtype=float), geo)
            loaded.vertices = verts_local

            tex_img = None
            mat = getattr(loaded.visual, "material", None)
            if mat is not None and getattr(mat, "image", None) is not None:
                tex_img = mat.image
            elif (tex_dir / "texture.png").exists():
                tex_img = Image.open(tex_dir / "texture.png")
            if tex_img is None:
                raise FileNotFoundError("COLMAP mesh_texturer texture.png missing")

            # Pad only narrow UV chart borders (prevents stretching lawns/sky onto unseen walls).
            tex_np = np.asarray(tex_img.convert("RGB"), dtype=np.uint8)
            tex_np, atlas_stats = polish_texture_atlas(
                tex_np,
                max_seam_pad_px=int(options.get("atlas_seam_pad_px", 6)),
                sharpen_amount=float(options.get("atlas_sharpen_amount", 0.35)),
                max_dim=int(options.get("atlas_max_dim", 8192)),
            )
            tex_img = Image.fromarray(tex_np, mode="RGB")

            pbr_mat = trimesh.visual.material.PBRMaterial(
                baseColorTexture=tex_img,
                baseColorFactor=[255, 255, 255, 255],
                metallicFactor=0.0,
                roughnessFactor=1.0,
                doubleSided=True,
            )
            loaded.visual = trimesh.visual.texture.TextureVisuals(uv=np.asarray(loaded.visual.uv), material=pbr_mat)
            if hasattr(mesh, "metadata"):
                for key in ("supported_face_ratio", "weak_face_ratio", "unobserved_face_ratio"):
                    if key in mesh.metadata:
                        loaded.metadata[key] = mesh.metadata[key]
            loaded.metadata["textured_face_fraction"] = 1.0
            loaded.metadata["atlas_resolution"] = f"{tex_img.width}x{tex_img.height}"
            loaded.metadata["atlas_valid_fraction"] = atlas_stats["valid_texel_fraction"]
            loaded.metadata["seam_reduction_method"] = (
                "COLMAP mesh_texturer (MRF view-selection smoothing + photometric color correction)"
            )
            return loaded
        except Exception as exc:
            warnings.warn(f"COLMAP mesh_texturer failed ({exc}); falling back to aakarTextureBackend", stacklevel=2)
            return aakarTextureBackend().run(mesh, geo, sfm, k, directory, options)


def texture_mesh(mesh, geo, sfm, k, directory, options=None):
    if options is None:
        options = {}

    backend_choice = options.get("texture_backend", "AAKAR_TEXTURE")
    if backend_choice == "COLMAP_MESH_TEXTURER":
        backend = ColmapMeshTexturerBackend()
    else:
        backend = aakarTextureBackend()

    return backend.run(mesh, geo, sfm, k, directory, options)
