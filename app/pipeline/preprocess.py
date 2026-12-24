import json

import cv2
import numpy as np

from .profiles import FAST_QUALITY_V1

DYNAMIC_CLASSES = {0, 1, 2, 3, 5, 7, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def extract(video, out, options, gps_rows, meta, k_test, notify):
    from app.pipeline.readiness import CONFIG, compute_exposure, compute_features, evaluate_extracted

    out.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise ValueError("Cannot decode video")
    fps = cap.get(cv2.CAP_PROP_FPS)
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    source_size = [int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))]

    detector = None
    enable_dynamic_masking = options.get("dynamic_masking", options.get("semantic_pipeline", True))
    if enable_dynamic_masking and not options.get("force_heuristic", False):
        from app.pipeline.semantic_model import SemanticBackendState, SemanticPipeline

        model_path = options.get("model_path", "models/semantic/model.onnx")
        candidate_detector = SemanticPipeline(model_path)
        if candidate_detector.state == SemanticBackendState.MODEL_SEGMENTATION:
            detector = candidate_detector

    candidates = []
    frames_data = []
    rejected = 0
    masked = 0

    # 1. FAST PASS-1 SCAN (scoring + features at analysis width, no heavy PNG writes or ONNX yet)
    is_fast = options.get("profile") == "FAST_QUALITY"
    sfm_target = FAST_QUALITY_V1["sfm_budget"] if is_fast else int(options.get("max_frames", 250))
    cand_target = FAST_QUALITY_V1["candidate_budget"] if is_fast else min(500, max(180, int(sfm_target * 1.6)))

    min_gap = max(1, int(count / max(1, cand_target)))
    max_width = float(options.get("max_width", 1600))
    blur_thresh = float(options.get("blur_threshold", 40))

    last = None
    i = 0
    decoded_count = 0
    while True:
        if i % min_gap != 0:
            ok = cap.grab()
            if not ok:
                break
        else:
            ok, raw = cap.read()
            if not ok:
                break
            decoded_count += 1
            index = i

            scale = min(1.0, max_width / raw.shape[1])
            target_w = max(1, int(round(raw.shape[1] * scale)))
            analysis_w = min(target_w, int(CONFIG["sampling"]["analysis_width_px"]))
            analysis_scale = analysis_w / raw.shape[1]
            if analysis_scale < 1.0:
                img_analysis = cv2.resize(raw, None, fx=analysis_scale, fy=analysis_scale)
            else:
                img_analysis = raw
            gray_analysis = cv2.cvtColor(img_analysis, cv2.COLOR_BGR2GRAY)

            # Compute sharpness at target resolution only if blur_threshold > 0 and scale differs significantly,
            # otherwise analysis resolution is fast and consistent.
            if scale > analysis_scale and blur_thresh > 0:
                raw_target = cv2.resize(raw, None, fx=scale, fy=scale) if scale < 1.0 else raw
                sharpness = float(cv2.Laplacian(cv2.cvtColor(raw_target, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
            else:
                sharpness = float(cv2.Laplacian(gray_analysis, cv2.CV_64F).var())

            exposure = compute_exposure(gray_analysis, CONFIG["exposure"])
            kps, des, feats = compute_features(gray_analysis, CONFIG["features"])

            frames_data.append(
                {
                    "index": index,
                    "sharpness": sharpness,
                    "exposure": exposure,
                    "features": feats,
                    "_kps": kps,
                    "_des": des,
                    "_gray": gray_analysis,
                }
            )

            if sharpness < blur_thresh:
                rejected += 1
                i += 1
                continue

            motion = 100.0
            if last is not None:
                pts = cv2.goodFeaturesToTrack(last, 300, 0.01, 8)
                if pts is not None and len(pts) >= 12:
                    nxt, st, _ = cv2.calcOpticalFlowPyrLK(last, gray_analysis, pts, None)
                    good = st.ravel().astype(bool)
                    if good.sum() > 10:
                        motion = float(np.median(np.linalg.norm(nxt[good] - pts[good], axis=2)))

            name = f"{index:06d}.png"
            candidates.append(
                {
                    "name": name,
                    "frame": index,
                    "time_sec": index / fps,
                    "sharpness": sharpness,
                    "motion_px": motion,
                    "masked_fraction": 0.0,
                    "data_idx": len(frames_data) - 1,
                }
            )
            last = gray_analysis
            if len(candidates) % 25 == 0:
                notify(min(6.0, 6.0 * index / max(1, count)), f"Scanned {len(candidates)} candidate keyframes")
        i += 1

    cap.release()

    ready_report = evaluate_extracted(frames_data, gps_rows, meta, k_test)
    if ready_report["status"] == "NOT_READY" and not is_fast:
        return ready_report, None

    # 2. ADAPTIVE SFM SELECTION
    if len(candidates) <= sfm_target:
        selected = candidates
    else:
        edges = ready_report.get("_edges", [])
        selected_indices = {0, len(candidates) - 1}
        remaining = candidates[1:-1]
        step = len(remaining) / max(1, (sfm_target - 2))
        for j in range(sfm_target - 2):
            idx_start = int(j * step)
            idx_end = int((j + 1) * step)
            chunk = remaining[idx_start:idx_end]
            if chunk:
                best = max(chunk, key=lambda x: x["sharpness"] * min(1.0, max(0.1, x["motion_px"]) / 20.0))
                selected_indices.add(candidates.index(best))

        if edges:
            adj = set()
            for e in edges:
                if e["geom"]["inliers"] >= 15:
                    adj.add((e["from"], e["to"]))
                    adj.add((e["to"], e["from"]))

            sorted_idx = sorted(selected_indices)
            for k in range(len(sorted_idx) - 1):
                curr, nxt = sorted_idx[k], sorted_idx[k + 1]
                if nxt - curr > (len(candidates) / sfm_target) * 1.5 or (curr, nxt) not in adj:
                    selected_indices.add((curr + nxt) // 2)
        else:
            sorted_idx = sorted(selected_indices)
            for k in range(len(sorted_idx) - 1):
                curr, nxt = sorted_idx[k], sorted_idx[k + 1]
                if nxt - curr > (len(candidates) / sfm_target) * 1.5:
                    selected_indices.add((curr + nxt) // 2)

        selected = [candidates[idx] for idx in sorted(selected_indices)]

    # 3. PASS-2 KEYFRAME EXPORT + DYNAMIC MASKING (only on selected keyframes)
    original_dir = out.parent / "originals"
    original_dir.mkdir(exist_ok=True)
    mask_dir = out.parent / "masks"
    mask_dir.mkdir(exist_ok=True)
    sem_cache_dir = out.parent / "semantic_cache"
    sem_cache_dir.mkdir(exist_ok=True)

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    png_params = [cv2.IMWRITE_PNG_COMPRESSION, 1]
    selected_map = {f["frame"]: f for f in selected}
    max_selected_idx = max(selected_map.keys()) if selected_map else -1

    if selected_map:
        from concurrent.futures import ThreadPoolExecutor

        cap2 = cv2.VideoCapture(str(video))
        if not cap2.isOpened():
            raise ValueError("Cannot decode video for keyframe export")
        idx2 = 0
        exported = 0
        io_pool = ThreadPoolExecutor(max_workers=4)
        io_futures = []
        while idx2 <= max_selected_idx:
            if idx2 not in selected_map:
                if not cap2.grab():
                    break
            else:
                ok, raw = cap2.read()
                if not ok:
                    break
                f_meta = selected_map[idx2]
                scale = min(1.0, max_width / raw.shape[1])
                if scale < 1.0:
                    raw = cv2.resize(raw, None, fx=scale, fy=scale)
                name = f_meta["name"]

                mask = None
                sem_payload = None
                if detector is not None:
                    h_raw, w_raw = raw.shape[:2]
                    infer_scale = min(1.0, 640.0 / max(h_raw, w_raw))
                    small_bgr = (
                        cv2.resize(raw, None, fx=infer_scale, fy=infer_scale, interpolation=cv2.INTER_AREA)
                        if infer_scale < 1.0
                        else raw
                    )
                    rgb = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2RGB)
                    cls_mask, conf_map, dyn_mask = detector.infer_image(rgb)
                    sem_payload = (cls_mask.astype(np.uint8), conf_map.astype(np.float16))
                    if np.any(dyn_mask):
                        if dyn_mask.shape[:2] != (h_raw, w_raw):
                            dyn_mask = cv2.resize(
                                dyn_mask.astype(np.uint8), (w_raw, h_raw), interpolation=cv2.INTER_NEAREST
                            ).astype(bool)
                        mask = np.full(raw.shape[:2], 255, np.uint8)
                        mask[dyn_mask] = 0
                        masked += 1
                        f_meta["masked_fraction"] = float(np.mean(mask == 0))

                def _write_frame_bundle(raw_img, fname, dyn_mask_arr, sem_data):
                    cv2.imwrite(str(original_dir / fname), raw_img, png_params)
                    lab_img = cv2.cvtColor(raw_img, cv2.COLOR_BGR2LAB)
                    lab_img[:, :, 0] = clahe.apply(lab_img[:, :, 0])
                    norm_img = cv2.cvtColor(lab_img, cv2.COLOR_LAB2BGR)
                    if dyn_mask_arr is not None:
                        norm_img[dyn_mask_arr == 0] = 0
                    if detector is not None:
                        full_mask = (
                            dyn_mask_arr if dyn_mask_arr is not None else np.full(raw_img.shape[:2], 255, np.uint8)
                        )
                        cv2.imwrite(str(mask_dir / (fname + ".png")), full_mask, png_params)
                    if sem_data is not None:
                        np.savez_compressed(sem_cache_dir / f"{fname}.npz", cls=sem_data[0], conf=sem_data[1])
                    cv2.imwrite(str(out / fname), norm_img, png_params)

                io_futures.append(io_pool.submit(_write_frame_bundle, raw, name, mask, sem_payload))
                exported += 1
                if exported % 20 == 0 or exported == len(selected_map):
                    notify(
                        6.0 + 4.0 * exported / max(1, len(selected_map)),
                        f"Prepared {exported}/{len(selected_map)} keyframes",
                    )
            idx2 += 1
        for fut in io_futures:
            fut.result()
        io_pool.shutdown(wait=True)
        cap2.release()

    result = {
        "frames": selected,
        "candidate_count": len(candidates),
        "source_resolution": source_size,
        "input_frames": count,
        "decoded_frames": decoded_count,
        "fps": fps,
        "duration_sec": count / fps,
        "blur_rejections": rejected,
        "masked_detections": masked,
        "dynamic_masking": detector is not None,
        "truncated": False,
        "width": source_size[0],
        "height": source_size[1],
    }
    (out.parent / "preprocess.json").write_text(json.dumps(result, indent=2))
    return ready_report, result
