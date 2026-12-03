/* Unified 3D Hyperbolic + 2D Atlas Canvas engine with depth rings, node drag, and context-menu hit testing. */

const PALETTE = [
  "#59b2ff", "#70dcbb", "#e6b36b", "#e28ac9",
  "#a591fa", "#ff8c8c", "#8fd4ff", "#b6c3d6", "#7ce0d1", "#f1ab7a",
];
const POS3_STORAGE_KEY = "knn_orbit_manual_pos3_v1";
export const NODE_SIZE_PERCENT = { min: 20, max: 150 };

function clampZoom(value, initialZoom = 1) {
  return Math.max(initialZoom * 0.75, Math.min(initialZoom * 3, value));
}

function hashString(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) % 10000;
}

function vecNorm(v) {
  const m = Math.hypot(v[0], v[1], v[2]) || 1;
  return [v[0] / m, v[1] / m, v[2] / m];
}
function vecScale(v, s) { return [v[0] * s, v[1] * s, v[2] * s]; }
function vecAdd(a, b) { return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]; }
function vecCross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }

function fibonacciSphere(i, total, bias = 0) {
  const golden = Math.PI * (3 - Math.sqrt(5));
  const y = 1 - 2 * ((i + 0.5) / Math.max(total, 1));
  const r = Math.sqrt(Math.max(0, 1 - y * y));
  const t = i * golden + bias;
  return [Math.cos(t) * r, y, Math.sin(t) * r];
}

function childrenDirections(baseDir, count, depth) {
  const dir = vecNorm(baseDir);
  const up = Math.abs(dir[1]) > 0.85 ? [1, 0, 0] : [0, 1, 0];
  const u = vecNorm(vecCross(up, dir));
  const v = vecNorm(vecCross(dir, u));
  const spread = Math.min(0.58, 0.32 + depth * 0.05);
  const dirs = [];
  for (let i = 0; i < count; i++) {
    const a = (Math.PI * 2 * i) / Math.max(count, 1);
    const radial = vecAdd(vecScale(u, Math.cos(a) * spread), vecScale(v, Math.sin(a) * spread));
    dirs.push(vecNorm(vecAdd(dir, radial)));
  }
  return dirs;
}

export class KnowledgeGraphEngine {
  constructor({ cv3d, cv2d, onSelectNode, onHoverNode, onContextMenu, onStatsChange, onZoomChange }) {
    this.cv3d = cv3d;
    this.ctx3 = cv3d.getContext("2d");
    this.cv2d = cv2d;
    this.ctx2 = cv2d.getContext("2d");
    this.onSelectNode = onSelectNode;
    this.onHoverNode = onHoverNode;
    this.onContextMenu = onContextMenu;
    this.onStatsChange = onStatsChange;
    this.onZoomChange = onZoomChange;
    this.fitZoom2 = 1;

    this.mode = "3d";
    this.repoId = null;
    this.nodes = [];
    this.edges = [];
    this.adjMap = new Map();
    this.colors = {};
    this.colorsNorm = {};
    this.centerId = null;

    this.w3 = 1; this.h3 = 1;
    this.rotX = -0.16; this.rotY = 0.26; this.scale3 = 1;
    this.drag3 = null; this.hover3 = null; this.hit3 = []; this.renderData3 = null;
    this.activePointers3 = new Map();
    this.pinch3 = null;

    this.w2 = 1; this.h2 = 1;
    this.zoom2 = 1; this.pan2 = [0, 0]; this.pts2 = new Map();
    this.moved2 = new Map();
    this.drawPoints2 = []; this.drag2 = null; this.hover2 = null;
    this.activePointers2 = new Map();
    this.pinch2 = null;

    this.manualPos3 = {};
    try { this.manualPos3 = JSON.parse(localStorage.getItem(POS3_STORAGE_KEY) || "{}") || {}; } catch {}

    this.floatOn = true;
    this.floatPower = 0.35;
    this.nodeScale = 1.0;
    this.graphStyle = "orbit";
    this.showLabels = true;
    this.labelMetrics = new Map();
    this.labelMaxWidth = 0;
    this.reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)");

    this._bindEvents();
    this._loop();
  }

  _pos3Key(nodeId) {
    return `${this.repoId || "r"}:${this.centerId || "c"}:${nodeId}`;
  }

  _savePos3(nodeId, xyz) {
    this.manualPos3[this._pos3Key(nodeId)] = xyz.map((v) => Math.round(v * 100) / 100);
    try { localStorage.setItem(POS3_STORAGE_KEY, JSON.stringify(this.manualPos3)); } catch {}
  }

  resetNodePositions() {
    if (this.mode === "3d") {
      const prefix = `${this.repoId || "r"}:${this.centerId || "c"}:`;
      for (const k of Object.keys(this.manualPos3)) {
        if (k.startsWith(prefix)) delete this.manualPos3[k];
      }
      try { localStorage.setItem(POS3_STORAGE_KEY, JSON.stringify(this.manualPos3)); } catch {}
      this._build3DLayout();
    } else {
      this.moved2.clear();
      this._build2DLayout();
    }
  }

  setFloat(enabled, power) {
    this.floatOn = enabled;
    this.floatPower = power;
  }

  setNodeScale(scale) {
    const num = Number(scale);
    this.nodeScale = Number.isFinite(num)
      ? Math.max(NODE_SIZE_PERCENT.min / 100, Math.min(NODE_SIZE_PERCENT.max / 100, num))
      : 1;
  }

  setShowLabels(enabled) {
    this.showLabels = Boolean(enabled);
  }

  setGraphStyle(style) {
    this.graphStyle = style === "obsidian" ? "obsidian" : "orbit";
  }

  setMode(mode) {
    this.mode = mode === "2d" ? "2d" : "3d";
    this.hover3 = null;
    this.hover2 = null;
    this.drag3 = null;
    this.drag2 = null;
    this.activePointers3.clear();
    this.activePointers2.clear();
    this.pinch3 = null;
    this.pinch2 = null;
    this.onHoverNode?.(null, null, true);
    this.cv2d.hidden = this.mode !== "2d";
    this.cv3d.hidden = this.mode !== "3d";
    this.resize();
    if (this.mode === "2d") this._build2DLayout();
  }

  setSnapshot(snapshot, preferredCenterId) {
    const newRepoId = snapshot?.repository?.id || null;
    if (newRepoId !== this.repoId) {
      this.moved2.clear();
      this.repoId = newRepoId;
    }
    this.labelMetrics.clear();
    this.nodes = snapshot?.nodes || [];
    this.edges = (snapshot?.edges || []).map((e) => ({
      id: e.id || "",
      a: e.node_a_id,
      b: e.node_b_id,
      directed: Boolean(e.is_directed),
      relation: String(e.relation_type || "related"),
      source: e.source || "manual",
    }));
    this.adjMap = this._buildAdjacency();
    this.colors = {};
    this.colorsNorm = {};
    for (const cat of snapshot?.categories || []) {
      if (cat.color && cat.name) {
        this.colors[cat.name] = cat.color;
        const norm = this._normCategory(cat.name);
        if (norm && !this.colorsNorm[norm]) this.colorsNorm[norm] = cat.color;
      }
    }
    const allCats = [...new Set(this.nodes.flatMap((n) => n.categories || []))];
    allCats.forEach((cat, idx) => {
      const norm = this._normCategory(cat);
      const col = this.colors[cat] || (norm && this.colorsNorm[norm]) || PALETTE[idx % PALETTE.length];
      if (!this.colors[cat]) this.colors[cat] = col;
      if (norm && !this.colorsNorm[norm]) this.colorsNorm[norm] = col;
    });

    const hasPref = preferredCenterId && this.nodes.some((n) => n.id === preferredCenterId);
    const hasHome = snapshot?.home_node_id && this.nodes.some((n) => n.id === snapshot.home_node_id);
    this.centerId = hasPref ? preferredCenterId : hasHome ? snapshot.home_node_id : (this.nodes[0]?.id || null);

    this.resize();
    this._build3DLayout();
    this._build2DLayout();
  }

  setCenter(nodeId) {
    if (!this.nodes.some((n) => n.id === nodeId)) return;
    this.centerId = nodeId;
    this.hover3 = null;
    this.hover2 = null;
    this._build3DLayout();
  }

  resetView() {
    if (this.mode === "3d") {
      this.rotX = -0.16; this.rotY = 0.26; this.scale3 = 1;
    } else {
      this._fit2D();
    }
  }

  zoom(factor) {
    if (this.mode === "3d") {
      this.scale3 = clampZoom(this.scale3 * factor);
    } else {
      this.zoom2 = clampZoom(this.zoom2 * factor, this.fitZoom2);
    }
  }

  _normCategory(cat) {
    return typeof cat === "string" ? cat.trim().toLowerCase() : "";
  }

  _nodeCategorySet(node) {
    const set = new Set();
    for (const cat of node?.categories || []) {
      const norm = this._normCategory(cat);
      if (norm) set.add(norm);
    }
    return set;
  }

  _firstSharedCategory(node, hoveredCatSet) {
    if (!hoveredCatSet || !hoveredCatSet.size || !node?.categories?.length) return null;
    for (const cat of node.categories) {
      const norm = this._normCategory(cat);
      if (norm && hoveredCatSet.has(norm)) return norm;
    }
    return null;
  }

  _getCategoryColor(normCat, fallbackColor) {
    return (normCat && this.colorsNorm?.[normCat]) || fallbackColor;
  }

  getNodeColor(node) {
    const primary = node?.categories?.[0];
    if (!primary) return "#99b0d3";
    const norm = this._normCategory(primary);
    return this.colors[primary] || (norm && this.colorsNorm?.[norm]) || "#99b0d3";
  }

  getScreenPosition(nodeId) {
    if (this.mode === "2d") {
      const p = this.drawPoints2.find((item) => item.id === nodeId);
      return p ? { x: p.x, y: p.y } : null;
    }
    const p = this.hit3.find((item) => item.id === nodeId);
    return p ? { x: p.x, y: p.y } : null;
  }

  _inverseScreenDelta(dx, dy, screenDepth = 0, k = 1) {
    const factor = Math.max(0.001, k);
    const xx = dx / factor, yy = dy / factor, zz2 = screenDepth / factor;
    const cx = Math.cos(this.rotX), sx = Math.sin(this.rotX);
    const cy = Math.cos(this.rotY), sy = Math.sin(this.rotY);
    const Y = yy * cx + zz2 * sx;
    const Z = -yy * sx + zz2 * cx;
    return [xx * cy + Z * sy, Y, -xx * sy + Z * cy];
  }

  _buildAdjacency() {
    const map = new Map(this.nodes.map((n) => [n.id, new Set()]));
    for (const edge of this.edges) {
      const { a, b } = edge;
      if (map.has(a) && map.has(b)) { map.get(a).add(b); map.get(b).add(a); }
    }
    return map;
  }

  _adjacency() {
    return this.adjMap && this.adjMap.size === this.nodes.length ? this.adjMap : this._buildAdjacency();
  }

  _bfs(start, maxDepth = Infinity) {
    const adj = this._adjacency();
    const depth = new Map([[start, 0]]);
    const parent = new Map();
    const queue = [start];
    for (let i = 0; i < queue.length; i++) {
      const a = queue[i];
      const d = depth.get(a);
      if (d >= maxDepth) continue;
      const nbs = [...(adj.get(a) || [])].sort((x, y) => (adj.get(y).size - adj.get(x).size));
      for (const b of nbs) {
        if (depth.has(b)) continue;
        depth.set(b, d + 1);
        parent.set(b, a);
        queue.push(b);
      }
    }
    return { depth, parent, queue, adj };
  }

  _components() {
    const adj = this._adjacency();
    const seen = new Set();
    const comps = [];
    for (const n of this.nodes) {
      if (seen.has(n.id)) continue;
      const stack = [n.id];
      const comp = [];
      seen.add(n.id);
      while (stack.length) {
        const a = stack.pop();
        comp.push(a);
        for (const b of adj.get(a) || []) {
          if (!seen.has(b)) { seen.add(b); stack.push(b); }
        }
      }
      comps.push(comp);
    }
    comps.sort((a, b) => b.length - a.length);
    return comps;
  }

  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const r3 = this.cv3d.getBoundingClientRect();
    if (r3.width > 0 && r3.height > 0) {
      this.w3 = r3.width; this.h3 = r3.height;
      this.cv3d.width = Math.round(this.w3 * dpr);
      this.cv3d.height = Math.round(this.h3 * dpr);
      this.ctx3.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    const r2 = this.cv2d.getBoundingClientRect();
    if (r2.width > 0 && r2.height > 0) {
      this.w2 = r2.width; this.h2 = r2.height;
      this.cv2d.width = Math.round(this.w2 * dpr);
      this.cv2d.height = Math.round(this.h2 * dpr);
      this.ctx2.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
  }

  _build3DLayout() {
    if (!this.centerId || !this.nodes.length) {
      this.renderData3 = null;
      this.onStatsChange?.({ degree: 0, reach2: 0, componentSize: 0, externalCount: 0, total: 0, inSphere: 0 });
      return;
    }
    const { depth, parent, queue, adj } = this._bfs(this.centerId, 5);
    const allComps = this._components();
    const currentComp = allComps.find((c) => c.includes(this.centerId)) || [this.centerId];
    const externalComps = allComps.filter((c) => !c.includes(this.centerId));

    const points = [];
    const pointMap = new Map();
    const byDepth = new Map();
    queue.forEach((id) => {
      const d = depth.get(id);
      if (!byDepth.has(d)) byDepth.set(d, []);
      byDepth.get(d).push(id);
    });

    const rootPoint = { id: this.centerId, kind: "root", lvl: 0, parent: null, p: [0, 0, 0] };
    points.push(rootPoint);
    pointMap.set(this.centerId, rootPoint);

    const shellR = (d) => 305 * Math.tanh(d * 0.52);
    const firstRing = byDepth.get(1) || [];
    firstRing.forEach((id, i) => {
      const dir = fibonacciSphere(i, firstRing.length, 0.71);
      const obj = { id, kind: "node", lvl: 1, parent: this.centerId, p: vecScale(dir, shellR(1)), dir };
      points.push(obj); pointMap.set(id, obj);
    });

    for (let d = 2; d <= 5; d++) {
      const ids = byDepth.get(d) || [];
      const groups = new Map();
      ids.forEach((id) => {
        const pid = parent.get(id);
        if (!groups.has(pid)) groups.set(pid, []);
        groups.get(pid).push(id);
      });
      for (const [pid, childIds] of groups) {
        const par = pointMap.get(pid) || rootPoint;
        const dirs = childrenDirections(par.dir || vecNorm(par.p), childIds.length, d);
        childIds.forEach((id, idx) => {
          const obj = { id, kind: "node", lvl: d, parent: pid, p: vecScale(dirs[idx], shellR(d)), dir: dirs[idx] };
          points.push(obj); pointMap.set(id, obj);
        });
      }
    }

    const halos = [];
    externalComps.forEach((comp, ci) => {
      const anchor = vecScale(vecNorm([Math.cos(ci * 1.07 + 0.3), ci % 2 ? 0.3 : -0.34, Math.sin(ci * 1.07 + 0.3)]), 360);
      halos.push({ id: `halo-${ci}`, kind: "halo", p: anchor, size: comp.length, componentIndex: ci });
      comp.slice(0, 6).forEach((id, j) => {
        const local = fibonacciSphere(j, Math.min(comp.length, 6), ci * 0.4);
        points.push({
          id,
          kind: "external",
          lvl: 99,
          parent: null,
          p: vecAdd(anchor, vecScale(local, comp.length === 1 ? 0 : 28)),
          componentIndex: ci,
        });
      });
    });

    for (const pt of points) {
      if (pt.kind === "root") continue;
      const saved = this.manualPos3[this._pos3Key(pt.id)];
      if (Array.isArray(saved) && saved.length === 3 && saved.every(Number.isFinite)) {
        pt.p = [...saved];
      }
    }

    this.renderData3 = { points, halos, pointMap };
    this.onStatsChange?.({
      degree: (adj.get(this.centerId) || new Set()).size,
      reach2: this._bfs(this.centerId, 2).queue.length - 1,
      componentSize: currentComp.length,
      externalCount: this.nodes.length - currentComp.length,
      total: this.nodes.length,
      inSphere: queue.length,
    });
  }

  _build2DLayout() {
    const comps = this._components();
    this.pts2 = new Map();
    const cols = Math.max(1, Math.ceil(Math.sqrt(comps.length)));
    comps.forEach((ids, ci) => {
      const gx = (ci % cols) * 720;
      const gy = Math.floor(ci / cols) * 640;
      const radius = Math.max(36, Math.min(340, 90 + Math.sqrt(ids.length) * 32));
      ids.forEach((id, i) => {
        if (this.moved2.has(id)) {
          this.pts2.set(id, { ...this.moved2.get(id) });
          return;
        }
        const a = i * Math.PI * (3 - Math.sqrt(5));
        const r = Math.sqrt((i + 0.5) / Math.max(ids.length, 1));
        this.pts2.set(id, { x: gx + Math.cos(a) * r * radius, y: gy + Math.sin(a) * r * radius });
      });
    });
    for (let step = 0; step < 95; step++) {
      const forces = new Map(this.nodes.map((n) => [n.id, { x: 0, y: 0 }]));
      for (const ids of comps) {
        for (let i = 0; i < ids.length; i++) {
          for (let j = i + 1; j < ids.length; j++) {
            const a = this.pts2.get(ids[i]), b = this.pts2.get(ids[j]);
            const dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 90, d = Math.sqrt(d2);
            const amp = Math.min(1.6, 1350 / d2);
            forces.get(ids[i]).x += (dx / d) * amp; forces.get(ids[i]).y += (dy / d) * amp;
            forces.get(ids[j]).x -= (dx / d) * amp; forces.get(ids[j]).y -= (dy / d) * amp;
          }
        }
      }
      for (const edge of this.edges) {
        const { a: u, b: v } = edge;
        const a = this.pts2.get(u), b = this.pts2.get(v);
        if (!a || !b) continue;
        const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, amp = (d - 105) * 0.0008;
        forces.get(u).x += dx * amp; forces.get(u).y += dy * amp;
        forces.get(v).x -= dx * amp; forces.get(v).y -= dy * amp;
      }
      for (const [id, p] of this.pts2) {
        if (this.moved2.has(id)) continue;
        const f = forces.get(id);
        p.x += Math.max(-3, Math.min(3, f.x));
        p.y += Math.max(-3, Math.min(3, f.y));
      }
    }
    this._fit2D();
  }

  _fit2D() {
    const arr = [...this.pts2.values()];
    if (!arr.length) return;
    const minX = Math.min(...arr.map((p) => p.x)) - 110;
    const maxX = Math.max(...arr.map((p) => p.x)) + 110;
    const minY = Math.min(...arr.map((p) => p.y)) - 110;
    const maxY = Math.max(...arr.map((p) => p.y)) + 110;
    this.zoom2 = Math.max(0.20, Math.min(2.1, Math.min(this.w2 / Math.max(220, maxX - minX), this.h2 / Math.max(220, maxY - minY))));
    this.fitZoom2 = this.zoom2;
    this.pan2 = [-((minX + maxX) / 2) * this.zoom2, -((minY + maxY) / 2) * this.zoom2];
  }

  _floatAmp() {
    return this.floatOn && !this.reducedMotion?.matches ? this.floatPower : 0;
  }

  _project3(p) {
    const [x, y, z] = p;
    const cy = Math.cos(this.rotY), sy = Math.sin(this.rotY), cx = Math.cos(this.rotX), sx = Math.sin(this.rotX);
    const xx = x * cy - z * sy, zz = x * sy + z * cy;
    const yy = y * cx - zz * sx, zz2 = y * sx + zz * cx;
    const mul = this.scale3 * (920 / (920 + zz2)) * Math.min(this.w3 / 760, this.h3 / 620, 1.15);
    return { x: this.w3 / 2 + xx * mul, y: this.h3 / 2 + yy * mul, z: zz2, k: mul };
  }

  _drawSphereGrid(ctx, radius) {
    const cx = this.w3 / 2, cy = this.h3 / 2;
    if (this.graphStyle === "obsidian") {
      ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2);
      ctx.strokeStyle = "#2b3242"; ctx.globalAlpha = 0.65; ctx.lineWidth = 1; ctx.stroke();
      ctx.globalAlpha = 1;

      for (let i = 1; i <= 4; i++) {
        ctx.beginPath();
        ctx.arc(cx, cy, (radius * i) / 5, 0, Math.PI * 2);
        ctx.strokeStyle = "#2a314055";
        ctx.setLineDash([3, 8]);
        ctx.stroke();
      }
      ctx.setLineDash([]);
      return;
    }

    const g = ctx.createRadialGradient(cx - radius * 0.26, cy - radius * 0.28, 4, cx, cy, radius);
    g.addColorStop(0, "#263a63"); g.addColorStop(0.72, "#122139"); g.addColorStop(1, "#0d1729");
    ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.fillStyle = g; ctx.globalAlpha = 0.72; ctx.fill(); ctx.globalAlpha = 1;
    ctx.strokeStyle = "#456089"; ctx.lineWidth = 1.1; ctx.stroke();

    // Concentric dashed rings to convey hyperbolic depth inside the 3D sphere.
    for (let i = 1; i <= 4; i++) {
      ctx.beginPath();
      ctx.arc(cx, cy, (radius * i) / 5, 0, Math.PI * 2);
      ctx.strokeStyle = "#405d8675";
      ctx.setLineDash([3, 7]);
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }

  _resizeIfNeeded() {
    const cv = this.mode === "3d" ? this.cv3d : this.cv2d;
    const prevW = this.mode === "3d" ? this.w3 : this.w2;
    const prevH = this.mode === "3d" ? this.h3 : this.h2;
    const r = cv.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && (Math.abs(r.width - prevW) > 0.5 || Math.abs(r.height - prevH) > 0.5)) {
      this.resize();
    }
  }

  _floatingPos3(pt, t) {
    const amp = this._floatAmp();
    if (!amp || pt.kind === "root") return pt.p;
    const damp = (this.drag3?.kind === "node" && this.drag3.id === pt.id) ? 0 : (this.hover3 === pt.id ? 0.15 : 1);
    if (!damp) return pt.p;
    const seed = hashString(String(pt.id)) * 0.017;
    const groupSeed = ((pt.componentIndex ?? 0) + 1) * 1.91;
    let drift;
    if (pt.kind === "halo") {
      drift = [
        Math.sin(t * 0.35 + groupSeed) * 7,
        Math.cos(t * 0.31 + groupSeed * 1.3) * 7,
        Math.sin(t * 0.27 + groupSeed * 1.9) * 7,
      ];
    } else if (pt.kind === "external") {
      drift = [
        Math.sin(t * 0.35 + groupSeed) * 7 + Math.sin(t * 0.43 + seed) * 3,
        Math.cos(t * 0.31 + groupSeed * 1.3) * 7 + Math.cos(t * 0.37 + seed * 1.4) * 3,
        Math.sin(t * 0.27 + groupSeed * 1.9) * 7 + Math.sin(t * 0.31 + seed * 2.1) * 3,
      ];
    } else {
      drift = [
        Math.sin(t * 0.43 + seed) * 10,
        Math.cos(t * 0.37 + seed * 1.4) * 10,
        Math.sin(t * 0.31 + seed * 2.1) * 10,
      ];
    }
    // Tangential projection preserves hyperbolic radial depth.
    const r = Math.hypot(pt.p[0], pt.p[1], pt.p[2]) || 1;
    const u = [pt.p[0] / r, pt.p[1] / r, pt.p[2] / r];
    const dot = drift[0] * u[0] + drift[1] * u[1] + drift[2] * u[2];
    return [
      pt.p[0] + (drift[0] - dot * u[0]) * amp * damp,
      pt.p[1] + (drift[1] - dot * u[1]) * amp * damp,
      pt.p[2] + (drift[2] - dot * u[2]) * amp * damp,
    ];
  }

  _nodeRadius3D(pt, isObsidian) {
    const isRoot = pt.kind === "root";
    const baseR = isObsidian
      ? (isRoot ? 13 : pt.kind === "external" ? 4.5 : Math.max(3.2, 6.8 - pt.lvl * 0.7))
      : (isRoot ? 28 : pt.kind === "external" ? 8 : Math.max(4.5, 13 - pt.lvl * 1.6));
    return baseR * this.nodeScale * Math.max(0.62, pt.s.k);
  }

  _nodeRadius2D(id, adj, isObsidian) {
    const selected = id === this.centerId;
    const linked = adj.get(this.centerId)?.has(id);
    const baseR = isObsidian
      ? (selected ? 9.5 : linked ? 6.0 : 4.6)
      : (selected ? 20 : linked ? 12 : 9);
    const zoomFactor = isObsidian
      ? Math.max(0.65, Math.min(1.35, this.zoom2))
      : Math.max(0.6, Math.min(1.3, this.zoom2));
    return baseR * this.nodeScale * zoomFactor;
  }

  _drawArrowhead(ctx, x1, y1, x2, y2, targetRadius, size, color, alpha) {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const dist = Math.hypot(dx, dy);
    const offset = targetRadius + 2;
    if (dist <= offset + size * 0.5) return;
    const ux = dx / dist;
    const uy = dy / dist;
    const tipX = x2 - ux * offset;
    const tipY = y2 - uy * offset;
    const angle = Math.atan2(dy, dx);
    const spread = Math.PI / 7;

    ctx.save();
    ctx.beginPath();
    ctx.moveTo(tipX, tipY);
    ctx.lineTo(tipX - size * Math.cos(angle - spread), tipY - size * Math.sin(angle - spread));
    ctx.lineTo(tipX - size * Math.cos(angle + spread), tipY - size * Math.sin(angle + spread));
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.globalAlpha = alpha;
    ctx.fill();
    ctx.restore();
  }

  _drawEdgeLabelPill(ctx, x, y, text, isObsidian, alpha = 0.94) {
    if (!text) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.font = "600 10px system-ui, -apple-system, sans-serif";
    const metrics = ctx.measureText(text);
    const padX = 5.5;
    const w = Math.ceil(metrics.width + padX * 2);
    const h = 16;
    const rx = x - w / 2;
    const ry = y - h / 2;
    const rad = h / 2;

    ctx.beginPath();
    ctx.moveTo(rx + rad, ry);
    ctx.lineTo(rx + w - rad, ry);
    ctx.arcTo(rx + w, ry, rx + w, ry + rad, rad);
    ctx.lineTo(rx + w, ry + h - rad);
    ctx.arcTo(rx + w, ry + h, rx + w - rad, ry + h, rad);
    ctx.lineTo(rx + rad, ry + h);
    ctx.arcTo(rx, ry + h, rx, ry + h - rad, rad);
    ctx.lineTo(rx, ry + rad);
    ctx.arcTo(rx, ry, rx + rad, ry, rad);
    ctx.closePath();

    ctx.fillStyle = isObsidian ? "rgba(22, 24, 32, 0.92)" : "rgba(11, 22, 40, 0.9)";
    ctx.fill();
    ctx.strokeStyle = isObsidian ? "rgba(167, 139, 250, 0.65)" : "rgba(143, 176, 255, 0.6)";
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.fillStyle = isObsidian ? "#ede9fe" : "#dceaff";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, x, y + 0.5);
    ctx.restore();
  }

  _drawEdgeLabels(ctx, labelEdges, isObsidian) {
    if (!labelEdges.length) return;
    const pairCounts = new Map();
    for (const item of labelEdges) {
      const { a, b } = item.edge;
      const key = a < b ? `${a}::${b}` : `${b}::${a}`;
      pairCounts.set(key, (pairCounts.get(key) || 0) + 1);
    }
    const pairSeen = new Map();
    for (const item of labelEdges) {
      const { edge, sa, sb } = item;
      const dx = sb.x - sa.x;
      const dy = sb.y - sa.y;
      const dist = Math.hypot(dx, dy);
      if (dist < 44) continue;
      let mx = (sa.x + sb.x) / 2;
      let my = (sa.y + sb.y) / 2;
      const key = edge.a < edge.b ? `${edge.a}::${edge.b}` : `${edge.b}::${edge.a}`;
      const total = pairCounts.get(key) || 1;
      if (total > 1) {
        const idx = pairSeen.get(key) || 0;
        pairSeen.set(key, idx + 1);
        const shift = (idx - (total - 1) / 2) * 18;
        mx += (-dy / dist) * shift;
        my += (dx / dist) * shift;
      }
      this._drawEdgeLabelPill(ctx, mx, my, edge.relation, isObsidian, 0.94);
    }
  }

  _drawNodeLabels(ctx, labels, nodeCircles, width, height, isObsidian) {
    if (!labels.length) return;
    const occupied = [];
    const maxWidth = Math.min(280, Math.floor(width) - 12);
    if (maxWidth < 20) return;
    if (this.labelMaxWidth !== maxWidth) {
      this.labelMetrics.clear();
      this.labelMaxWidth = maxWidth;
    }

    const visibleCircles = [];
    for (const c of nodeCircles) {
      if (c.x + c.r >= -20 && c.x - c.r <= width + 20 && c.y + c.r >= -20 && c.y - c.r <= height + 20) {
        visibleCircles.push(c);
      }
    }

    const boxCollides = (left, right, top, bottom, selfId, checkCircles) => {
      for (const b of occupied) {
        if (left < b.right && right > b.left && top < b.bottom && bottom > b.top) return true;
      }
      if (!checkCircles) return false;
      for (const c of visibleCircles) {
        if (c.id === selfId) continue;
        const padR = c.r + 3;
        if (c.x + padR <= left || c.x - padR >= right || c.y + padR <= top || c.y - padR >= bottom) continue;
        const nx = Math.max(left, Math.min(c.x, right));
        const ny = Math.max(top, Math.min(c.y, bottom));
        const dx = c.x - nx;
        const dy = c.y - ny;
        if (dx * dx + dy * dy < padR * padR) return true;
      }
      return false;
    };

    ctx.save();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.shadowColor = isObsidian ? "#0b0d10" : "#02060f";
    ctx.shadowBlur = isObsidian ? 4 : 5;
    labels.sort((a, b) => b.priority - a.priority || a.id.localeCompare(b.id));

    const labelHeight = 20;
    const gap = 5;
    const pad = 2;

    for (const item of labels) {
      const { id, name, x, y, radius, priority, color, font, alpha } = item;
      if (!name || x < -radius || x > width + radius || y < -radius || y > height + radius) continue;
      ctx.font = font;
      const key = font + ":" + id;
      let metrics = this.labelMetrics.get(key);
      if (!metrics) {
        let text = name;
        if (ctx.measureText(text).width > maxWidth) {
          const chars = Array.from(name);
          let low = 0, high = chars.length;
          while (low < high) {
            const mid = Math.ceil((low + high) / 2);
            if (ctx.measureText(chars.slice(0, mid).join("") + "…").width <= maxWidth) low = mid;
            else high = mid - 1;
          }
          text = chars.slice(0, low).join("") + "…";
        }
        metrics = { text, width: Math.ceil(ctx.measureText(text).width) + 8 };
        this.labelMetrics.set(key, metrics);
      }

      const w = metrics.width;
      const h = labelHeight;
      const clampX = Math.max(pad, Math.min(width - w - pad, x - w / 2));
      const clampY = Math.max(pad, Math.min(height - h - pad, y - h / 2));
      // Try below, above, right, left around the node circle to avoid overlap and occlusion.
      const candidates = [
        { left: clampX, top: y + radius + gap },
        { left: clampX, top: y - radius - gap - h },
        { left: x + radius + gap, top: clampY },
        { left: x - radius - gap - w, top: clampY },
      ];

      let placed = null;
      for (const c of candidates) {
        const left = c.left;
        const right = left + w;
        const top = c.top;
        const bottom = top + h;
        if (left < pad || right > width - pad || top < pad || bottom > height - pad) continue;
        if (boxCollides(left, right, top, bottom, id, true)) continue;
        placed = { left, right, top, bottom };
        break;
      }

      // Always keep the actively hovered node's label visible even in dense clusters.
      if (!placed && priority >= 5) {
        for (const c of candidates) {
          const left = c.left;
          const right = left + w;
          const top = c.top;
          const bottom = top + h;
          if (left < pad || right > width - pad || top < pad || bottom > height - pad) continue;
          if (boxCollides(left, right, top, bottom, id, false)) continue;
          placed = { left, right, top, bottom };
          break;
        }
      }

      if (!placed) continue;
      occupied.push(placed);
      ctx.globalAlpha = alpha ?? 1;
      ctx.fillStyle = color;
      ctx.fillText(metrics.text, (placed.left + placed.right) / 2, (placed.top + placed.bottom) / 2);
    }
    ctx.restore();
  }

  _draw3D() {
    this._resizeIfNeeded();
    const ctx = this.ctx3;
    const isObsidian = this.graphStyle === "obsidian";
    if (isObsidian) {
      ctx.fillStyle = "#121418";
      ctx.fillRect(0, 0, this.w3, this.h3);
    } else {
      ctx.clearRect(0, 0, this.w3, this.h3);
    }
    if (!this.renderData3) return;

    const sphereR = Math.min(this.w3 * 0.34, this.h3 * 0.42) * this.scale3;
    this._drawSphereGrid(ctx, sphereR);

    const t = performance.now() / 1000;
    const nodeById = new Map(this.nodes.map((n) => [n.id, n]));
    const hoverId = this.hover3;
    const hoverNode = hoverId ? nodeById.get(hoverId) : null;
    const hoverCatSet = hoverNode ? this._nodeCategorySet(hoverNode) : null;
    const adj = this._adjacency();
    const hoverNeighbors = hoverId ? (adj.get(hoverId) || new Set()) : null;

    // Draw subtle rim halos for disconnected external clusters, back-to-front.
    const projectedHalos = (this.renderData3.halos || [])
      .map((halo) => ({ halo, s: this._project3(this._floatingPos3(halo, t)) }))
      .sort((a, b) => b.s.z - a.s.z);
    for (const { halo, s } of projectedHalos) {
      const haloR = Math.max(12, 18 + Math.min(16, halo.size * 1.8)) * Math.max(0.6, s.k);
      const haloDim = hoverId ? 0.32 : 1;
      ctx.beginPath(); ctx.arc(s.x, s.y, haloR, 0, Math.PI * 2);
      ctx.fillStyle = isObsidian ? "#1a1e26" : "#102137";
      ctx.globalAlpha = (isObsidian ? 0.32 : 0.28) * haloDim;
      ctx.fill();
      ctx.globalAlpha = haloDim;
      ctx.strokeStyle = isObsidian ? "#394254" : "#52729f"; ctx.lineWidth = 1; ctx.stroke();
      if (!isObsidian) {
        ctx.beginPath(); ctx.arc(s.x, s.y, haloR * 0.63, 0, Math.PI * 2);
        ctx.strokeStyle = "#395a85"; ctx.globalAlpha = 0.35 * haloDim; ctx.stroke();
      }
      ctx.globalAlpha = haloDim;
      ctx.font = "11px system-ui"; ctx.textAlign = "center"; ctx.textBaseline = "top";
      ctx.fillStyle = isObsidian ? "#8e9aaf" : "#d0ddf3";
      ctx.fillText(halo.size === 1 ? "Isolated" : `Cluster ${halo.size}`, s.x, s.y + haloR + 5);
      ctx.globalAlpha = 1;
    }

    const projected = this.renderData3.points.map((pt) => {
      const s = this._project3(this._floatingPos3(pt, t));
      const item = { ...pt, s };
      item.r = this._nodeRadius3D(item, isObsidian);
      return item;
    });
    const lookup = new Map(projected.map((x) => [x.id, x]));

    // Draw all edges (tree-priority & cross edges, non-incident first, then highlighted edges on top)
    const highlightEdges = [];
    const labelEdges = [];
    for (const edge of this.edges) {
      const { a, b } = edge;
      const na = lookup.get(a), nb = lookup.get(b);
      if (!na || !nb) continue;
      const isHoverIncident = Boolean(hoverId && (a === hoverId || b === hoverId));
      if (isHoverIncident) {
        highlightEdges.push({ edge, na, nb });
        continue;
      }
      const isTree = na.parent === b || nb.parent === a;
      const childLvl = na.parent === b ? na.lvl : nb.parent === a ? nb.lvl : 99;
      let strokeStyle;
      let alpha;
      let lineWidth;
      if (isTree) {
        if (isObsidian) {
          strokeStyle = "#6d7a90";
          alpha = hoverId ? 0.12 : (childLvl === 1 ? 0.46 : 0.3);
          lineWidth = childLvl === 1 ? 1.15 : 0.85;
        } else {
          strokeStyle = childLvl === 1 ? "#8fb0ff" : "#6f89b4";
          alpha = hoverId ? (childLvl === 1 ? 0.2 : 0.08) : (childLvl === 1 ? 0.7 : 0.24);
          lineWidth = childLvl === 1 ? 1.8 : 1;
        }
      } else if (isObsidian) {
        strokeStyle = "#6d7a90";
        alpha = hoverId ? 0.08 : 0.24;
        lineWidth = 0.75;
      } else {
        strokeStyle = "#6983ad";
        alpha = hoverId ? 0.04 : 0.1;
        lineWidth = 0.7;
      }
      ctx.beginPath(); ctx.moveTo(na.s.x, na.s.y); ctx.lineTo(nb.s.x, nb.s.y);
      ctx.strokeStyle = strokeStyle;
      ctx.globalAlpha = alpha;
      ctx.lineWidth = lineWidth;
      ctx.stroke();
      ctx.globalAlpha = 1;

      if (edge.directed) {
        const arrowSize = Math.max(5.5, Math.min(9.5, 6.8 * Math.max(0.7, nb.s.k)));
        const arrowAlpha = hoverId ? Math.min(0.4, alpha + 0.1) : Math.min(0.9, alpha + 0.22);
        this._drawArrowhead(ctx, na.s.x, na.s.y, nb.s.x, nb.s.y, nb.r, arrowSize, strokeStyle, arrowAlpha);
      }

      const isCenterIncident = Boolean(!hoverId && this.centerId && (a === this.centerId || b === this.centerId));
      if (isCenterIncident && edge.relation && edge.relation !== "related") {
        labelEdges.push({ edge, sa: na.s, sb: nb.s });
      }
    }

    if (highlightEdges.length) {
      const hiColor = isObsidian ? "#a78bfa" : "#b5d0ff";
      ctx.strokeStyle = hiColor;
      ctx.globalAlpha = 0.95;
      ctx.lineWidth = isObsidian ? 2.0 : 2.5;
      for (const { edge, na, nb } of highlightEdges) {
        ctx.beginPath(); ctx.moveTo(na.s.x, na.s.y); ctx.lineTo(nb.s.x, nb.s.y); ctx.stroke();
        if (edge.directed) {
          const arrowSize = Math.max(7.5, Math.min(12, 8.8 * Math.max(0.75, nb.s.k)));
          this._drawArrowhead(ctx, na.s.x, na.s.y, nb.s.x, nb.s.y, nb.r, arrowSize, hiColor, 0.98);
        }
        if (edge.relation && edge.relation !== "related") {
          labelEdges.push({ edge, sa: na.s, sb: nb.s });
        }
      }
      ctx.globalAlpha = 1;
    }

    // Painter's order: draw farthest (+z) first and nearest (-z) last so foreground nodes paint on top and hit-test first.
    const ordered = [...projected].sort((a, b) => b.s.z - a.s.z);
    this.hit3 = [];
    const nodeLabels = [];
    const nodeCircles3 = [];
    for (const pt of ordered) {
      const node = nodeById.get(pt.id);
      if (!node) continue;
      const isRoot = pt.kind === "root";
      const isHovered = hoverId === pt.id;
      const isHoverNeighbor = Boolean(hoverNeighbors && hoverNeighbors.has(pt.id));
      const sharedCat = (!isHovered && hoverCatSet?.size) ? this._firstSharedCategory(node, hoverCatSet) : null;
      const isSharedCat = Boolean(sharedCat);
      const isDimmed = Boolean(hoverId && !isHovered && !isHoverNeighbor && !isSharedCat);

      const radius = pt.r;
      const color = isRoot ? (isObsidian ? "#a78bfa" : "#f0c66f") : this.getNodeColor(node);
      const sharedRingColor = isSharedCat ? this._getCategoryColor(sharedCat, color) : color;
      const depthAlpha = Math.max(0.42, Math.min(1, 1 - pt.s.z / 1200));
      const alpha = (isHovered || isHoverNeighbor) ? 1 : isSharedCat ? 0.96 : isDimmed ? Math.min(depthAlpha, 0.28) : depthAlpha;

      ctx.globalAlpha = alpha;
      if (isHovered) {
        ctx.beginPath();
        ctx.arc(pt.s.x, pt.s.y, radius + 4.5, 0, Math.PI * 2);
        ctx.strokeStyle = isObsidian ? "#c4b5fd" : "#ffffff";
        ctx.globalAlpha = 0.55;
        ctx.lineWidth = 2;
        ctx.stroke();
        ctx.globalAlpha = 1;
      } else if (isSharedCat && !isHoverNeighbor) {
        ctx.save();
        ctx.beginPath();
        ctx.arc(pt.s.x, pt.s.y, radius + 3.2, 0, Math.PI * 2);
        ctx.strokeStyle = sharedRingColor;
        ctx.shadowColor = sharedRingColor;
        ctx.shadowBlur = isObsidian ? 8 : 10;
        ctx.globalAlpha = isObsidian ? 0.65 : 0.72;
        ctx.lineWidth = isObsidian ? 1.5 : 1.75;
        ctx.stroke();
        ctx.restore();
        ctx.globalAlpha = alpha;
      }

      ctx.shadowColor = isHovered ? (isObsidian ? "#a78bfa" : "#ffffff") : (isSharedCat && !isHoverNeighbor ? sharedRingColor : color);
      ctx.shadowBlur = isDimmed
        ? 0
        : isHovered
          ? (isObsidian ? 14 : 20)
          : isHoverNeighbor
            ? (isObsidian ? 10 : 14)
            : isSharedCat
              ? (isObsidian ? 7 : 10)
              : isObsidian
                ? (isRoot ? 8 : 0)
                : (isRoot ? 26 : 10);

      ctx.beginPath(); ctx.arc(pt.s.x, pt.s.y, radius, 0, Math.PI * 2); ctx.fillStyle = color; ctx.fill(); ctx.shadowBlur = 0;
      ctx.strokeStyle = isHovered
        ? (isObsidian ? "#f5f3ff" : "#fff8ed")
        : isHoverNeighbor
          ? (isObsidian ? "#c4b5fd" : "#dceaff")
          : isSharedCat
            ? sharedRingColor
            : (isObsidian ? "#ffffff33" : "#d7e3f866");
      ctx.lineWidth = isHovered ? (isObsidian ? 2.2 : 2.8) : isHoverNeighbor ? (isObsidian ? 1.8 : 2.1) : isSharedCat ? (isObsidian ? 1.4 : 1.6) : (isObsidian ? 0.9 : 1);
      ctx.stroke(); ctx.globalAlpha = 1;

      const showText = hoverId
        ? (isHovered || isHoverNeighbor || isSharedCat || isRoot)
        : isObsidian
          ? (isRoot || pt.lvl === 1 || (pt.lvl === 2 && this.scale3 > 1.15))
          : (isRoot || pt.lvl === 1 || (pt.lvl === 2 && this.w3 > 760) || pt.kind === "external");

      if (this.showLabels && showText) {
        nodeLabels.push({
          id: pt.id,
          name: node.name,
          x: pt.s.x,
          y: pt.s.y,
          radius,
          priority: isHovered ? 5 : isHoverNeighbor ? 4 : isRoot ? 3 : isSharedCat ? 2 : pt.lvl === 1 ? 1 : 0,
          alpha: isDimmed ? 0.3 : (isSharedCat && !isHoverNeighbor ? 0.92 : 1),
          font: (isRoot && !isObsidian ? "bold 15px" : (isHovered || isRoot) ? "bold 13px" : isHoverNeighbor ? "600 12px" : isSharedCat ? "500 12px" : "12px") + " system-ui,sans-serif",
          color: isHovered
            ? "#ffffff"
            : isHoverNeighbor
              ? (isObsidian ? "#ede9fe" : "#f0f6ff")
              : isSharedCat
                ? (isObsidian ? "#d8e1f0" : "#e3efff")
                : isRoot
                  ? (isObsidian ? "#e9d5ff" : "#fff2c9")
                  : (isObsidian ? "#cfd6e3" : "#ecf2ff"),
        });
      }
      nodeCircles3.push({ id: pt.id, x: pt.s.x, y: pt.s.y, r: radius });
      this.hit3.push({ id: pt.id, x: pt.s.x, y: pt.s.y, r: Math.max(15, radius + 6) });
    }

    this._drawNodeLabels(ctx, nodeLabels, nodeCircles3, this.w3, this.h3, isObsidian);
    this._drawEdgeLabels(ctx, labelEdges, isObsidian);
  }

  _draw2D() {
    this._resizeIfNeeded();
    const g = this.ctx2;
    const isObsidian = this.graphStyle === "obsidian";
    g.clearRect(0, 0, this.w2, this.h2);
    if (!this.nodes.length) {
      if (isObsidian) {
        g.fillStyle = "#121418";
        g.fillRect(0, 0, this.w2, this.h2);
      }
      return;
    }

    if (isObsidian) {
      g.fillStyle = "#121418";
      g.fillRect(0, 0, this.w2, this.h2);
    } else {
      const bg = g.createRadialGradient(this.w2 * 0.5, this.h2 * 0.45, 50, this.w2 * 0.5, this.h2 * 0.5, Math.max(this.w2, this.h2) * 0.7);
      bg.addColorStop(0, "#152a47"); bg.addColorStop(1, "#081322");
      g.fillStyle = bg; g.fillRect(0, 0, this.w2, this.h2);
    }

    const amp = this._floatAmp();
    const t = performance.now() * 0.001;
    const screenPos = (id) => {
      const p = this.pts2.get(id);
      if (!p) return null;
      const isDragging = this.drag2?.kind === "node" && this.drag2.id === id;
      const seed = hashString(id) * 0.013;
      const ox = amp > 0 && !isDragging ? Math.sin(t * 0.65 + seed) * 8 * amp : 0;
      const oy = amp > 0 && !isDragging ? Math.cos(t * 0.57 + seed * 1.7) * 7 * amp : 0;
      return { x: this.w2 / 2 + this.pan2[0] + (p.x + ox) * this.zoom2, y: this.h2 / 2 + this.pan2[1] + (p.y + oy) * this.zoom2 };
    };

    const hoverId = this.hover2;
    const hoverNode = hoverId ? this.nodes.find((n) => n.id === hoverId) : null;
    const hoverCatSet = hoverNode ? this._nodeCategorySet(hoverNode) : null;
    const adj = this._adjacency();
    const hoverNeighbors = hoverId ? (adj.get(hoverId) || new Set()) : null;

    // Dashed enclosing circles for each connected component in 2D Atlas mode.
    const comps = this._components();
    for (const comp of comps) {
      const coords = comp.map((id) => screenPos(id)).filter(Boolean);
      if (!coords.length) continue;
      const cx = coords.reduce((s, p) => s + p.x, 0) / coords.length;
      const cy = coords.reduce((s, p) => s + p.y, 0) / coords.length;
      const r = Math.max(42, ...coords.map((p) => Math.hypot(p.x - cx, p.y - cy) + 24 * this.zoom2)) + 18;
      g.save();
      if (hoverId) g.globalAlpha = 0.45;
      g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2);
      if (isObsidian) {
        g.fillStyle = comp.includes(this.centerId) ? "#1d222c26" : "#181c2418"; g.fill();
        g.strokeStyle = comp.includes(this.centerId) ? "#4b556b44" : "#3a425438";
        g.lineWidth = 1; g.setLineDash([4, 6]); g.stroke();
      } else {
        g.fillStyle = comp.includes(this.centerId) ? "#253c5a18" : "#5867a60e"; g.fill();
        g.strokeStyle = comp.includes(this.centerId) ? "#698dc055" : "#6d7f9e50";
        g.lineWidth = 1; g.setLineDash([5, 7]); g.stroke();
      }
      g.restore();
    }

    const highlightEdges2 = [];
    const labelEdges2 = [];
    for (const edge of this.edges) {
      const { a, b } = edge;
      const pa = screenPos(a), pb = screenPos(b);
      if (!pa || !pb) continue;
      const rb = this._nodeRadius2D(b, adj, isObsidian);
      const isHoverIncident = Boolean(hoverId && (a === hoverId || b === hoverId));
      if (isHoverIncident) {
        highlightEdges2.push({ edge, pa, pb, rb });
        continue;
      }
      const hi = a === this.centerId || b === this.centerId;
      let strokeStyle;
      let alpha = 1;
      let lineWidth;
      if (hoverId) {
        alpha = 0.22;
        strokeStyle = isObsidian ? "#6d7a9055" : "#52719770";
        lineWidth = Math.max(0.6, 0.85 * this.zoom2);
      } else if (isObsidian) {
        strokeStyle = hi ? "#9aa7bd99" : "#6d7a9055";
        lineWidth = hi ? Math.max(1.0, 1.3 * this.zoom2) : Math.max(0.7, 0.9 * this.zoom2);
      } else {
        strokeStyle = hi ? "#98baff" : "#52719770";
        lineWidth = hi ? Math.max(1.3, 2 * this.zoom2) : Math.max(0.6, this.zoom2);
      }
      g.beginPath(); g.moveTo(pa.x, pa.y); g.lineTo(pb.x, pb.y);
      g.globalAlpha = alpha;
      g.strokeStyle = strokeStyle;
      g.lineWidth = lineWidth;
      g.stroke();
      g.globalAlpha = 1;

      if (edge.directed) {
        const arrowScale = Math.max(0.7, Math.min(1.25, this.zoom2));
        const arrowSize = Math.max(5.5, Math.min(10, 6.8 * arrowScale));
        const arrowColor = hoverId
          ? (isObsidian ? "#6d7a90" : "#527197")
          : isObsidian
            ? (hi ? "#9aa7bd" : "#6d7a90")
            : (hi ? "#98baff" : "#698bb8");
        const arrowAlpha = hoverId ? 0.25 : (hi ? 0.9 : 0.65);
        this._drawArrowhead(g, pa.x, pa.y, pb.x, pb.y, rb, arrowSize, arrowColor, arrowAlpha);
      }

      if (!hoverId && hi && edge.relation && edge.relation !== "related") {
        labelEdges2.push({ edge, sa: pa, sb: pb });
      }
    }

    if (highlightEdges2.length) {
      const hiColor = isObsidian ? "#a78bfa" : "#b5d0ff";
      g.strokeStyle = hiColor;
      g.globalAlpha = 0.95;
      g.lineWidth = isObsidian ? Math.max(1.6, 2.0 * this.zoom2) : Math.max(1.8, 2.4 * this.zoom2);
      const arrowScale = Math.max(0.75, Math.min(1.3, this.zoom2));
      const arrowSize = Math.max(7.5, Math.min(12.5, 8.8 * arrowScale));
      for (const { edge, pa, pb, rb } of highlightEdges2) {
        g.beginPath(); g.moveTo(pa.x, pa.y); g.lineTo(pb.x, pb.y); g.stroke();
        if (edge.directed) {
          this._drawArrowhead(g, pa.x, pa.y, pb.x, pb.y, rb, arrowSize, hiColor, 0.98);
        }
        if (edge.relation && edge.relation !== "related") {
          labelEdges2.push({ edge, sa: pa, sb: pb });
        }
      }
      g.globalAlpha = 1;
    }

    this.drawPoints2 = [];
    const nodeLabels = [];
    const nodePriority = (n) => {
      if (n.id === hoverId) return 4;
      if (hoverNeighbors && hoverNeighbors.has(n.id)) return 3;
      if (hoverCatSet?.size && this._firstSharedCategory(n, hoverCatSet)) return 2;
      if (n.id === this.centerId) return 1;
      return 0;
    };
    const ordered = [...this.nodes].sort((a, b) => nodePriority(a) - nodePriority(b));
    for (const n of ordered) {
      const p = screenPos(n.id);
      if (!p) continue;
      const selected = n.id === this.centerId;
      const linked = adj.get(this.centerId)?.has(n.id);
      const isHovered = n.id === hoverId;
      const isHoverNeighbor = Boolean(hoverNeighbors && hoverNeighbors.has(n.id));
      const sharedCat = (!isHovered && hoverCatSet?.size) ? this._firstSharedCategory(n, hoverCatSet) : null;
      const isSharedCat = Boolean(sharedCat);
      const isDimmed = Boolean(hoverId && !isHovered && !isHoverNeighbor && !isSharedCat);

      const r = this._nodeRadius2D(n.id, adj, isObsidian);
      const color = selected ? (isObsidian ? "#a78bfa" : "#ffcc75") : this.getNodeColor(n);
      const sharedRingColor = isSharedCat ? this._getCategoryColor(sharedCat, color) : color;
      const alpha = isDimmed ? 0.28 : (isSharedCat && !isHoverNeighbor ? 0.96 : 1);

      g.globalAlpha = alpha;
      if (isHovered) {
        g.beginPath();
        g.arc(p.x, p.y, r + 4.5, 0, Math.PI * 2);
        g.strokeStyle = isObsidian ? "#c4b5fd" : "#ffffff";
        g.globalAlpha = 0.55;
        g.lineWidth = 2;
        g.stroke();
        g.globalAlpha = 1;
      } else if (isSharedCat && !isHoverNeighbor) {
        g.save();
        g.beginPath();
        g.arc(p.x, p.y, r + 3.2, 0, Math.PI * 2);
        g.strokeStyle = sharedRingColor;
        g.shadowColor = sharedRingColor;
        g.shadowBlur = isObsidian ? 8 : 10;
        g.globalAlpha = isObsidian ? 0.65 : 0.72;
        g.lineWidth = isObsidian ? 1.5 : 1.75;
        g.stroke();
        g.restore();
        g.globalAlpha = alpha;
      }

      g.shadowColor = isHovered ? (isObsidian ? "#a78bfa" : "#ffffff") : (isSharedCat && !isHoverNeighbor ? sharedRingColor : color);
      g.shadowBlur = isDimmed
        ? 0
        : isHovered
          ? (isObsidian ? 14 : 18)
          : isHoverNeighbor
            ? (isObsidian ? 10 : 14)
            : isSharedCat
              ? (isObsidian ? 7 : 10)
              : isObsidian
                ? (selected ? 8 : 0)
                : (selected ? 24 : linked ? 11 : 4);

      g.beginPath(); g.arc(p.x, p.y, r, 0, Math.PI * 2); g.fillStyle = color; g.fill(); g.shadowBlur = 0;
      g.lineWidth = isHovered ? (isObsidian ? 2.2 : 2.6) : isHoverNeighbor ? (isObsidian ? 1.7 : 2) : isSharedCat ? (isObsidian ? 1.4 : 1.6) : selected ? (isObsidian ? 1.8 : 2.5) : (isObsidian ? 0.9 : 1);
      g.strokeStyle = isHovered
        ? (isObsidian ? "#f5f3ff" : "#fff")
        : isHoverNeighbor
          ? (isObsidian ? "#c4b5fd" : "#dceaff")
          : isSharedCat
            ? sharedRingColor
            : selected
              ? (isObsidian ? "#e9d5ff" : "#fff1c8")
              : (isObsidian ? "#ffffff33" : "#b8d4f5aa");
      g.stroke();

      const showLabel = hoverId
        ? (isHovered || isHoverNeighbor || isSharedCat || selected)
        : isObsidian
          ? (selected || linked || this.zoom2 > 0.82)
          : (this.zoom2 > 0.4 || selected);

      if (this.showLabels && showLabel) {
        nodeLabels.push({
          id: n.id,
          name: n.name,
          x: p.x,
          y: p.y,
          radius: r,
          priority: isHovered ? 5 : isHoverNeighbor ? 4 : selected ? 3 : isSharedCat ? 2 : linked ? 1 : 0,
          alpha: isDimmed ? 0.3 : (isSharedCat && !isHoverNeighbor ? 0.92 : 1),
          font: (selected && !isObsidian ? "bold 14px" : (isHovered || selected) ? "bold 13px" : isHoverNeighbor ? "600 12px" : isSharedCat ? "500 12px" : "12px") + " system-ui,sans-serif",
          color: isHovered
            ? "#ffffff"
            : isHoverNeighbor
              ? (isObsidian ? "#ede9fe" : "#f0f6ff")
              : isSharedCat
                ? (isObsidian ? "#d8e1f0" : "#e3efff")
                : selected
                  ? (isObsidian ? "#e9d5ff" : "#ffe7b5")
                  : (isObsidian ? "#cfd6e3" : "#edf4ff"),
        });
      }
      g.globalAlpha = 1;
      this.drawPoints2.push({ id: n.id, x: p.x, y: p.y, r });
    }

    this._drawNodeLabels(g, nodeLabels, this.drawPoints2, this.w2, this.h2, isObsidian);
    this._drawEdgeLabels(g, labelEdges2, isObsidian);
  }

  _loop() {
    const percent = Math.round(100 * (this.mode === "3d" ? this.scale3 : this.zoom2 / this.fitZoom2));
    if (percent !== this.lastZoomPercent) {
      this.lastZoomPercent = percent;
      this.onZoomChange?.(percent);
    }
    if (this.mode === "3d") this._draw3D();
    else this._draw2D();
    requestAnimationFrame(() => this._loop());
  }

  _bindEvents() {
    window.addEventListener("resize", () => this.resize());

    // --- 3D Canvas interactions: drag node to reposition (Shift for Z-depth), drag empty space to orbit, pinch to zoom ---
    const p3 = (e) => { const r = this.cv3d.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
    const hit3At = (x, y, slop = 0) => [...this.hit3].reverse().find((h) => Math.hypot(h.x - x, h.y - y) < h.r + slop)?.id || null;
    const pinchMetrics = (ptrMap) => {
      const [a, b] = [...ptrMap.values()];
      return {
        dist: Math.max(10, Math.hypot(a.x - b.x, a.y - b.y)),
        midX: (a.x + b.x) / 2,
        midY: (a.y + b.y) / 2,
      };
    };

    this.cv3d.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      try { this.cv3d.setPointerCapture(e.pointerId); } catch {}
      const p = p3(e);
      this.activePointers3.set(e.pointerId, p);
      this.hover3 = null;
      this.onHoverNode?.(null, null, true);

      if (this.activePointers3.size === 2) {
        if (this.drag3?.kind === "node" && this.drag3.moved) {
          const obj = this.renderData3?.points.find((x) => x.id === this.drag3.id);
          if (obj) this._savePos3(obj.id, obj.p);
        }
        this.drag3 = null;
        const m = pinchMetrics(this.activePointers3);
        this.pinch3 = { dist: m.dist, scale: this.scale3 };
        return;
      }
      if (this.activePointers3.size > 2) return;

      const touchSlop = e.pointerType === "touch" ? 8 : 0;
      const hitId = hit3At(p.x, p.y, touchSlop);
      this.cv3d.style.cursor = "grabbing";
      if (hitId && hitId !== this.centerId && this.renderData3) {
        const obj = this.renderData3.points.find((x) => x.id === hitId);
        if (obj) {
          const proj = this._project3(obj.p);
          this.drag3 = { kind: "node", id: hitId, pointerId: e.pointerId, pointerType: e.pointerType, x: p.x, y: p.y, start: [...obj.p], projectionScale: proj.k, moved: false, depth: e.shiftKey };
          return;
        }
      }
      this.drag3 = { kind: "orbit", pressedId: hitId || null, pointerId: e.pointerId, pointerType: e.pointerType, x: p.x, y: p.y, rx: this.rotX, ry: this.rotY, moved: false };
    });

    this.cv3d.addEventListener("pointermove", (e) => {
      const p = p3(e);
      if (this.activePointers3.has(e.pointerId)) {
        this.activePointers3.set(e.pointerId, p);
      }
      if (this.pinch3 && this.activePointers3.size >= 2) {
        const m = pinchMetrics(this.activePointers3);
        this.scale3 = clampZoom(this.pinch3.scale * (m.dist / this.pinch3.dist));
        return;
      }
      if (this.drag3 && this.drag3.pointerId === e.pointerId) {
        const dx = p.x - this.drag3.x, dy = p.y - this.drag3.y;
        const moveThreshold = this.drag3.pointerType === "touch" ? 8 : 4;
        if (Math.hypot(dx, dy) > moveThreshold) this.drag3.moved = true;
        if (this.drag3.kind === "node" && this.drag3.moved) {
          const obj = this.renderData3?.points.find((x) => x.id === this.drag3.id);
          if (obj) {
            const depthMode = e.shiftKey || this.drag3.depth;
            const delta = depthMode
              ? this._inverseScreenDelta(dx, 0, dy, this.drag3.projectionScale)
              : this._inverseScreenDelta(dx, dy, 0, this.drag3.projectionScale);
            obj.p = this.drag3.start.map((v, i) => Math.max(-470, Math.min(470, v + delta[i])));
            obj.dir = vecNorm(obj.p);
          }
        } else if (this.drag3.kind === "orbit") {
          this.rotY = this.drag3.ry + dx * 0.007;
          this.rotX = Math.max(-1.45, Math.min(1.45, this.drag3.rx + dy * 0.007));
        }
      } else if (!this.drag3 && e.pointerType !== "touch") {
        const id = hit3At(p.x, p.y);
        this.cv3d.style.cursor = id && id !== this.centerId ? "move" : id ? "pointer" : "grab";
        if (id !== this.hover3) {
          this.hover3 = id;
          this.onHoverNode?.(id, id ? this.getScreenPosition(id) : null, false);
        }
      }
    });

    this.cv3d.addEventListener("pointerup", (e) => {
      this.activePointers3.delete(e.pointerId);
      if (this.pinch3) {
        if (this.activePointers3.size < 2) this.pinch3 = null;
        return;
      }
      if (!this.drag3 || this.drag3.pointerId !== e.pointerId) return;
      const prev = this.drag3;
      this.drag3 = null;
      const p = p3(e);
      const touchSlop = e.pointerType === "touch" ? 8 : 0;
      const moveThreshold = prev.pointerType === "touch" ? 8 : 4;
      const upMoved = prev.moved || Math.hypot(p.x - prev.x, p.y - prev.y) > moveThreshold;
      const id = hit3At(p.x, p.y, touchSlop);
      this.cv3d.style.cursor = id && id !== this.centerId ? "move" : id ? "pointer" : "grab";
      if (prev.kind === "node" && upMoved) {
        const obj = this.renderData3?.points.find((x) => x.id === prev.id);
        if (obj) this._savePos3(obj.id, obj.p);
      } else if (!upMoved) {
        const targetId = prev.kind === "node" ? prev.id : prev.pressedId;
        if (targetId) this.onSelectNode?.(targetId);
      }
    });

    this.cv3d.addEventListener("pointercancel", (e) => {
      this.activePointers3.delete(e.pointerId);
      if (this.activePointers3.size < 2) this.pinch3 = null;
      if (this.drag3?.kind === "node" && this.drag3.moved) {
        const obj = this.renderData3?.points.find((x) => x.id === this.drag3.id);
        if (obj) this._savePos3(obj.id, obj.p);
      }
      this.drag3 = null;
      this.cv3d.style.cursor = "grab";
    });

    this.cv3d.addEventListener("pointerleave", () => {
      this.hover3 = null;
      this.onHoverNode?.(null, null, false);
    });

    this.cv3d.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.onHoverNode?.(null, null, true);
      this.zoom(Math.exp(-e.deltaY * 0.001));
    }, { passive: false });

    this.cv3d.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      const p = p3(e);
      const id = hit3At(p.x, p.y);
      this.onContextMenu?.({ nodeId: id, clientX: e.clientX, clientY: e.clientY });
    });

    // --- 2D Canvas interactions: drag node to move, drag empty space to pan, pinch to zoom ---
    const p2 = (e) => { const r = this.cv2d.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
    const hit2At = (x, y, slop = 0) => [...this.drawPoints2].reverse().find((h) => Math.hypot(h.x - x, h.y - y) < Math.max(13, h.r + 6) + slop)?.id || null;

    this.cv2d.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      try { this.cv2d.setPointerCapture(e.pointerId); } catch {}
      const p = p2(e);
      this.activePointers2.set(e.pointerId, p);
      this.hover2 = null;
      this.onHoverNode?.(null, null, true);

      if (this.activePointers2.size === 2) {
        this.drag2 = null;
        const m = pinchMetrics(this.activePointers2);
        this.pinch2 = { dist: m.dist, midX: m.midX, midY: m.midY, zoom: this.zoom2, pan: [...this.pan2] };
        return;
      }
      if (this.activePointers2.size > 2) return;

      const touchSlop = e.pointerType === "touch" ? 8 : 0;
      const id = hit2At(p.x, p.y, touchSlop);
      this.cv2d.style.cursor = "grabbing";
      this.drag2 = { kind: id ? "node" : "pan", id, pointerId: e.pointerId, pointerType: e.pointerType, x: p.x, y: p.y, pan: [...this.pan2], from: id ? { ...this.pts2.get(id) } : null, moved: false };
    });

    this.cv2d.addEventListener("pointermove", (e) => {
      const p = p2(e);
      if (this.activePointers2.has(e.pointerId)) {
        this.activePointers2.set(e.pointerId, p);
      }
      if (this.pinch2 && this.activePointers2.size >= 2) {
        const m = pinchMetrics(this.activePointers2);
        const nextZoom = clampZoom(this.pinch2.zoom * (m.dist / this.pinch2.dist), this.fitZoom2);
        const k = nextZoom / this.pinch2.zoom;
        this.zoom2 = nextZoom;
        this.pan2 = [
          m.midX - this.w2 / 2 - (this.pinch2.midX - this.w2 / 2 - this.pinch2.pan[0]) * k,
          m.midY - this.h2 / 2 - (this.pinch2.midY - this.h2 / 2 - this.pinch2.pan[1]) * k,
        ];
        return;
      }
      if (this.drag2 && this.drag2.pointerId === e.pointerId) {
        const dx = p.x - this.drag2.x, dy = p.y - this.drag2.y;
        const moveThreshold = this.drag2.pointerType === "touch" ? 8 : 4;
        if (Math.hypot(dx, dy) > moveThreshold) this.drag2.moved = true;
        if (this.drag2.kind === "pan") {
          this.pan2 = [this.drag2.pan[0] + dx, this.drag2.pan[1] + dy];
        } else if (this.drag2.moved) {
          const q = this.pts2.get(this.drag2.id);
          if (q) {
            q.x = this.drag2.from.x + dx / this.zoom2;
            q.y = this.drag2.from.y + dy / this.zoom2;
            this.moved2.set(this.drag2.id, { x: q.x, y: q.y });
          }
        }
      } else if (!this.drag2 && e.pointerType !== "touch") {
        const id = hit2At(p.x, p.y);
        this.cv2d.style.cursor = id ? "move" : "grab";
        if (id !== this.hover2) {
          this.hover2 = id;
          this.onHoverNode?.(id, id ? this.getScreenPosition(id) : null, false);
        }
      }
    });

    this.cv2d.addEventListener("pointerup", (e) => {
      this.activePointers2.delete(e.pointerId);
      if (this.pinch2) {
        if (this.activePointers2.size < 2) this.pinch2 = null;
        return;
      }
      if (!this.drag2 || this.drag2.pointerId !== e.pointerId) return;
      const prev = this.drag2;
      this.drag2 = null;
      const p = p2(e);
      const touchSlop = e.pointerType === "touch" ? 8 : 0;
      const moveThreshold = prev.pointerType === "touch" ? 8 : 4;
      const upMoved = prev.moved || Math.hypot(p.x - prev.x, p.y - prev.y) > moveThreshold;
      const id = hit2At(p.x, p.y, touchSlop);
      this.cv2d.style.cursor = id ? "move" : "grab";
      if (!upMoved && prev.kind === "node" && prev.id) this.onSelectNode?.(prev.id);
    });

    this.cv2d.addEventListener("pointercancel", (e) => {
      this.activePointers2.delete(e.pointerId);
      if (this.activePointers2.size < 2) this.pinch2 = null;
      this.drag2 = null;
      this.cv2d.style.cursor = "grab";
    });

    this.cv2d.addEventListener("pointerleave", () => {
      this.hover2 = null;
      this.onHoverNode?.(null, null, false);
    });

    this.cv2d.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.onHoverNode?.(null, null, true);
      const p = p2(e), old = this.zoom2, change = Math.exp(-e.deltaY * 0.001);
      this.zoom2 = clampZoom(this.zoom2 * change, this.fitZoom2);
      const k = this.zoom2 / old;
      this.pan2 = [p.x - this.w2 / 2 - (p.x - this.w2 / 2 - this.pan2[0]) * k, p.y - this.h2 / 2 - (p.y - this.h2 / 2 - this.pan2[1]) * k];
    }, { passive: false });

    this.cv2d.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      const p = p2(e);
      const id = hit2At(p.x, p.y);
      this.onContextMenu?.({ nodeId: id, clientX: e.clientX, clientY: e.clientY });
    });
  }
}
