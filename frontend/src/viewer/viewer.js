/**
 * viewer.js — AAKAR Multi-Mode 3D Viewer
 *
 * Supports 6 representation modes:
 *   sparse       — Sparse SfM point cloud (PLY)
 *   dense        — Dense filtered point cloud (PLY, display artifact)
 *   mesh         — Geometry-only mesh (GLB, neutral material)
 *   textured     — Textured mesh (GLB, original materials)
 *   semantic     — Semantic colored mesh (PLY, class palette)
 *   confidence   — Surface support mesh (PLY, support palette)
 *
 * Mode switching:
 *   - Loads existing artifacts only; no reconstruction triggered
 *   - Disposes GPU resources before loading next representation
 *   - Falls back through textured → mesh → dense → sparse
 *
 * Architecture:
 *   createViewer(container, jid, representations, metric, options)
 *   → { loadMode, setMode, clear, dispose, resetView }
 */

import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CameraController } from './CameraController.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { PLYLoader } from 'three/addons/loaders/PLYLoader.js';
import { computeMeasurement, formatMeasureSummary, formatSegmentBadge } from '../utils/measurements.js';
import { buildArcLengthTable, interpolateAlongPath } from '../utils/flightPath.js';
import { sampleElevationAlongSegment } from '../utils/elevationProfile.js';

// ── Semantic class palette (mirrors semantic.py SEMANTIC_PALETTE) ──
const SEMANTIC_PALETTE = {
  0: { name: 'UNKNOWN',        color: '#808080' },
  1: { name: 'GROUND',         color: '#8B4513' },
  2: { name: 'ROAD',           color: '#323232' },
  3: { name: 'BUILDING',       color: '#C83232' },
  4: { name: 'VEGETATION',     color: '#228B22' },
  5: { name: 'WATER',          color: '#0000FF' },
  6: { name: 'INFRASTRUCTURE', color: '#FFA500' },
  7: { name: 'OBSTACLE',       color: '#FFFF00' },
};

// ── Confidence/support palette ──
const CONFIDENCE_PALETTE = {
  SUPPORTED:   { color: '#22C55E', label: 'Supported'   },
  WEAK:        { color: '#EAB308', label: 'Weak'        },
  UNOBSERVED:  { color: '#EF4444', label: 'Unobserved'  },
};

// ── API helpers ──
let _token = '';
export function setViewerToken(t) { _token = t; }
async function fetchBuf(url) {
  const r = await fetch(url, _token ? { headers: { Authorization: `Bearer ${_token}` } } : {});
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${r.url}`);
  return r.arrayBuffer();
}
async function fetchJSON(url) {
  const r = await fetch(url, _token ? { headers: { Authorization: `Bearer ${_token}` } } : {});
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${r.url}`);
  return r.json();
}


/**
 * Create and return a multi-mode 3D viewer.
 *
 * @param {HTMLElement} container  — The viewer container element
 * @param {string}      jid        — Job ID (for API calls)
 * @param {object}      reps       — representations descriptor from /api/jobs/{jid}/representations
 * @param {boolean}     metric     — true if metric coordinates available
 * @param {object}      options    — { measureLabel: HTMLElement }
 */
export async function createViewer(container, jid, reps, metric, options = {}) {
  // ── Three.js setup ──
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.setSize(container.clientWidth, container.clientHeight);
  container.append(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#121b17');

  const camera = new THREE.PerspectiveCamera(45, container.clientWidth / container.clientHeight, 0.001, 100000);
  camera.up.set(0, 0, 1);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  const camController = new CameraController(camera, renderer.domElement, controls, () => currentRepObject ? [currentRepObject] : [], msg => { measureLabel.textContent = msg; });
  // Expose virtual joystick
  window.setViewerJoystick = (f, r, u) => camController.setJoystick(f, r, u);
  window.setViewerSpeed = (s) => camController.setSpeed(s);

  // Lights (needed for mesh/textured modes)
  scene.add(new THREE.HemisphereLight(0xffffff, 0x627361, 2.4));
  const dirLight = new THREE.DirectionalLight(0xffffff, 2);
  dirLight.position.set(20, -20, 50);
  scene.add(dirLight);

  // Measurement annotations
  const annotations = new THREE.Group();
  scene.add(annotations);
  const ray = new THREE.Raycaster();
  const mouse = new THREE.Vector2();
  let measureMode = 'orbit', measurePoints = [], measureFaces = [], measureMeshes = [];
  const onMeasureUpdate = options.onMeasureUpdate || (() => {});
  const measureLabel = options.measureLabel || { textContent: '' };
  
  // ── State ──
  let currentRepObject = null;   // current scene object (Points or Group/Mesh)
  let currentMode = null;
  let disposed = false;
  let cameraSize = 10;           // used for marker scaling
  let flightGroup = null;
  let flightTable = null;
  let flightMarker = null;
  let flightVisible = false;
  let flightPlaying = false;
  let flightProgress = 0;
  let lastFrameTime = performance.now();
  const FLIGHT_DURATION_SEC = 10.0;

  // ── Overlay elements ──
  const loadingEl = _createOverlay(container, 'viewer-loading', '');
  const legendEl  = _createOverlay(container, 'viewer-legend', '');
  legendEl.style.cssText += 'bottom:8px;right:8px;top:auto;left:auto;max-width:180px;';
  loadingEl.style.display = 'none';
  legendEl.style.display  = 'none';

  // Grid placeholder (updated per representation)
  let gridHelper = null;

  // ── Resize observer ──
  let _resizeRaf = 0;
  const resizeObs = new ResizeObserver(() => {
    if (disposed) return;
    cancelAnimationFrame(_resizeRaf);
    _resizeRaf = requestAnimationFrame(() => {
      if (disposed || !container.clientWidth || !container.clientHeight) return;
      renderer.setSize(container.clientWidth, container.clientHeight);
      camera.aspect = container.clientWidth / container.clientHeight;
      camera.updateProjectionMatrix();
      if (currentRepObject) {
        const cw = Math.max(1, renderer.domElement.width);
        currentRepObject.traverse(o => {
          if (o.isMesh && o.material?.userData?.canvasWidth) {
            o.material.userData.canvasWidth.value = cw;
          }
        });
      }
    });
  });
  resizeObs.observe(container);

  // ── Measurement event listeners ──
  renderer.domElement.addEventListener('pointerdown', e => { _measureStart = [e.clientX, e.clientY]; });
  let _measureStart = null;

  renderer.domElement.addEventListener('pointermove', e => {
      if (measureMode === 'surface_area' && _measureStart && e.buttons === 1) {
          const rect = renderer.domElement.getBoundingClientRect();
          mouse.set((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1);
          ray.setFromCamera(mouse, camera);
          const targets = currentRepObject ? [currentRepObject] : [];
          const hit = ray.intersectObjects(targets, true)[0];
          if (hit && hit.face && hit.object && hit.object.geometry && hit.object.geometry.attributes.position) {
              const pos = hit.object.geometry.attributes.position;
              const a = new THREE.Vector3().fromBufferAttribute(pos, hit.face.a).applyMatrix4(hit.object.matrixWorld);
              const b = new THREE.Vector3().fromBufferAttribute(pos, hit.face.b).applyMatrix4(hit.object.matrixWorld);
              const c = new THREE.Vector3().fromBufferAttribute(pos, hit.face.c).applyMatrix4(hit.object.matrixWorld);
              
              const centroid = new THREE.Vector3().addVectors(a, b).add(c).divideScalar(3);
              const exists = measureFaces.some(f => {
                  const fc = new THREE.Vector3().addVectors(f[0], f[1]).add(f[2]).divideScalar(3);
                  return fc.distanceTo(centroid) < 1e-5;
              });
              if (!exists) {
                  measureFaces.push([a, b, c]);
                  _drawMeasure();
              }
          }
      }
  });

  renderer.domElement.addEventListener('pointerup', e => {
    if (!_measureStart || Math.hypot(e.clientX - _measureStart[0], e.clientY - _measureStart[1]) > 5 || e.button !== 0) return;
    const rect = renderer.domElement.getBoundingClientRect();
    mouse.set((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1);
    ray.setFromCamera(mouse, camera);
    ray.params.Points.threshold = Math.max(0.05, cameraSize * 0.015);
    const targets = currentRepObject ? [currentRepObject] : [];
    const hit = ray.intersectObjects(targets, true)[0];
    if (!hit) return;
    if (options.onCanvasClick) {
      options.onCanvasClick(hit);
    }
    if (measureMode === 'orbit' || measureMode === 'surface_area') return;
    if (measureMode === 'angle' && measurePoints.length >= 3) {
      measurePoints = [];
    }
    if (measureMode === 'profile' && measurePoints.length >= 2) {
      measurePoints = [];
    }
    measurePoints.push(hit.point.clone());
    _drawMeasure();
  });

  // Animation loop
  renderer.setAnimationLoop(() => {
    const now = performance.now();
    const dt = Math.min(0.1, Math.max(0, (now - lastFrameTime) / 1000));
    lastFrameTime = now;
    if (flightVisible && flightPlaying && flightTable && flightMarker) {
      flightProgress = (flightProgress + dt / FLIGHT_DURATION_SEC) % 1.0;
      const sample = interpolateAlongPath(flightTable, flightProgress);
      if (sample) flightMarker.position.set(sample.position[0], sample.position[1], sample.position[2]);
    }
    camController.update();
    renderer.render(scene, camera);
  });

  // ── Internal helpers ──

  function _createOverlay(parent, cls, html) {
    const el = document.createElement('div');
    el.className = cls;
    el.innerHTML = html;
    parent.style.position = 'relative';
    el.style.cssText = 'position:absolute;top:8px;left:8px;z-index:10;pointer-events:none;';
    parent.append(el);
    return el;
  }

  function setLoading(msg) {
    loadingEl.innerHTML = `<div class="viewer-loading-inner">${msg}</div>`;
    loadingEl.style.display = 'block';
  }
  function clearLoading() { loadingEl.style.display = 'none'; }

  function setLegend(html) {
    legendEl.innerHTML = html;
    legendEl.style.display = html ? 'block' : 'none';
  }
  function clearLegend() { legendEl.style.display = 'none'; legendEl.innerHTML = ''; }

  function disposeCurrentRepresentation() {
    if (currentRepObject) {
      scene.remove(currentRepObject);
      console.log("Traversing currentRepObject:", currentRepObject);
      currentRepObject.traverse(o => {
          console.log("Child:", o.type, o.isMesh, !!o.geometry, !!o.material);
        o.geometry?.dispose();
        if (o.material) {
          for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
            m.map?.dispose();
            m.dispose();
          }
        }
      });
      currentRepObject = null;
    }
    if (gridHelper) { scene.remove(gridHelper); gridHelper = null; }
    clearLegend();
    _clearMeasure();
  }

  function fitCamera(object) {
    const box = new THREE.Box3().setFromObject(object);
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3()).length();
    cameraSize = size;
    controls.target.copy(center);
    camera.position.copy(center).add(new THREE.Vector3(size * 0.48, -size * 0.58, size * 0.5));
    camera.near = Math.max(size / 10000, 0.001);
    camera.far  = Math.max(size * 100, 100);
    camera.updateProjectionMatrix();
    controls.update();

    // Grid
    gridHelper = new THREE.GridHelper(size * 1.5, 20, 0x44603f, 0x263c2d);
    gridHelper.rotation.x = Math.PI / 2;
    gridHelper.position.set(center.x, center.y, box.min.z - size * 0.015);
    scene.add(gridHelper);
  }

  // ── PLY loader ──
  async function _loadPLY(url, label, options = {}) {
    setLoading(`Loading ${label}…`);
    const buf = await fetchBuf(url);
    const loader = new PLYLoader();
    const geometry = loader.parse(buf);
    // WebGL does not support Float64Array attributes (e.g. PLY `property double s/t`)
    for (const [attrName, attr] of Object.entries(geometry.attributes)) {
      if (attr?.array instanceof Float64Array) {
        geometry.setAttribute(
          attrName,
          new THREE.BufferAttribute(new Float32Array(attr.array), attr.itemSize, attr.normalized)
        );
      }
    }
    geometry.computeBoundingBox();
    
    // Check if geometry has normals; compute if missing and we are rendering a mesh
    if (options.asMesh && !geometry.hasAttribute('normal')) {
      geometry.computeVertexNormals();
    }

    const hasCols = geometry.hasAttribute('color');
    let object, mat;

    if (options.asMesh) {
      // Determine if it actually contains face geometry
      // PLYLoader un-indexes geometry when face colors are present, so we check if position count > 0.
      // If the original PLY lacked faces entirely, three.js might just give us vertices.
      // However, we expect a mesh.
      mat = new THREE.MeshStandardMaterial({
        vertexColors: hasCols,
        color: hasCols ? 0xffffff : 0x9cac9c,
        roughness: 0.85,
        side: THREE.DoubleSide,
        flatShading: true,
      });
      object = new THREE.Mesh(geometry, mat);
    } else {
      const boxSize = geometry.boundingBox
        ? geometry.boundingBox.getSize(new THREE.Vector3()).length()
        : 10;
      const ptSize = Math.max(0.008, Math.min(0.12, boxSize * 0.0008));
      mat = new THREE.PointsMaterial({
        size: ptSize,
        vertexColors: hasCols,
        color: hasCols ? 0xffffff : 0x88ccaa,
        sizeAttenuation: true,
      });
      object = new THREE.Points(geometry, mat);
    }

    clearLoading();
    return { object, mat };
  }

  // ── GLB mesh loader ──
  async function _loadGLB(url) {
    setLoading('Loading mesh…');
    const buf = await fetchBuf(url);
    const gltf = await new GLTFLoader().parseAsync(buf, '');
    clearLoading();
    return gltf.scene;
  }

  // ── Representation loaders ──

  async function loadSparse(repsData) {
    if (!repsData.sparse?.available) throw new Error('Sparse cloud not available');
    const { object, mat } = await _loadPLY(repsData.sparse.url, 'Sparse Point Cloud', { asMesh: false });
    scene.add(object);
    currentRepObject = object; window.__viewer_debug_obj = object;
    fitCamera(object);
    _showPointSizeControl(mat, repsData.sparse.point_count);

    if (repsData.sparse.cameras_url) {
      try {
        const cbuf = await fetchBuf(repsData.sparse.cameras_url);
        const text = new TextDecoder().decode(cbuf);
        const { centers } = JSON.parse(text);
        if (centers && centers.length) {
          const pos = new Float32Array(centers.flat());
          const camGeo = new THREE.BufferGeometry();
          camGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
          const camPts = new THREE.Points(camGeo, new THREE.PointsMaterial({ color: 0xff6600, size: 0.04, sizeAttenuation: true }));
          
          const group = new THREE.Group();
          group.add(object);
          group.add(camPts);
          scene.remove(object);
          scene.add(group);
          currentRepObject = group;
          window.__viewer_debug_obj = object; // keep reference to actual sparse points for tests
        }
      } catch (_) { /* optional */ }
    }

    // Point size slider
    _showPointSizeControl(mat, repsData.sparse.point_count);

    setLegend(`<div class="legend-title">Sparse SfM</div>
      <div class="legend-item"><span class="legend-swatch" style="background:#88ccaa"></span>SfM Points</div>
      <div class="legend-item"><span class="legend-swatch" style="background:#ff6600"></span>Camera Centers</div>
      ${repsData.sparse.point_count ? `<div class="legend-count">${repsData.sparse.point_count.toLocaleString()} pts</div>` : ''}`);
  }

  async function loadDense(repsData) {
    if (!repsData.dense?.available) throw new Error('Dense point cloud not available');
    const label = repsData.dense.display_point_count
      ? `Dense Cloud (${repsData.dense.display_point_count.toLocaleString()} display pts)`
      : 'Dense Point Cloud';
    const { object, mat } = await _loadPLY(repsData.dense.url, label, { asMesh: false });
    scene.add(object);
    currentRepObject = object; window.__viewer_debug_obj = object;
    fitCamera(object);

    _showPointSizeControl(mat, repsData.dense.display_point_count);

    const note = repsData.dense.analysis_point_count && repsData.dense.display_point_count < repsData.dense.analysis_point_count
      ? `<div class="legend-note">Display: ${repsData.dense.display_point_count.toLocaleString()} / ${repsData.dense.analysis_point_count.toLocaleString()} pts (${repsData.dense.downsampling_method})</div>`
      : '';
    setLegend(`<div class="legend-title">Dense Cloud</div>${note}`);
  }

  async function loadMesh(repsData) {
    if (!repsData.mesh?.available) throw new Error('Mesh not available');
    setLoading('Loading geometry mesh…');
    const model = await _loadGLB(repsData.mesh.url);
    // Replace all materials with neutral geometry-only material
    const geoMat = new THREE.MeshStandardMaterial({
      color: 0x9cac9c,
      metalness: 0,
      roughness: 0.85,
      side: THREE.DoubleSide,
    });
    model.traverse(o => {
      if (o.isMesh) {
        // Dispose original materials
        for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
          m.map?.dispose();
          m.dispose();
        }
        o.material = geoMat;
      }
    });
    scene.add(model);
    currentRepObject = model;
    fitCamera(model);
    clearLoading();
    setLegend(`<div class="legend-title">Geometry Mesh</div><div class="legend-note">Neutral shading · no texture</div>`);
  }

  async function loadTexturedMesh(repsData) {
    if (!repsData.textured?.available) throw new Error('Textured mesh not available');
    setLoading('Loading textured mesh…');
    const model = await _loadGLB(repsData.textured.url);
    model.traverse(o => {
      if (o.isMesh && o.material) {
        const mats = Array.isArray(o.material) ? o.material : [o.material];
        const converted = mats.map(m => {
          if (m.map) {
            m.map.colorSpace = THREE.SRGBColorSpace;
            m.map.anisotropy = renderer.capabilities.getMaxAnisotropy();
            m.map.minFilter = THREE.LinearMipmapLinearFilter;
            m.map.magFilter = THREE.LinearFilter;
            m.map.needsUpdate = true;
            const basic = new THREE.MeshBasicMaterial({
              map: m.map,
              color: 0xffffff,
              side: THREE.DoubleSide,
            });
            m.dispose();
            return basic;
          }
          m.side = THREE.DoubleSide;
          return m;
        });
        o.material = Array.isArray(o.material) ? converted : converted[0];
      }
    });
    scene.add(model);
    currentRepObject = model;
    fitCamera(model);
    clearLoading();
    clearLegend();
  }

  async function loadSemantic(repsData) {
    if (!repsData.semantic?.available) throw new Error('Semantic model not available');
    const { object } = await _loadPLY(repsData.semantic.url, 'Semantic Model', { asMesh: true });
    // Override point material — colors embedded in PLY vertex colors
    if (object.material && !object.isMesh) {
      object.material.vertexColors = true;
      object.material.size = 0.015;
    }
    scene.add(object);
    currentRepObject = object; window.__viewer_debug_obj = object;
    fitCamera(object);

    // Build semantic legend
    const items = Object.entries(SEMANTIC_PALETTE)
      .map(([, v]) => `<div class="legend-item"><span class="legend-swatch" style="background:${v.color}"></span>${v.name}</div>`)
      .join('');
    setLegend(`<div class="legend-title">Semantic Classes</div>${items}`);
  }

  async function loadConfidence(repsData) {
    if (!repsData.confidence?.available) throw new Error('Confidence mesh not available');
    const { object } = await _loadPLY(repsData.confidence.url, 'Coverage/Confidence', { asMesh: true });
    if (object.material && !object.isMesh) {
      object.material.vertexColors = true;
      object.material.size = 0.015;
    }
    scene.add(object);
    currentRepObject = object; window.__viewer_debug_obj = object;
    fitCamera(object);

    const sup   = repsData.confidence.supported_face_ratio   != null ? (repsData.confidence.supported_face_ratio   * 100).toFixed(1) + '%' : '—';
    const weak  = repsData.confidence.weak_face_ratio        != null ? (repsData.confidence.weak_face_ratio        * 100).toFixed(1) + '%' : '—';
    const unobs = repsData.confidence.unobserved_face_ratio  != null ? (repsData.confidence.unobserved_face_ratio  * 100).toFixed(1) + '%' : '—';

    const items = Object.entries(CONFIDENCE_PALETTE)
      .map(([k, v]) => `<div class="legend-item"><span class="legend-swatch" style="background:${v.color}"></span>${v.label}</div>`)
      .join('');

    setLegend(`<div class="legend-title">Coverage / Confidence</div>
      ${items}
      <div class="legend-note">Supported: ${sup}</div>
      <div class="legend-note">Weak: ${weak}</div>
      <div class="legend-note">Unobserved: ${unobs}</div>
      <div class="legend-note" style="color:#aaa;font-size:10px;">Support evidence, not accuracy</div>`);
  }

  // ── Point size control ──
  let _pointSizeSlider = null;
  function _showPointSizeControl(mat, pointCount) {
    _removePointSizeControl();
    const initialVal = Math.max(1, Math.min(60, Math.round((mat.size || 0.02) * 500)));
    const ctrl = document.createElement('div');
    ctrl.className = 'point-size-control';
    ctrl.innerHTML = `<label>Point size<input type="range" min="1" max="60" value="${initialVal}" step="1"></label>
      ${pointCount ? `<span>${pointCount.toLocaleString()} pts</span>` : ''}`;
    ctrl.querySelector('input').oninput = e => {
      mat.size = parseFloat(e.target.value) / 500;
    };
    container.append(ctrl);
    _pointSizeSlider = ctrl;
  }
  function _removePointSizeControl() {
    if (_pointSizeSlider) { _pointSizeSlider.remove(); _pointSizeSlider = null; }
  }

  // ── Measurement helpers ──
  function _makeTextSprite(text, bgColor = 'rgba(10, 23, 28, 0.9)', textColor = '#c6ff8e') {
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    const fontSize = 26;
    ctx.font = `600 ${fontSize}px Inter, Segoe UI, sans-serif`;
    const padX = 16;
    const padY = 10;
    const textWidth = Math.ceil(ctx.measureText(text).width);
    canvas.width = Math.max(64, textWidth + padX * 2);
    canvas.height = fontSize + padY * 2;
    ctx.font = `600 ${fontSize}px Inter, Segoe UI, sans-serif`;
    ctx.fillStyle = bgColor;
    ctx.strokeStyle = textColor;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.roundRect(2, 2, canvas.width - 4, canvas.height - 4, 8);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = textColor;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, canvas.width / 2, canvas.height / 2 + 1);

    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    const mat = new THREE.SpriteMaterial({ map: texture, depthTest: false, transparent: true });
    const sprite = new THREE.Sprite(mat);
    const baseHeight = Math.max(0.35, cameraSize * 0.032);
    sprite.scale.set(baseHeight * (canvas.width / canvas.height), baseHeight, 1);
    sprite.renderOrder = 15;
    return sprite;
  }

  function _clearMeasure() {
    for (const o of [...annotations.children]) {
      annotations.remove(o);
      o.geometry?.dispose();
      o.material?.map?.dispose();
      o.material?.dispose();
    }
    measurePoints = [];
    measureFaces = [];
    measureMeshes = [];
    if (measureMode !== 'orbit') {
      const result = computeMeasurement([], measureMode, metric);
      measureLabel.textContent = formatMeasureSummary(result);
      onMeasureUpdate([], measureMode, result);
    } else {
      onMeasureUpdate([], 'orbit', null);
    }
  }

  function _drawMeasure() {
    for (const o of measureMeshes) {
      annotations.remove(o);
      o.geometry?.dispose();
      o.material?.map?.dispose();
      o.material?.dispose();
    }
    measureMeshes = [];

    const result = computeMeasurement(
      measureMode === 'surface_area' ? measureFaces : measurePoints,
      measureMode,
      metric
    );
    measureLabel.textContent = formatMeasureSummary(result);

    // Draw markers
    if (measureMode === 'surface_area') {
        if (measureFaces.length > 0) {
            const positions = new Float32Array(measureFaces.length * 9);
            for (let i = 0; i < measureFaces.length; i++) {
                positions[i*9 + 0] = measureFaces[i][0].x;
                positions[i*9 + 1] = measureFaces[i][0].y;
                positions[i*9 + 2] = measureFaces[i][0].z;
                positions[i*9 + 3] = measureFaces[i][1].x;
                positions[i*9 + 4] = measureFaces[i][1].y;
                positions[i*9 + 5] = measureFaces[i][1].z;
                positions[i*9 + 6] = measureFaces[i][2].x;
                positions[i*9 + 7] = measureFaces[i][2].y;
                positions[i*9 + 8] = measureFaces[i][2].z;
            }
            const geom = new THREE.BufferGeometry();
            geom.setAttribute('position', new THREE.BufferAttribute(positions, 3));
            
            // Fill
            const mesh = new THREE.Mesh(
                geom,
                new THREE.MeshBasicMaterial({ color: 0xffaa00, transparent: true, opacity: 0.6, side: THREE.DoubleSide })
            );
            mesh.renderOrder = 10;
            annotations.add(mesh);
            measureMeshes.push(mesh);
            
            // Wireframe outline
            const edges = new THREE.LineSegments(
                new THREE.EdgesGeometry(geom),
                new THREE.LineBasicMaterial({ color: 0xffaa00, depthTest: false })
            );
            edges.renderOrder = 11;
            annotations.add(edges);
            measureMeshes.push(edges);
        }
        onMeasureUpdate(measureFaces, measureMode, result);
    } else {
        const markerRadius = Math.max(0.06, cameraSize / 260);
        const labelLift = Math.max(0.45, cameraSize * 0.036);
        for (let i = 0; i < measurePoints.length; i++) {
            const marker = new THREE.Mesh(
              new THREE.SphereGeometry(markerRadius, 12, 8),
              new THREE.MeshBasicMaterial({ color: 0xc6ff8e, depthTest: false })
            );
            marker.position.copy(measurePoints[i]);
            marker.renderOrder = 11;
            annotations.add(marker);
            measureMeshes.push(marker);

            const ptLabel = _makeTextSprite(`P${i + 1}`, 'rgba(10, 23, 28, 0.88)', '#ffffff');
            ptLabel.position.copy(measurePoints[i]).add(new THREE.Vector3(0, 0, labelLift));
            annotations.add(ptLabel);
            measureMeshes.push(ptLabel);
        }

        if (measurePoints.length > 1) {
            if (measureMode === 'area' && measurePoints.length > 2) {
                const path = [...measurePoints, measurePoints[0]];
                const line = new THREE.Line(
                  new THREE.BufferGeometry().setFromPoints(path),
                  new THREE.LineBasicMaterial({ color: 0xc6ff8e, depthTest: false })
                );
                line.renderOrder = 10;
                annotations.add(line);
                measureMeshes.push(line);

                const centroid = measurePoints.reduce((acc, p) => acc.add(p), new THREE.Vector3()).divideScalar(measurePoints.length);
                const areaSprite = _makeTextSprite(`${result.area.toFixed(2)} ${result.areaUnit}`, 'rgba(10, 23, 28, 0.92)', '#ffd166');
                areaSprite.position.copy(centroid).add(new THREE.Vector3(0, 0, labelLift));
                annotations.add(areaSprite);
                measureMeshes.push(areaSprite);
            } else {
                const line = new THREE.Line(
                  new THREE.BufferGeometry().setFromPoints(measurePoints),
                  new THREE.LineBasicMaterial({ color: 0xc6ff8e, depthTest: false })
                );
                line.renderOrder = 10;
                annotations.add(line);
                measureMeshes.push(line);

                for (let i = 0; i < result.segments.length; i++) {
                  const mid = new THREE.Vector3().addVectors(measurePoints[i], measurePoints[i + 1]).multiplyScalar(0.5);
                  const badgeText = formatSegmentBadge(result.segments[i], measureMode, result.unit);
                  const segSprite = _makeTextSprite(badgeText, 'rgba(10, 23, 28, 0.92)', '#c6ff8e');
                  segSprite.position.copy(mid).add(new THREE.Vector3(0, 0, labelLift * 0.9));
                  annotations.add(segSprite);
                  measureMeshes.push(segSprite);
                }

                if (result.vertexAngleDeg !== null && measurePoints.length >= 3) {
                  const vIdx = measurePoints.length - 2;
                  const angSprite = _makeTextSprite(`∠ ${result.vertexAngleDeg.toFixed(1)}°`, 'rgba(20, 42, 48, 0.95)', '#4da3ff');
                  angSprite.position.copy(measurePoints[vIdx]).add(new THREE.Vector3(0, 0, labelLift * 2.0));
                  annotations.add(angSprite);
                  measureMeshes.push(angSprite);
                }
            }
        }
        onMeasureUpdate(measurePoints, measureMode, result);
    }
  }

  window.getCurrentViewerType = () => { if (!currentRepObject) return 'None'; let type = currentRepObject.type; if (type === 'Group' || type === 'Scene') { currentRepObject.traverse(o => { if (o.isMesh) type = 'Mesh'; else if (o.isPoints && type !== 'Mesh') type = 'Points'; }); } return type; };
  
  // -- Fallback chain --
  const FALLBACK_ORDER = ['textured', 'mesh', 'dense', 'sparse'];

  async function loadWithFallback(preferredMode, repsData) {
    const order = preferredMode === 'textured' ? FALLBACK_ORDER :
                  preferredMode === 'mesh'     ? ['mesh', 'dense', 'sparse', 'textured'] :
                  [preferredMode, ...FALLBACK_ORDER.filter(m => m !== preferredMode)];

    const loaders = { sparse: loadSparse, dense: loadDense, mesh: loadMesh, textured: loadTexturedMesh, semantic: loadSemantic, confidence: loadConfidence };

    for (const mode of order) {
      if (!repsData[mode]?.available) continue;
      try {
        await loaders[mode](repsData);
        currentMode = mode;
        return mode;
      } catch (err) {
        console.warn(`Representation '${mode}' failed: ${err.message}`);
        disposeCurrentRepresentation();
        if (mode !== order[order.length - 1]) {
          setLoading(`${mode} failed. Trying next representation...`);
          await new Promise(r => setTimeout(r, 500));
        }
      }
    }
    throw new Error('No representation could be loaded');
  }

  // -- Public API --

  async function loadMode(mode) {
    if (disposed) return;
    _removePointSizeControl();
    disposeCurrentRepresentation();
    const loaders = { sparse: loadSparse, dense: loadDense, mesh: loadMesh, textured: loadTexturedMesh, semantic: loadSemantic, confidence: loadConfidence };
    const loader = loaders[mode];
    if (!loader) throw new Error(`Unknown mode: ${mode}`);
    if (!reps[mode]?.available) throw new Error(`Mode '${mode}' is not available`);
    try {
      await loader(reps);
      currentMode = mode;
    } catch (err) {
      if (mode === 'semantic' || mode === 'confidence') throw err;
      setLoading(`${mode} failed: ${err.message}. Trying fallback...`);
      await new Promise(r => setTimeout(r, 600));
      await loadWithFallback(mode, reps);
    }
  }

  function resetView() {
    if (currentRepObject) { fitCamera(currentRepObject); }
  }

  function wireframe(state) {
    if (!currentRepObject) return;
    currentRepObject.traverse(o => {
      if (o.isMesh && o.material) {
        const mats = Array.isArray(o.material) ? o.material : [o.material];
        mats.forEach(m => { m.wireframe = state !== undefined ? state : !m.wireframe; });
      }
    });
  }

  function setMode(v) {
    if (['ORBIT','FOCUS','WALK','FLY'].includes(v.toUpperCase())) {
      camController.setMode(v.toUpperCase());
      measureMode = 'orbit';
      _clearMeasure();
      measureLabel.textContent = 'Drag to explore';
      return;
    }
    camController.setMode('ORBIT');
    measureMode = v;
    _clearMeasure();
  }

  // HEATMAP INTEGRATION
  function applyHeatmapColors(colorsBuffer) {
    if (!currentRepObject) return;
    let globalVertexOffset = 0;
    currentRepObject.traverse(o => {
      if (o.isMesh && o.geometry) {
        if (!o.geometry.isNonIndexed && o.geometry.index) {
          o.geometry = o.geometry.toNonIndexed();
        }
        
        let numVerts = o.geometry.attributes.position.count;
        let numFloats = numVerts * 3;
        
        if (colorsBuffer) {
            if (globalVertexOffset * 3 + numFloats <= colorsBuffer.length) {
                let slice = colorsBuffer.subarray(globalVertexOffset * 3, globalVertexOffset * 3 + numFloats);
                o.geometry.setAttribute('heatmapColor', new THREE.BufferAttribute(slice, 3));
            } else {
                console.warn(`Face mapping mismatch! Vertices: ${numVerts}, Expected Floats: ${numFloats}, Remaining buffer: ${colorsBuffer.length - globalVertexOffset*3}`);
                const errColors = new Float32Array(numFloats);
                for(let i=0; i<errColors.length; i+=3) { errColors[i] = 1; errColors[i+2] = 1; }
                o.geometry.setAttribute('heatmapColor', new THREE.BufferAttribute(errColors, 3));
            }
            globalVertexOffset += numVerts;
        } else {
            if (o.geometry.attributes.heatmapColor) {
                o.geometry.deleteAttribute('heatmapColor');
            }
        }
        
        if (!o.material.isHeatmapPatched) {
          const originalOnBeforeCompile = o.material.onBeforeCompile;
          o.material.userData.heatmapOpacity = { value: 0.0 };
          o.material.userData.heatmapSplitX = { value: -1.0 };
          o.material.userData.canvasWidth = { value: Math.max(1, renderer.domElement.width) };
          o.material.onBeforeCompile = (shader) => {
            shader.uniforms.heatmapOpacity = o.material.userData.heatmapOpacity;
            shader.uniforms.heatmapSplitX = o.material.userData.heatmapSplitX;
            shader.uniforms.canvasWidth = o.material.userData.canvasWidth;
            
            shader.vertexShader = `
              #ifdef USE_HEATMAP
              attribute vec3 heatmapColor;
              varying vec3 vHeatmapColor;
              #endif
            ` + shader.vertexShader.replace(
              'void main() {',
              'void main() {\n#ifdef USE_HEATMAP\n  vHeatmapColor = heatmapColor;\n#endif'
            );
            
            shader.fragmentShader = `
              uniform float heatmapOpacity;
              uniform float heatmapSplitX;
              uniform float canvasWidth;
              #ifdef USE_HEATMAP
              varying vec3 vHeatmapColor;
              #endif
            ` + shader.fragmentShader.replace(
              '#include <dithering_fragment>',
              `#include <dithering_fragment>\n#ifdef USE_HEATMAP\nfloat _hmMix = (heatmapSplitX >= 0.0) ? ((gl_FragCoord.x / max(canvasWidth, 1.0)) >= heatmapSplitX ? heatmapOpacity : 0.0) : heatmapOpacity;\ngl_FragColor = mix(gl_FragColor, vec4(vHeatmapColor, gl_FragColor.a), _hmMix);\n#endif`
            );
            
            if (originalOnBeforeCompile) originalOnBeforeCompile(shader);
          };
          
          o.material.customProgramCacheKey = function() {
              return o.material.defines?.USE_HEATMAP !== undefined ? 'heatmap_patched_on_v4' : 'heatmap_patched_off_v4';
          };
          o.material.isHeatmapPatched = true;
        }

        o.material.defines = o.material.defines || {};
        const hadDefine = o.material.defines.USE_HEATMAP !== undefined;
        if (colorsBuffer && !hadDefine) {
          o.material.defines.USE_HEATMAP = "";
          o.material.needsUpdate = true;
        } else if (!colorsBuffer && hadDefine) {
          delete o.material.defines.USE_HEATMAP;
          if (o.material.userData.heatmapOpacity) o.material.userData.heatmapOpacity.value = 0.0;
          o.material.needsUpdate = true;
        }
      }
    });
  }

  // Initial load — fallback chain starting from textured
  await loadWithFallback('textured', reps);

  function setHeatmapOpacity(opacity) {
    if (!currentRepObject) return;
    currentRepObject.traverse(o => {
      if (o.isMesh && o.material && o.material.userData && o.material.userData.heatmapOpacity) {
        o.material.userData.heatmapOpacity.value = opacity;
      }
    });
  }
  function setHeatmapSplit(splitX) {
    if (!currentRepObject) return;
    const cw = Math.max(1, renderer.domElement.width);
    currentRepObject.traverse(o => {
      if (o.isMesh && o.material && o.material.userData) {
        if (o.material.userData.heatmapSplitX) o.material.userData.heatmapSplitX.value = splitX;
        if (o.material.userData.canvasWidth) o.material.userData.canvasWidth.value = cw;
      }
    });
  }
  function zoom(dir = 1) {
    const offset = camera.position.clone().sub(controls.target);
    const scale = dir > 0 ? 0.8 : 1.25;
    offset.multiplyScalar(scale);
    camera.position.copy(controls.target).add(offset);
    controls.update();
  }
  function _disposeFlightPath() {
    if (!flightGroup) return;
    flightGroup.traverse(o => {
      if (o.geometry) o.geometry.dispose();
      if (o.material) {
        const mats = Array.isArray(o.material) ? o.material : [o.material];
        mats.forEach(m => m.dispose());
      }
    });
    scene.remove(flightGroup);
    flightGroup = null;
    flightMarker = null;
  }

  async function _ensureFlightPath() {
    if (flightTable) return flightTable;
    const url = reps.sparse?.cameras_url || `/api/jobs/${jid}/files/sparse/cameras.json`;
    const buf = await fetchBuf(url);
    const parsed = JSON.parse(new TextDecoder().decode(buf));
    flightTable = buildArcLengthTable(parsed?.centers || []);
    return flightTable;
  }

  function _buildFlightGroup(table) {
    _disposeFlightPath();
    if (!table || table.points.length === 0) return;
    const group = new THREE.Group();
    const positions = new Float32Array(table.points.flat());
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(positions, 3));

    if (table.points.length >= 2) {
      const lineMat = new THREE.LineBasicMaterial({ color: 0x22d3ee, transparent: true, opacity: 0.9 });
      group.add(new THREE.Line(geo.clone(), lineMat));
    }
    const ptsMat = new THREE.PointsMaterial({ color: 0xff8800, size: Math.max(cameraSize * 0.012, 0.03), sizeAttenuation: true });
    group.add(new THREE.Points(geo, ptsMat));

    const markerRadius = Math.max(cameraSize * 0.015, 0.04);
    const markerGeo = new THREE.SphereGeometry(markerRadius, 14, 14);
    const markerMat = new THREE.MeshBasicMaterial({ color: 0x10b981 });
    flightMarker = new THREE.Mesh(markerGeo, markerMat);
    const init = interpolateAlongPath(table, flightProgress);
    if (init) flightMarker.position.set(init.position[0], init.position[1], init.position[2]);
    group.add(flightMarker);

    flightGroup = group;
    scene.add(flightGroup);
  }

  async function toggleFlightPath(forceVisible) {
    const next = forceVisible !== undefined ? !!forceVisible : !flightVisible;
    if (!next) {
      flightVisible = false;
      flightPlaying = false;
      if (flightGroup) flightGroup.visible = false;
      return getFlightPathState();
    }
    const table = await _ensureFlightPath();
    if (!table || table.points.length < 2) {
      measureLabel.textContent = 'No flight trajectory available for this mission';
      return { available: false, visible: false, playing: false, cameraCount: table?.points?.length || 0, totalLength: 0 };
    }
    if (!flightGroup) _buildFlightGroup(table);
    flightGroup.visible = true;
    flightVisible = true;
    return getFlightPathState();
  }

  function setFlightPathPlaying(playing) {
    flightPlaying = !!playing && flightVisible && !!flightTable && flightTable.points.length >= 2;
    return getFlightPathState();
  }

  function resetFlightPath() {
    flightProgress = 0;
    if (flightTable && flightMarker) {
      const sample = interpolateAlongPath(flightTable, 0);
      if (sample) flightMarker.position.set(sample.position[0], sample.position[1], sample.position[2]);
    }
    return getFlightPathState();
  }

  function getFlightPathState() {
    return {
      available: !!(flightTable && flightTable.points.length >= 2),
      visible: flightVisible,
      playing: flightPlaying,
      progress: flightProgress,
      cameraCount: flightTable?.points?.length || 0,
      totalLength: flightTable?.totalLength || 0,
    };
  }

  function getElevationProfile(p1, p2, steps = 40) {
    if (!currentRepObject || !p1 || !p2) {
      return sampleElevationAlongSegment(null, null, () => NaN, steps);
    }
    const box = new THREE.Box3().setFromObject(currentRepObject);
    const startZ = Number.isFinite(box.max.z) ? box.max.z + Math.max(cameraSize, 10) : 1000;
    const rc = new THREE.Raycaster();
    const dir = new THREE.Vector3(0, 0, -1);
    const origin = new THREE.Vector3();
    return sampleElevationAlongSegment(
      p1,
      p2,
      (x, y) => {
        origin.set(x, y, startZ);
        rc.set(origin, dir);
        const hits = rc.intersectObject(currentRepObject, true);
        return hits.length > 0 ? hits[0].point.z : NaN;
      },
      steps
    );
  }

  function dispose() {
    disposed = true;
    _disposeFlightPath();
    if (renderer) {
      renderer.dispose();
      renderer.domElement?.remove();
    }
    if (controls) controls.dispose();
    if (camController) camController.dispose();
  }
  return {
    loadMode,
    setMode,
    clear: _clearMeasure,
    wireframe,
    resetView,
    zoom,
    applyHeatmapColors,
    setHeatmapOpacity,
    setHeatmapSplit,
    toggleFlightPath,
    setFlightPathPlaying,
    resetFlightPath,
    getFlightPathState,
    getElevationProfile,
    dispose,
  };
}






