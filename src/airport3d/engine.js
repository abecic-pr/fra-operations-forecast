// @ts-nocheck
// 3D airport renderer, ported from the design canvas artboard Airport3D.dc.html.
// WebGL where available, Canvas 2D otherwise. Data: public/airport3d/ (see scripts/airport3d/README.md).
const BASE = '/airport3d/';
// minimal stand-in for the canvas runtime's component base: state plus a change callback for React
class DCLogic {
  constructor(props) { this.props = props || {}; this.state = {}; this.onChange = null; }
  setState(patch, cb) { this.state = { ...this.state, ...(typeof patch === 'function' ? patch(this.state) : patch) }; if (this.onChange) this.onChange(); if (cb) cb(); }
}
export class Airport3DEngine extends DCLogic {
  constructor(props) {
    super(props);
    this.frameNo = 0;
    this.state = { field: 'terrain', level: 'all', hour: null, exag: 1, look: 'night', view: 'model', rain: true, clouds: true, loaded: false, drawn: false, error: null };
    this.scene = null;
  }
  componentDidMount() {
    this.alive = true;
    const start = () => {
      if (!this.alive) return;
      const canvas = this.host && this.host.querySelector('canvas');
      if (!canvas) { requestAnimationFrame(start); return; }
      this.boot(canvas);
    };
    start();
  }
  componentWillUnmount() { this.alive = false; if (this.raf) cancelAnimationFrame(this.raf); if (this.ro) this.ro.disconnect(); }
  fit() { // canvas follows its host; caches redraw at the new size
    const r = this.host.getBoundingClientRect(), dpr = this.dpr || Math.min(window.devicePixelRatio || 1, 2);
    this.VW = Math.max(320, Math.round(r.width)); this.VH = Math.max(240, Math.round(r.height));
    if (this.canvas) { this.canvas.width = Math.round(this.VW * dpr); this.canvas.height = Math.round(this.VH * dpr); }
    this.terrKey = ''; this.cloudKey = ''; this.panels = null;
    if (!this.ro && typeof ResizeObserver === 'function') { this.ro = new ResizeObserver(() => { if (this.canvas && (Math.round(this.host.getBoundingClientRect().width) !== this.VW || Math.round(this.host.getBoundingClientRect().height) !== this.VH)) this.fit(); }); this.ro.observe(this.host); }
  }

  boot(canvas) {
    this.canvas = canvas;
    const img = new Image();
    const bldP = fetch(BASE + 'fra3d-buildings.json').then(r => r.ok ? r.json() : null).catch(() => null);
    const sceneP = fetch(BASE + 'fra3d-scene.json').then(r => { if (!r.ok) throw new Error('scene missing'); return r.json(); });
    sceneP.then(scene => {
      if (!this.alive) return;
      this.scene = scene; this.prepare();
      const now = Date.parse(scene.wind.fetched_at.replace(/Z$/, ':00Z'));
      let best = 0, bd = Infinity;
      scene.wind.times.forEach((t, i) => { const d = Math.abs(Date.parse(t.replace(/Z$/, ':00Z')) - now); if (d < bd) { bd = d; best = i; } });
      let gl = null;
      try { gl = canvas.getContext('webgl', { antialias: true, alpha: true, premultipliedAlpha: true }); } catch (e) { gl = null; }
      const ctx = gl ? null : canvas.getContext('2d');
      this.setState({ loaded: true, hour: this.state.hour ?? best, mode: gl ? 'webgl' : 'canvas2d',
        error: gl || ctx ? null : 'This browser cannot draw the 3D view. Wind profile and time still work.' });
      if (!gl && !ctx) return;
      this.gl = gl; this.ctx = ctx;
      const dpr = Math.min(window.devicePixelRatio || 1, 2); this.dpr = dpr;
      this.fit();
      // fetched like the scene data: plain <img src> paths do not reach the project's files here
      fetch(BASE + 'fra3d-sat.jpg').then(r => { if (!r.ok) throw new Error('image missing (' + r.status + ')'); return r.blob(); })
        .then(b => typeof createImageBitmap === 'function' ? createImageBitmap(b) : new Promise((res, rej) => { img.onload = () => res(img); img.onerror = () => rej(new Error('image missing')); img.src = URL.createObjectURL(b); }))
        .then(image => bldP.then(b => { if (!this.alive) return; this.image = image; this.decodeBuildings(b); if (gl) this.setup(); else this.setup2d(); this.setState({ drawn: true }); }))
        .catch(e => this.setState({ error: 'Satellite image could not be loaded (' + e.message + ').' }));
    }).catch(e => this.setState({ error: 'Data could not be loaded (' + e.message + ').' }));
  }

  // ---------- math ----------
  static persp(f, a, n, fa) { const t = 1 / Math.tan(f / 2), nf = 1 / (n - fa); return [t / a,0,0,0, 0,t,0,0, 0,0,(fa + n) * nf,-1, 0,0,2 * fa * n * nf,0]; }
  static look(e, c, u) {
    let z = [e[0]-c[0], e[1]-c[1], e[2]-c[2]]; let l = Math.hypot(...z); z = z.map(v => v / l);
    let x = [u[1]*z[2]-u[2]*z[1], u[2]*z[0]-u[0]*z[2], u[0]*z[1]-u[1]*z[0]]; l = Math.hypot(...x); x = x.map(v => v / l);
    const y = [z[1]*x[2]-z[2]*x[1], z[2]*x[0]-z[0]*x[2], z[0]*x[1]-z[1]*x[0]];
    return [x[0],y[0],z[0],0, x[1],y[1],z[1],0, x[2],y[2],z[2],0, -(x[0]*e[0]+x[1]*e[1]+x[2]*e[2]), -(y[0]*e[0]+y[1]*e[1]+y[2]*e[2]), -(z[0]*e[0]+z[1]*e[1]+z[2]*e[2]), 1];
  }
  static mul(a, b) { const o = new Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) { let s = 0; for (let k = 0; k < 4; k++) s += a[k * 4 + j] * b[i * 4 + k]; o[i * 4 + j] = s; } return o; }

  // ---------- scene ----------
  prepare() {
    const s = this.scene;
    const [NX, NY] = s.grid; this.NX = NX; this.NY = NY;
    this.W = s.extent_m[0] / 1000; this.H = s.extent_m[1] / 1000;
    const bin = atob(s.height_dm_b64), bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const dm = new Uint16Array(bytes.buffer); this.hgt = new Float32Array(dm.length);
    for (let i = 0; i < dm.length; i++) this.hgt[i] = s.height_base_m + dm[i] / 10;
    this.ref = 100; // metres; airport level sits near 0
    this.exag = this.state.exag;
    this.ll = (lon, lat) => [((lon - s.bounds.lon[0]) / (s.bounds.lon[1] - s.bounds.lon[0]) - .5) * this.W, (.5 - (lat - s.bounds.lat[0]) / (s.bounds.lat[1] - s.bounds.lat[0])) * this.H];
    this.center = this.ll(8.556, 50.033);
  }
  decodeBuildings(d) { // int16 stream: n, height dm, base dm, then n x/z pairs in metres; biggest first
    this.blds = []; this.bldInfo = d;
    if (!d || !d.data_b64) return;
    const bin = atob(d.data_b64), bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const a = new Int16Array(bytes.buffer);
    for (let k = 0; k < a.length;) {
      const n = a[k], ring = []; let cx = 0, cz = 0, ar = 0;
      for (let i = 0; i < n; i++) { const x = a[k + 3 + i * 2] / 1000, z = a[k + 4 + i * 2] / 1000; ring.push([x, z]); cx += x; cz += z; }
      cx /= n; cz /= n;
      for (let i = 0; i < n; i++) { const p = ring[i], q = ring[(i + 1) % n]; ar += p[0] * q[1] - q[0] * p[1]; }
      const r = Math.max(...ring.map(([x, z]) => Math.hypot(x - cx, z - cz)));
      this.blds.push({ ring, h: a[k + 1] / 10, base: a[k + 2] / 10, cx, cz, r, sgn: ar > 0 ? 1 : -1 });
      k += 3 + n * 2;
    }
  }
  wallNormal(b, i) { // outward horizontal normal of wall i
    const p = b.ring[i], q = b.ring[(i + 1) % b.ring.length]; let nx = (q[1] - p[1]) * -b.sgn, nz = (q[0] - p[0]) * b.sgn; const l = Math.hypot(nx, nz) || 1;
    return [nx / l, nz / l];
  }
  views() {
    const c = this.center;
    return {
      airport: { label: 'Airport', az: -0.62, el: .28, dist: 4.4, t: c },
      terminal: { label: 'Terminal 1', az: -0.9, el: .26, dist: 1.5, t: this.ll(8.5705, 50.0500) },
      rwy18: { label: 'Runway 18', az: 0.55, el: .3, dist: 3.2, t: this.ll(8.5300, 50.0200) },
      skyline: { label: 'Skyline', az: -0.7, el: .13, dist: 3.4, t: this.ll(8.6640, 50.1105) },
      model: { label: 'Whole model', az: -0.62, el: .5, dist: 24, t: [0, 0] },
    };
  }
  setup() {
    const gl = this.gl;
    this.idxType = gl.getExtension('OES_element_index_uint') ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT;
    if (this.idxType === gl.UNSIGNED_SHORT) this.decimate(65535);
    const NX = this.NX, NY = this.NY;
    const sh = (src, type) => { const o = gl.createShader(type); gl.shaderSource(o, src); gl.compileShader(o); if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(o)); return o; };
    const prog = (v, f) => { const p = gl.createProgram(); gl.attachShader(p, sh(v, gl.VERTEX_SHADER)); gl.attachShader(p, sh(f, gl.FRAGMENT_SHADER)); gl.linkProgram(p); return p; };
    this.pTer = prog(`attribute vec3 p;attribute vec3 n;attribute vec2 t;uniform mat4 m;varying vec2 vt;varying vec3 vn;varying vec3 vp;void main(){vt=t;vn=n;vp=p;gl_Position=m*vec4(p,1.);}`,
      `precision mediump float;uniform sampler2D s;uniform vec3 L;uniform vec3 eye;uniform float night;uniform vec2 fo;varying vec2 vt;varying vec3 vn;varying vec3 vp;
       void main(){vec3 c=texture2D(s,vt).rgb;float g=dot(c,vec3(.3,.59,.11));vec3 nc=mix(vec3(g),c,.45)*vec3(.62,.72,.78)*.62;c=mix(c*1.02,nc,night);
       float d=max(dot(normalize(vn),L),0.);c*=.34+1.05*d;
       vec2 f=abs(fract(vp.xz+.5)-.5);float gr=1.-smoothstep(0.,.012,min(f.x,f.y));c+=gr*.05*night;
       float fog=smoothstep(fo.x,fo.y,distance(eye,vp));c=mix(c,vec3(.04,.06,.07),fog*.85);gl_FragColor=vec4(c,1.);}`);
    this.pBld = prog(`attribute vec3 p;attribute float s;uniform mat4 m;varying float vs;varying vec3 vp;void main(){vs=s;vp=p;gl_Position=m*vec4(p,1.);}`,
      `precision mediump float;uniform vec3 eye;uniform float night;uniform vec2 fo;varying float vs;varying vec3 vp;
       void main(){vec3 c=mix(vec3(.80,.80,.78),vec3(.52,.58,.63),night)*vs;float fog=smoothstep(fo.x,fo.y,distance(eye,vp));c=mix(c,vec3(.04,.06,.07),fog*.85);gl_FragColor=vec4(c,1.);}`);
    this.pCol = prog(`attribute vec3 p;attribute vec4 c;uniform mat4 m;varying vec4 vc;void main(){vc=c;gl_Position=m*vec4(p,1.);}`,
      `precision mediump float;varying vec4 vc;void main(){gl_FragColor=vc;}`);
    // terrain mesh: positions/normals rebuilt per exaggeration, indices and uv fixed
    this.tPos = gl.createBuffer(); this.tNor = gl.createBuffer(); this.tUv = gl.createBuffer(); this.tIdx = gl.createBuffer();
    const uv = new Float32Array(NX * NY * 2);
    for (let j = 0; j < NY; j++) for (let i = 0; i < NX; i++) { uv[(j * NX + i) * 2] = i / (NX - 1); uv[(j * NX + i) * 2 + 1] = j / (NY - 1); }
    gl.bindBuffer(gl.ARRAY_BUFFER, this.tUv); gl.bufferData(gl.ARRAY_BUFFER, uv, gl.STATIC_DRAW);
    const idx = new (this.idxType === gl.UNSIGNED_INT ? Uint32Array : Uint16Array)((NX - 1) * (NY - 1) * 6); let k = 0;
    for (let j = 0; j < NY - 1; j++) for (let i = 0; i < NX - 1; i++) { const a = j * NX + i, b = a + 1, c = a + NX, d = c + 1; idx.set([a, c, b, b, c, d], k); k += 6; }
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.tIdx); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW); this.tCount = idx.length;
    const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, this.image);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    this.tex = tex;
    this.gPos = gl.createBuffer(); this.gIdx = gl.createBuffer(); this.bBuf = gl.createBuffer(); this.rBuf = gl.createBuffer(); this.pBuf = gl.createBuffer();
    this.builtExag = null;
    this.particles();
    this.resetCamera(); this.drops();
    this.controls();
    this.labels();
    const loop = () => { if (!this.alive) return; this.frame(); this.raf = requestAnimationFrame(loop); };
    loop();
  }
  decimate(maxVerts) { // keep every f-th height so the mesh fits 16-bit indices
    let f = 1; while (Math.ceil(this.NX / f) * Math.ceil(this.NY / f) > maxVerts) f++;
    if (f === 1) return;
    const nx = Math.floor((this.NX - 1) / f) + 1, ny = Math.floor((this.NY - 1) / f) + 1, h = new Float32Array(nx * ny);
    for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) h[j * nx + i] = this.hgt[j * f * this.NX + i * f];
    this.W = this.W * (nx - 1) * f / (this.NX - 1); this.H = this.H * (ny - 1) * f / (this.NY - 1);
    this.NX = nx; this.NY = ny; this.hgt = h;
  }
  ground(x, z) { // terrain height in metres at local km
    const fi = (x / this.W + .5) * (this.NX - 1), fj = (z / this.H + .5) * (this.NY - 1);
    const i = Math.max(0, Math.min(this.NX - 2, Math.floor(fi))), j = Math.max(0, Math.min(this.NY - 2, Math.floor(fj)));
    const a = Math.min(1, Math.max(0, fi - i)), b = Math.min(1, Math.max(0, fj - j)), h = this.hgt, N = this.NX;
    return (h[j*N+i] * (1-a) + h[j*N+i+1] * a) * (1-b) + (h[(j+1)*N+i] * (1-a) + h[(j+1)*N+i+1] * a) * b;
  }
  y(hm) { return (hm - this.ref) / 1000 * this.exag; }
  slabWalls(step) { // the terrain block's four sides, like an architectural model base
    const NX = this.NX, NY = this.NY, h = this.hgt, X = i => (i / (NX - 1) - .5) * this.W, Z = j => (j / (NY - 1) - .5) * this.H, yb = this.y(this.ref) - .45;
    const run = (n, f) => { const o = []; for (let k = 0; k < n; k += step) o.push(f(k)); o.push(f(n - 1)); return o; };
    return [
      { n: [0, -1], k: .8, top: run(NX, i => [X(i), this.y(h[i]), Z(0)]) },
      { n: [0, 1], k: 1, top: run(NX, i => [X(i), this.y(h[(NY - 1) * NX + i]), Z(NY - 1)]) },
      { n: [-1, 0], k: .9, top: run(NY, j => [X(0), this.y(h[j * NX]), Z(j)]) },
      { n: [1, 0], k: .7, top: run(NY, j => [X(NX - 1), this.y(h[j * NX + NX - 1]), Z(j)]) },
    ].map(w => ({ ...w, yb }));
  }
  build() {
    const gl = this.gl, NX = this.NX, NY = this.NY, e = this.exag;
    const pos = new Float32Array(NX * NY * 3), nor = new Float32Array(NX * NY * 3);
    const dx = this.W / (NX - 1), dz = this.H / (NY - 1);
    for (let j = 0; j < NY; j++) for (let i = 0; i < NX; i++) {
      const o = (j * NX + i) * 3, h = this.hgt;
      pos[o] = (i / (NX - 1) - .5) * this.W; pos[o + 1] = this.y(h[j * NX + i]); pos[o + 2] = (j / (NY - 1) - .5) * this.H;
      const hl = h[j * NX + Math.max(0, i - 1)], hr = h[j * NX + Math.min(NX - 1, i + 1)], hu = h[Math.max(0, j - 1) * NX + i], hd = h[Math.min(NY - 1, j + 1) * NX + i];
      const nx = -(hr - hl) / 1000 * e / (2 * dx), nz = -(hd - hu) / 1000 * e / (2 * dz), l = Math.hypot(nx, 1, nz);
      nor[o] = nx / l; nor[o + 1] = 1 / l; nor[o + 2] = nz / l;
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, this.tPos); gl.bufferData(gl.ARRAY_BUFFER, pos, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.tNor); gl.bufferData(gl.ARRAY_BUFFER, nor, gl.STATIC_DRAW);
    // buildings (20 m, no measured heights) and runways, as coloured triangles
    const tri = [], push = (p, c) => { tri.push(p[0], p[1], p[2], c[0], c[1], c[2], c[3]); };
    const L = [.62, .42, .5];
    for (const t of (this.blds && this.blds.length ? [] : this.scene.terminals)) {
      const ring = t.ring.slice(0, -1).map(([x, z]) => [x / 1000, z / 1000]);
      if (ring.length < 3) continue;
      const base = t.ground_m ?? Math.min(...ring.map(([x, z]) => this.ground(x, z))), y0 = this.y(base) - .02, y1 = this.y(base + (t.height_m ?? 10));
      for (let i = 0; i < ring.length; i++) {
        const a = ring[i], b = ring[(i + 1) % ring.length]; let nx = b[1] - a[1], nz = -(b[0] - a[0]); const l = Math.hypot(nx, nz) || 1;
        const sh = .5 + .4 * Math.abs((nx * L[0] + nz * L[2]) / l), c = [.42 * sh, .46 * sh, .5 * sh, 1];
        push([a[0], y0, a[1]], c); push([b[0], y0, b[1]], c); push([b[0], y1, b[1]], c);
        push([a[0], y0, a[1]], c); push([b[0], y1, b[1]], c); push([a[0], y1, a[1]], c);
      }
      for (const [a, b, c] of this.earcut(ring)) { const col = [.6, .64, .67, 1]; push([a[0], y1, a[1]], col); push([b[0], y1, b[1]], col); push([c[0], y1, c[1]], col); }
    }
    for (const r of this.scene.runways) {
      const [p, q] = [r.pts[0], r.pts[r.pts.length - 1]].map(([x, z]) => [x / 1000, z / 1000]);
      const dxr = q[0] - p[0], dzr = q[1] - p[1], len = Math.hypot(dxr, dzr), w = .03, ox = -dzr / len * w, oz = dxr / len * w;
      const n = 24, c = r.ref === '18' ? [.95, .82, .45, .9] : [.92, .95, .96, .78];
      for (let i = 0; i < n; i++) {
        const s0 = i / n, s1 = (i + 1) / n, P = s => [p[0] + dxr * s, p[1] + dzr * s], A = P(s0), B = P(s1);
        const ya = this.y(this.ground(A[0], A[1])) + .004, yb = this.y(this.ground(B[0], B[1])) + .004;
        push([A[0] + ox, ya, A[1] + oz], c); push([A[0] - ox, ya, A[1] - oz], c); push([B[0] + ox, yb, B[1] + oz], c);
        push([A[0] - ox, ya, A[1] - oz], c); push([B[0] - ox, yb, B[1] - oz], c); push([B[0] + ox, yb, B[1] + oz], c);
      }
    }
    for (const w of this.slabWalls(4)) { const c = [w.k * .16, w.k * .19, w.k * .2, 1];
      for (let i = 0; i < w.top.length - 1; i++) { const a = w.top[i], b = w.top[i + 1];
        push(a, c); push([a[0], w.yb, a[2]], c); push([b[0], w.yb, b[2]], c); push(a, c); push([b[0], w.yb, b[2]], c); push(b, c); } }
    { const [mx, mz] = this.center, y0 = this.y(this.ground(mx, mz)), y1 = this.y(this.ground(mx, mz) + 180), w = .004, c = [1, 1, 1, .55];
      for (const [ox, oz] of [[w, 0], [0, w]]) { push([mx - ox, y0, mz - oz], c); push([mx + ox, y0, mz + oz], c); push([mx + ox, y1, mz + oz], c); push([mx - ox, y0, mz - oz], c); push([mx + ox, y1, mz + oz], c); push([mx - ox, y1, mz - oz], c); } }
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(tri), gl.STATIC_DRAW); this.bCount = tri.length / 7;
    // buildings: x, y, z, shade per vertex; walls get their own corners so each face is flat-shaded
    const big = this.idxType === gl.UNSIGNED_INT, Lh = [-.62 / Math.hypot(.62, .5), -.5 / Math.hypot(.62, .5)];
    let nv = 0; const gp = [], ix = [];
    for (const b of this.blds || []) {
      const n = b.ring.length; if (!big && nv + n * 5 > 65535) break;
      const y0 = this.y(b.base) - .002, y1 = this.y(b.base + b.h);
      for (let i = 0; i < n; i++) { const p = b.ring[i], q = b.ring[(i + 1) % n], [nx, nz] = this.wallNormal(b, i), sh = .42 + .5 * Math.max(0, nx * Lh[0] + nz * Lh[1]);
        gp.push(p[0], y0, p[1], sh * .8, q[0], y0, q[1], sh * .8, q[0], y1, q[1], sh, p[0], y1, p[1], sh); ix.push(nv, nv + 1, nv + 2, nv, nv + 2, nv + 3); nv += 4; }
      const top = nv; for (const p of b.ring) { gp.push(p[0], y1, p[1], 1); nv++; }
      const idxOf = new Map(b.ring.map((p, i) => [p, i]));
      for (const t of this.earcut(b.ring)) for (const p of t) ix.push(top + idxOf.get(p));
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, this.gPos); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(gp), gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.gIdx); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, big ? new Uint32Array(ix) : new Uint16Array(ix), gl.STATIC_DRAW); this.gCount = ix.length;
    this.builtExag = e;
  }
  earcut(pts) { // simple ear clipping for small building outlines
    const area = pts.reduce((s, p, i) => { const q = pts[(i + 1) % pts.length]; return s + p[0] * q[1] - q[0] * p[1]; }, 0);
    const v = pts.map((_, i) => i); if (area < 0) v.reverse();
    const out = [], cross = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
    const inside = (p, a, b, c) => cross(a, b, p) >= 0 && cross(b, c, p) >= 0 && cross(c, a, p) >= 0;
    let guard = 0;
    while (v.length > 3 && guard++ < 5000) {
      let cut = false;
      for (let i = 0; i < v.length; i++) {
        const a = pts[v[(i + v.length - 1) % v.length]], b = pts[v[i]], c = pts[v[(i + 1) % v.length]];
        if (cross(a, b, c) <= 0) continue;
        if (v.some(k => { const p = pts[k]; return p !== a && p !== b && p !== c && inside(p, a, b, c); })) continue;
        out.push([a, b, c]); v.splice(i, 1); cut = true; break;
      }
      if (!cut) break;
    }
    if (v.length === 3) out.push(v.map(k => pts[k]));
    return out;
  }

  // ---------- wind ----------
  wx(key, x, z, hour) { // bilinear value of a weather field at local km; null where the model has none
    const w = this.scene && this.scene.weather; if (!w || !w[key]) return null;
    const nx = w.nx, ny = w.ny, h = hour ?? this.state.hour ?? 0, arr = w[key];
    const fi = Math.min(nx - 1.001, Math.max(0, (x / this.W + .5) * (nx - 1))), fj = Math.min(ny - 1.001, Math.max(0, (.5 - z / this.H) * (ny - 1)));
    const i = Math.floor(fi), j = Math.floor(fj), a = fi - i, b = fj - j, base = h * nx * ny, g = (ii, jj) => arr[base + jj * nx + ii];
    const v = [g(i, j), g(i + 1, j), g(i, j + 1), g(i + 1, j + 1)];
    if (v.some(q => q == null)) { const n = v.filter(q => q != null); return n.length >= 2 ? n.reduce((t, q) => t + q, 0) / n.length : null; }
    return (v[0] * (1 - a) + v[1] * a) * (1 - b) + (v[2] * (1 - a) + v[3] * a) * b;
  }
  cloudBase(x, z) { const c = this.wx('ceiling_m', x, z); return c == null ? null : Math.max(60, c - this.ground(x, z)); } // metres above ground
  drops() {
    this.ND = this.gl ? 2600 : 1400;
    this.dx = new Float32Array(this.ND); this.dz = new Float32Array(this.ND); this.dy = new Float32Array(this.ND); this.dTop = new Float32Array(this.ND);
    this.dOn = new Uint8Array(this.ND); this.dSnow = new Uint8Array(this.ND);
    for (let i = 0; i < this.ND; i++) this.dropSpawn(i, true);
  }
  dropSpawn(i, init) { // more drops where the model has more precipitation; 1.5 mm/h fills the pool
    const R = this.cam ? Math.min(Math.max(this.cam.dist * .9, 1.2), this.W / 2) : this.W / 2, cx = this.cam ? this.cam.tx : 0, cz = this.cam ? this.cam.tz : 0;
    const x = Math.max(-this.W / 2, Math.min(this.W / 2, cx + (Math.random() - .5) * 2 * R)), z = Math.max(-this.H / 2, Math.min(this.H / 2, cz + (Math.random() - .5) * 2 * R * .8));
    const p = this.wx('precip_mmh', x, z) || 0, sn = this.wx('snow_mmh', x, z) || 0;
    this.dx[i] = x; this.dz[i] = z; this.dOn[i] = this.state.rain && p >= .05 && Math.random() < Math.min(1, p / 1.5) ? 1 : 0;
    this.dSnow[i] = p > 0 && Math.random() < sn / p ? 1 : 0;
    const top = Math.min(this.cloudBase(x, z) ?? 900, 1500); this.dTop[i] = top; this.dy[i] = init ? Math.random() * top : top;
  }
  dropsStep() { // falling speed is for the eye, not to scale; drift follows the 10 m wind
    if (!this.ND) return;
    for (let i = 0; i < this.ND; i++) {
      const snow = this.dSnow[i]; this.dy[i] -= snow ? 1.6 : 10;
      if (this.dOn[i]) { const [u, v] = this.wind(this.dx[i], this.dz[i], 10), f = (snow ? .00035 : .00012); this.dx[i] += u * f; this.dz[i] += v * f; }
      if (this.dy[i] <= 0) this.dropSpawn(i, false);
    }
  }
  noise(x, z) { // smooth value noise in [0, 1], fixed pattern
    const h = (i, j) => { const n = Math.sin(i * 127.1 + j * 311.7) * 43758.5453; return n - Math.floor(n); };
    const o = (f) => { const X = x * f, Z = z * f, i = Math.floor(X), j = Math.floor(Z), a = X - i, b = Z - j, sa = a * a * (3 - 2 * a), sb = b * b * (3 - 2 * b);
      return (h(i, j) * (1 - sa) + h(i + 1, j) * sa) * (1 - sb) + (h(i, j + 1) * (1 - sa) + h(i + 1, j + 1) * sa) * sb; };
    return o(.35) * .6 + o(.9) * .3 + o(2.2) * .1;
  }
  cloudCells() { // cloud-base sheet on a 64 x 50 grid; opacity from low and mid cloud cover, broken up by a fixed noise pattern
    const out = [], NXc = 64, NYc = 50;
    if (!this.state.clouds || !this.scene.weather) return out;
    for (let j = 0; j < NYc; j++) for (let i = 0; i < NXc; i++) {
      const xs = [i, i + 1].map(k => (k / NXc - .5) * this.W), zs = [j, j + 1].map(k => (k / NYc - .5) * this.H), cx = (xs[0] + xs[1]) / 2, cz = (zs[0] + zs[1]) / 2;
      const base = this.cloudBase(cx, cz); if (base == null) continue;
      const cov = Math.max(this.wx('clcl', cx, cz) || 0, (this.wx('clcm', cx, cz) || 0) * .6) / 100; if (cov < .2) continue;
      const corner = (x, z) => { const b = this.cloudBase(x, z) ?? base; return [x, this.y(this.ground(x, z) + b), z]; };
      const nz = Math.max(0, (this.noise(cx, cz) - (1 - cov) * .7 - .25) * 2.2); if (nz < .04) continue;
      out.push({ p: [corner(xs[0], zs[0]), corner(xs[1], zs[0]), corner(xs[1], zs[1]), corner(xs[0], zs[1])], a: Math.min(.42, .05 + .34 * nz) * Math.min(1, cov + .2), c: [cx, this.y(this.ground(cx, cz) + base), cz] });
    }
    return out;
  }
  field() { return this.state.field === 'terrain' && this.scene.wind_terrain ? this.scene.wind_terrain : this.scene.wind; }
  wind(x, z, agl) {
    const w = this.field(), nx = w.nx, ny = w.ny, lv = w.levels_m, h = this.state.hour ?? 0;
    const fi = Math.min(nx - 1.001, Math.max(0, (x / this.W + .5) * (nx - 1))), fj = Math.min(ny - 1.001, Math.max(0, (.5 - z / this.H) * (ny - 1)));
    const i = Math.floor(fi), j = Math.floor(fj), a = fi - i, b = fj - j;
    const at = (L) => { const base = (h * lv.length + L) * nx * ny; const g = (arr, ii, jj) => arr[base + jj * nx + ii];
      const f = arr => (g(arr, i, j) * (1 - a) + g(arr, i + 1, j) * a) * (1 - b) + (g(arr, i, j + 1) * (1 - a) + g(arr, i + 1, j + 1) * a) * b;
      return [f(w.u), f(w.v)]; };
    let L = 0; while (L < lv.length - 2 && agl > lv[L + 1]) L++;
    const t = Math.max(0, Math.min(1, (agl - lv[L]) / (lv[L + 1] - lv[L]))), p = at(L), q = at(L + 1);
    return [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t];
  }
  particles() {
    this.N = this.N || 2600; this.T = this.T || 14;
    this.px = new Float32Array(this.N); this.pz = new Float32Array(this.N); this.pa = new Float32Array(this.N); this.age = new Float32Array(this.N);
    this.trail = new Float32Array(this.N * this.T * 3); this.spd = new Float32Array(this.N);
    for (let i = 0; i < this.N; i++) this.spawn(i, true);
  }
  spawn(i, init) {
    const lv = this.scene.wind.levels_m, sel = this.state.level;
    this.px[i] = (Math.random() - .5) * this.W * .98; this.pz[i] = (Math.random() - .5) * this.H * .98;
    this.pa[i] = sel === 'all' ? lv[Math.floor(Math.random() * lv.length)] + (Math.random() - .5) * 14 : Number(sel) + (Math.random() - .5) * 8;
    this.pa[i] = Math.max(6, this.pa[i]);
    this.age[i] = init ? Math.random() * 220 : 0;
    const y = this.y(this.ground(this.px[i], this.pz[i]) + this.pa[i]);
    for (let k = 0; k < this.T; k++) this.trail.set([this.px[i], y, this.pz[i]], (i * this.T + k) * 3);
  }
  static color(kt) {
    const st = [[0, [48, 155, 191]], [10, [77, 179, 154]], [20, [224, 191, 93]], [30, [219, 115, 125]], [40, [153, 104, 190]]];
    if (kt >= 40) return st[4][1].map(v => v / 255);
    let k = 0; while (kt > st[k + 1][0]) k++;
    const t = (kt - st[k][0]) / 10; return st[k][1].map((v, n) => (v + (st[k + 1][1][n] - v) * t) / 255);
  }

  // ---------- camera and input ----------
  resetCamera(id) { const v = this.views()[id || this.state.view] || this.views().airport; this.cam = { az: v.az, el: v.el, dist: v.dist, tx: v.t[0], tz: v.t[1] }; }
  fogRange() { const d = this.cam ? this.cam.dist : 9; return [d + 4, d * 2 + 20]; }
  controls() {
    const c = this.canvas; let drag = null;
    c.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey }; c.setPointerCapture(e.pointerId); c.style.cursor = 'grabbing'; });
    c.addEventListener('pointermove', e => {
      if (!drag) return; const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY;
      if (drag.pan) { const s = this.cam.dist / this.VH, ca = Math.cos(this.cam.az), sa = Math.sin(this.cam.az);
        this.cam.tx -= (dx * ca - dy * sa) * s * 1.4; this.cam.tz -= (dx * sa + dy * ca) * s * 1.4; }
      else { this.cam.az -= dx * .006; this.cam.el = Math.max(.05, Math.min(1.45, this.cam.el + dy * .005)); }
    });
    const up = () => { drag = null; c.style.cursor = 'grab'; };
    c.addEventListener('pointerup', up); c.addEventListener('pointercancel', up);
    c.addEventListener('contextmenu', e => e.preventDefault());
    c.addEventListener('wheel', e => { e.preventDefault(); this.cam.dist = Math.max(.5, Math.min(40, this.cam.dist * Math.exp(e.deltaY * .0012))); }, { passive: false });
  }
  labels() {
    const host = this.host.querySelector('.fra3d-labels'); host.textContent = '';
    const s = this.scene, items = [];
    for (const r of s.runways) {
      const ends = r.ref.split('/'), pts = r.pts.map(([x, z]) => [x / 1000, z / 1000]);
      if (ends.length === 2) { // the 07 threshold is the western end, 25 the eastern
        const w = pts.reduce((a, b) => a[0] < b[0] ? a : b), e = pts.reduce((a, b) => a[0] > b[0] ? a : b);
        items.push({ t: ends[0], x: w[0], z: w[1], cls: 'lbl rw' }); items.push({ t: ends[1], x: e[0], z: e[1], cls: 'lbl rw' });
      } else { const n = pts.reduce((a, b) => a[1] < b[1] ? a : b); items.push({ t: r.ref, x: n[0], z: n[1], cls: 'lbl rw' }); } // 18 starts at the north end
    }
    const towns = [['Kelsterbach', 8.5303, 50.0617], ['Raunheim', 8.4542, 50.0097], ['Walldorf', 8.5830, 50.0020], ['Neu-Isenburg', 8.6950, 50.0533], ['Zeppelinheim', 8.6114, 50.0347], ['Schwanheim', 8.5850, 50.0830], ['Rüsselsheim', 8.4130, 49.9950], ['Frankfurt', 8.6720, 50.1135], ['Niederrad', 8.6370, 50.0810]];
    for (const [t, lon, lat] of towns) { const [x, z] = this.ll(lon, lat); items.push({ t, x, z, cls: 'lbl town', lift: .02 }); }
    for (const a of [10, 80, 120, 180]) items.push({ t: a + ' m', x: this.center[0], z: this.center[1], agl: a, cls: 'lbl mast' });
    for (const it of items) { const el = document.createElement('div'); el.className = it.cls; el.textContent = it.t; host.appendChild(el); it.el = el; }
    this.items = items;
  }

  camera() {
    const cam = this.cam, gy = this.y(this.ground(cam.tx, cam.tz));
    const eye = [cam.tx + cam.dist * Math.cos(cam.el) * Math.sin(cam.az), gy + cam.dist * Math.sin(cam.el), cam.tz + cam.dist * Math.cos(cam.el) * Math.cos(cam.az)];
    this.eye = eye;
    this.m = Airport3DEngine.mul(Airport3DEngine.persp(.72, this.VW / this.VH, .02, 120), Airport3DEngine.look(eye, [cam.tx, gy, cam.tz], [0, 1, 0]));
    return this.m;
  }
  step() { // advect particles and push their trails
    const dt = 1 / 60, scale = 600 * .5144 / 1000, T = this.T, tr = this.trail;
    for (let i = 0; i < this.N; i++) {
      const [u, v] = this.wind(this.px[i], this.pz[i], this.pa[i]);
      this.px[i] += u * scale * dt; this.pz[i] += v * scale * dt; this.age[i] += 1; this.spd[i] = Math.hypot(u, v);
      if (Math.abs(this.px[i]) > this.W / 2 || Math.abs(this.pz[i]) > this.H / 2 || this.age[i] > 240) { this.spawn(i, false); continue; }
      const base = i * T * 3; tr.copyWithin(base + 3, base, base + (T - 1) * 3);
      tr[base] = this.px[i]; tr[base + 1] = this.y(this.ground(this.px[i], this.pz[i]) + this.pa[i]); tr[base + 2] = this.pz[i];
    }
  }
  frame() {
    if (document.hidden || (!this.gl && !this.ctx)) return;
    this.exag = this.state.exag;
    const m = this.camera();
    this.step(); this.dropsStep();
    if (this.gl) this.drawGL(m); else this.draw2d(m);
    this.drawLabels(m);
  }
  drawGL(m) {
    const gl = this.gl, eye = this.eye;
    if (this.builtExag !== this.exag) this.build();
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST);
    gl.useProgram(this.pTer); const P = this.pTer;
    const attr = (prog, name, buf, size, stride, off) => { const l = gl.getAttribLocation(prog, name); if (l < 0) return; gl.bindBuffer(gl.ARRAY_BUFFER, buf); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, size, gl.FLOAT, false, stride || 0, off || 0); };
    attr(P, 'p', this.tPos, 3); attr(P, 'n', this.tNor, 3); attr(P, 't', this.tUv, 2);
    gl.uniformMatrix4fv(gl.getUniformLocation(P, 'm'), false, m);
    const Ld = [-.62, .42, -.5], ll = Math.hypot(...Ld); gl.uniform3fv(gl.getUniformLocation(P, 'L'), Ld.map(v => v / ll));
    const fo = this.fogRange(); gl.uniform2fv(gl.getUniformLocation(P, 'fo'), fo);
    gl.uniform3fv(gl.getUniformLocation(P, 'eye'), eye); gl.uniform1f(gl.getUniformLocation(P, 'night'), this.state.look === 'night' ? 1 : 0);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.tex); gl.uniform1i(gl.getUniformLocation(P, 's'), 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.tIdx); gl.drawElements(gl.TRIANGLES, this.tCount, this.idxType, 0);
    gl.disableVertexAttribArray(gl.getAttribLocation(P, 'n')); gl.disableVertexAttribArray(gl.getAttribLocation(P, 't'));
    if (this.gCount) { const G = this.pBld; gl.useProgram(G); gl.uniformMatrix4fv(gl.getUniformLocation(G, 'm'), false, m);
      gl.uniform3fv(gl.getUniformLocation(G, 'eye'), eye); gl.uniform2fv(gl.getUniformLocation(G, 'fo'), fo); gl.uniform1f(gl.getUniformLocation(G, 'night'), this.state.look === 'night' ? 1 : 0);
      attr(G, 'p', this.gPos, 3, 16, 0); attr(G, 's', this.gPos, 1, 16, 12);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.gIdx); gl.drawElements(gl.TRIANGLES, this.gCount, this.idxType, 0);
      gl.disableVertexAttribArray(gl.getAttribLocation(G, 's')); }
    const C = this.pCol; gl.useProgram(C); gl.uniformMatrix4fv(gl.getUniformLocation(C, 'm'), false, m);
    gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    attr(C, 'p', this.bBuf, 3, 28, 0); attr(C, 'c', this.bBuf, 4, 28, 12);
    gl.drawArrays(gl.TRIANGLES, 0, this.bCount);
    const T = this.T, tr = this.trail;
    if (!this.seg) this.seg = new Float32Array(this.N * (T - 1) * 14);
    const seg = this.seg; let o = 0;
    for (let i = 0; i < this.N; i++) {
      const base = i * T * 3, col = Airport3DEngine.color(this.spd[i]), fade = Math.max(0, Math.min(1, this.age[i] / 20, (240 - this.age[i]) / 30));
      for (let k = 0; k < T - 1; k++) {
        const q = base + k * 3;
        seg[o] = tr[q]; seg[o + 1] = tr[q + 1]; seg[o + 2] = tr[q + 2]; seg[o + 3] = col[0]; seg[o + 4] = col[1]; seg[o + 5] = col[2]; seg[o + 6] = .95 * (1 - k / (T - 1)) * fade;
        seg[o + 7] = tr[q + 3]; seg[o + 8] = tr[q + 4]; seg[o + 9] = tr[q + 5]; seg[o + 10] = col[0]; seg[o + 11] = col[1]; seg[o + 12] = col[2]; seg[o + 13] = .95 * (1 - (k + 1) / (T - 1)) * fade;
        o += 14;
      }
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, this.pBuf); gl.bufferData(gl.ARRAY_BUFFER, seg.subarray(0, o), gl.DYNAMIC_DRAW);
    attr(C, 'p', this.pBuf, 3, 28, 0); attr(C, 'c', this.pBuf, 4, 28, 12);
    gl.depthMask(false); gl.drawArrays(gl.LINES, 0, o / 7);
    if (this.ND) { // precipitation
      if (!this.dseg) this.dseg = new Float32Array(this.ND * 14); const d = this.dseg; let q = 0;
      for (let i = 0; i < this.ND; i++) { if (!this.dOn[i]) continue;
        const g = this.ground(this.dx[i], this.dz[i]), y0 = this.y(g + this.dy[i]), y1 = this.y(g + this.dy[i] + (this.dSnow[i] ? 4 : 9 + this.cam.dist * 9)), c = this.dSnow[i] ? [.95, .97, 1, .9] : [.62, .79, .92, .6];
        d.set([this.dx[i], y0, this.dz[i], ...c, this.dx[i], y1, this.dz[i], ...c], q); q += 14; }
      if (q) { gl.bindBuffer(gl.ARRAY_BUFFER, this.pBuf); gl.bufferData(gl.ARRAY_BUFFER, d.subarray(0, q), gl.DYNAMIC_DRAW); attr(C, 'p', this.pBuf, 3, 28, 0); attr(C, 'c', this.pBuf, 4, 28, 12); gl.drawArrays(gl.LINES, 0, q / 7); }
    }
    const ck = [this.state.hour, this.state.clouds, this.exag].join('|');
    if (ck !== this.cloudKey) { const t = [], night = this.state.look === 'night';
      for (const f of this.cloudCells()) { const c = night ? [.72, .78, .82, f.a] : [.95, .96, .97, f.a]; for (const k of [0, 1, 2, 0, 2, 3]) t.push(...f.p[k], ...c); }
      if (!this.cBuf) this.cBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, this.cBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(t), gl.STATIC_DRAW); this.cCount = t.length / 7; this.cloudKey = ck; }
    if (this.cCount) { attr(C, 'p', this.cBuf, 3, 28, 0); attr(C, 'c', this.cBuf, 4, 28, 12); gl.drawArrays(gl.TRIANGLES, 0, this.cCount); }
    gl.depthMask(true); gl.disable(gl.BLEND);
  }

  // ---------- Canvas 2D renderer (where WebGL is not offered, e.g. in the design canvas) ----------
  setup2d() {
    this.N = 1500; this.T = 12; this.particles();
    this.terr = document.createElement('canvas'); this.terr.width = this.canvas.width; this.terr.height = this.canvas.height;
    const off = document.createElement('canvas'); off.width = this.NX - 1; off.height = this.NY - 1;
    const c = off.getContext('2d'); c.drawImage(this.image, 0, 0, off.width, off.height);
    this.cellRGB = c.getImageData(0, 0, off.width, off.height).data;
    this.resetCamera(); this.drops(); this.controls(); this.labels();
    this.terrKey = ''; this.lastMove = 0;
    const loop = () => { if (!this.alive) return; this.frame(); this.raf = requestAnimationFrame(loop); };
    loop();
  }
  proj(m, x, y, z) {
    const cx = m[0]*x+m[4]*y+m[8]*z+m[12], cy = m[1]*x+m[5]*y+m[9]*z+m[13], cw = m[3]*x+m[7]*y+m[11]*z+m[15];
    return cw <= .05 ? null : [(cx / cw * .5 + .5) * this.VW, (.5 - cy / cw * .5) * this.VH];
  }
  faces2d(m, step) { // terrain cells, buildings and runways as polygons, far to near
    const eye = this.eye, NX = this.NX, NY = this.NY, h = this.hgt, night = this.state.look === 'night', out = [];
    const Ld = [-.62, .42, -.5], ll = Math.hypot(...Ld), L = Ld.map(v => v / ll), rgb = this.cellRGB, CW = NX - 1;
    const X = i => (i / (NX - 1) - .5) * this.W, Z = j => (j / (NY - 1) - .5) * this.H, fo = this.fogRange();
    const shade = (r, g, b, n, cx, cy, cz) => {
      if (night) { const gr = .3 * r + .59 * g + .11 * b; r = (gr + (r - gr) * .45) * .62 * .62; g = (gr + (g - gr) * .45) * .72 * .62; b = (gr + (b - gr) * .45) * .78 * .62; }
      const d = Math.max(0, n[0] * L[0] + n[1] * L[1] + n[2] * L[2]), k = .34 + 1.05 * d;
      const dist = Math.hypot(cx - eye[0], cy - eye[1], cz - eye[2]), f = Math.min(1, Math.max(0, (dist - fo[0]) / (fo[1] - fo[0]))) ** 2 * .85;
      return [r * k * (1 - f) + 10 * f, g * k * (1 - f) + 15 * f, b * k * (1 - f) + 18 * f];
    };
    // blocks of 6 cells; finer cells near the camera (step 0 means: choose by distance)
    const cells = [];
    for (let J = 0; J < NY - 1; J += 6) for (let I = 0; I < NX - 1; I += 6) {
      let st = step;
      if (!st) { const bx = X(Math.min(NX - 1, I + 3)), bz = Z(Math.min(NY - 1, J + 3)), d = Math.hypot(bx - eye[0], this.y(h[Math.min(NY - 1, J + 3) * NX + Math.min(NX - 1, I + 3)]) - eye[1], bz - eye[2]);
        st = d < 2.2 ? 1 : d < 5 ? 2 : d < 11 ? 3 : 6; }
      for (let j = J; j < Math.min(NY - 1, J + 6); j += st) for (let i = I; i < Math.min(NX - 1, I + 6); i += st) cells.push(i, j, st);
    }
    for (let q = 0; q < cells.length; q += 3) {
      const i = cells[q], j = cells[q + 1], st = cells[q + 2];
      const i2 = Math.min(NX - 1, i + st), j2 = Math.min(NY - 1, j + st);
      const P = [[i, j], [i2, j], [i2, j2], [i, j2]].map(([a, b]) => [X(a), this.y(h[b * NX + a]), Z(b)]);
      const S = P.map(p => this.proj(m, ...p)); if (S.some(v => !v)) continue;
      if (S.every(v => v[0] < -40) || S.every(v => v[0] > 1480) || S.every(v => v[1] < -40) || S.every(v => v[1] > 940)) continue;
      const dx = (P[1][1] - P[0][1] + P[2][1] - P[3][1]) / 2 / (X(i2) - X(i)), dz = (P[3][1] - P[0][1] + P[2][1] - P[1][1]) / 2 / (Z(j2) - Z(j));
      const nl = Math.hypot(dx, 1, dz), n = [-dx / nl, 1 / nl, -dz / nl];
      let r = 0, g = 0, b = 0, cnt = 0;
      for (let jj = j; jj < j2; jj++) for (let ii = i; ii < i2; ii++) { const o = (jj * CW + ii) * 4; r += rgb[o]; g += rgb[o + 1]; b += rgb[o + 2]; cnt++; }
      const cx = (P[0][0] + P[2][0]) / 2, cy = (P[0][1] + P[2][1]) / 2, cz = (P[0][2] + P[2][2]) / 2;
      const c = shade(r / cnt, g / cnt, b / cnt, n, cx, cy, cz);
      out.push({ d: Math.hypot(cx - eye[0], cy - eye[1], cz - eye[2]), s: S, c: `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})`, edge: true });
    }
    if (!this.vec2d || this.vec2dExag !== this.exag) { // buildings and runways in world coordinates, kept per exaggeration
      const polys = [];
      for (const t of (this.blds && this.blds.length ? [] : this.scene.terminals)) {
        const ring = t.ring.slice(0, -1).map(([x, z]) => [x / 1000, z / 1000]); if (ring.length < 3) continue;
        const base = t.ground_m ?? Math.min(...ring.map(([x, z]) => this.ground(x, z))), y0 = this.y(base) - .02, y1 = this.y(base + (t.height_m ?? 10));
        for (let k = 0; k < ring.length; k++) { const a = ring[k], b = ring[(k + 1) % ring.length]; const nx = b[1] - a[1], nz = -(b[0] - a[0]), l = Math.hypot(nx, nz) || 1, sh = .5 + .4 * Math.abs((nx * L[0] + nz * L[2]) / l);
          polys.push({ p: [[a[0], y0, a[1]], [b[0], y0, b[1]], [b[0], y1, b[1]], [a[0], y1, a[1]]], c: `rgb(${107 * sh | 0},${117 * sh | 0},${128 * sh | 0})`, bias: .25 }); }
        polys.push({ p: ring.map(([x, z]) => [x, y1, z]), c: 'rgb(153,163,171)', bias: .3 });
      }
      for (const r of this.scene.runways) {
        const [p, q] = [r.pts[0], r.pts[r.pts.length - 1]].map(([x, z]) => [x / 1000, z / 1000]);
        const dxr = q[0] - p[0], dzr = q[1] - p[1], len = Math.hypot(dxr, dzr), w = .03, ox = -dzr / len * w, oz = dxr / len * w, n = 12;
        for (let k = 0; k < n; k++) { const A = [p[0] + dxr * k / n, p[1] + dzr * k / n], B = [p[0] + dxr * (k + 1) / n, p[1] + dzr * (k + 1) / n];
          const ya = this.y(this.ground(A[0], A[1])) + .004, yb = this.y(this.ground(B[0], B[1])) + .004;
          polys.push({ p: [[A[0] + ox, ya, A[1] + oz], [A[0] - ox, ya, A[1] - oz], [B[0] - ox, yb, B[1] - oz], [B[0] + ox, yb, B[1] + oz]], c: r.ref === '18' ? 'rgba(242,209,115,.9)' : 'rgba(235,242,245,.78)', bias: .2 }); }
      }
      this.vec2d = polys; this.vec2dExag = this.exag;
    }
    out.sort((a, b) => b.d - a.d);
    for (const f of this.vec2d) { // runways and fallback terminals lie on the ground: after it
      const S = f.p.map(p => this.proj(m, ...p)); if (S.some(v => !v)) continue;
      out.push({ s: S, c: f.c });
    }
    return out;
  }
  slab2d(t, m) { // front sides of the terrain block
    const eye = this.eye;
    for (const w of this.slabWalls(6)) {
      const mid = w.top[w.top.length >> 1]; if (w.n[0] * (eye[0] - mid[0]) + w.n[1] * (eye[2] - mid[2]) <= 0) continue;
      const pts = [...w.top, [w.top[w.top.length - 1][0], w.yb, w.top[w.top.length - 1][2]], [w.top[0][0], w.yb, w.top[0][2]]].map(p => this.proj(m, ...p));
      if (pts.some(p => !p)) continue;
      const ys = pts.map(p => p[1]), g = t.createLinearGradient(0, Math.min(...ys), 0, Math.max(...ys));
      g.addColorStop(0, `rgb(${46 * w.k | 0},${54 * w.k | 0},${56 * w.k | 0})`); g.addColorStop(1, `rgb(${16 * w.k | 0},${20 * w.k | 0},${21 * w.k | 0})`);
      t.beginPath(); t.moveTo(pts[0][0], pts[0][1]); for (let k = 1; k < pts.length; k++) t.lineTo(pts[k][0], pts[k][1]); t.closePath(); t.fillStyle = g; t.fill();
      t.beginPath(); t.moveTo(pts[0][0], pts[0][1]); for (let k = 1; k < w.top.length; k++) t.lineTo(pts[k][0], pts[k][1]); t.strokeStyle = 'rgba(220,235,230,.35)'; t.lineWidth = 1; t.stroke();
    }
  }
  buildings2d(t, m, moving) { // extruded footprints, far to near, front walls then roof
    const B = this.blds; if (!B || !B.length) return;
    const eye = this.eye, night = this.state.look === 'night', fo = this.fogRange(), lim = moving ? Math.min(B.length, 2500) : B.length, list = [];
    const Lh = [-.62 / Math.hypot(.62, .5), -.5 / Math.hypot(.62, .5)];
    for (let k = 0; k < lim; k++) {
      const b = B[k], yb = this.y(b.base), d = Math.hypot(b.cx - eye[0], yb - eye[1], b.cz - eye[2]);
      if (b.r * 1150 / d < .7) continue;
      const c = this.proj(m, b.cx, yb, b.cz); if (!c || c[0] < -300 || c[0] > 1740 || c[1] < -300 || c[1] > 1200) continue;
      list.push([d, k]);
    }
    list.sort((a, b) => b[0] - a[0]);
    const wall = night ? [104, 116, 126] : [168, 164, 156], roof = night ? [150, 159, 166] : [212, 210, 203], bg = [10, 15, 18];
    const col = (c, k, f) => `rgb(${c[0] * k * (1 - f) + bg[0] * f | 0},${c[1] * k * (1 - f) + bg[1] * f | 0},${c[2] * k * (1 - f) + bg[2] * f | 0})`;
    t.lineJoin = 'round';
    for (const [d, k] of list) {
      const b = B[k], n = b.ring.length, y0 = this.y(b.base), y1 = this.y(b.base + b.h), f = Math.min(1, Math.max(0, (d - fo[0]) / (fo[1] - fo[0]))) ** 2 * .85;
      const lo = b.ring.map(([x, z]) => this.proj(m, x, y0, z)), hi = b.ring.map(([x, z]) => this.proj(m, x, y1, z));
      if (lo.some(p => !p) || hi.some(p => !p)) continue;
      for (let i = 0; i < n; i++) {
        const p = b.ring[i], [nx, nz] = this.wallNormal(b, i); if (nx * (eye[0] - p[0]) + nz * (eye[2] - p[1]) <= 0) continue;
        const j = (i + 1) % n; t.beginPath(); t.moveTo(lo[i][0], lo[i][1]); t.lineTo(lo[j][0], lo[j][1]); t.lineTo(hi[j][0], hi[j][1]); t.lineTo(hi[i][0], hi[i][1]); t.closePath();
        t.fillStyle = col(wall, .34 + .66 * Math.max(0, nx * Lh[0] + nz * Lh[1]), f); t.fill();
      }
      t.beginPath(); t.moveTo(hi[0][0], hi[0][1]); for (let i = 1; i < n; i++) t.lineTo(hi[i][0], hi[i][1]); t.closePath();
      t.fillStyle = col(roof, 1, f); t.fill();
      if (b.r * 1150 / d > 8) { t.strokeStyle = col(roof, 1.18, f); t.lineWidth = .6; t.stroke(); }
    }
  }
  draw2d(m) {
    const ctx = this.ctx, dpr = this.dpr, now = performance.now();
    if (this.terr.width !== this.canvas.width || this.terr.height !== this.canvas.height) { this.terr.width = this.canvas.width; this.terr.height = this.canvas.height; this.terrKeyFull = ''; }
    const key = [this.cam.az, this.cam.el, this.cam.dist, this.cam.tx, this.cam.tz, this.exag, this.state.look, this.VW, this.VH].map(v => typeof v === 'number' ? v.toFixed(4) : v).join('|');
    if (key !== this.terrKey) { this.lastMove = now; }
    const moving = now - this.lastMove < 250, want = key + (moving ? '|fast' : '|fine');
    if (want !== this.terrKeyFull) { // redraw the ground only when the view changed; coarse while moving
      const t = this.terr.getContext('2d'); t.setTransform(dpr, 0, 0, dpr, 0, 0); t.clearRect(0, 0, this.VW, this.VH);
      t.lineJoin = 'round';
      this.slab2d(t, m);
      for (const f of this.faces2d(m, moving ? 6 : 0)) {
        t.beginPath(); t.moveTo(f.s[0][0], f.s[0][1]); for (let k = 1; k < f.s.length; k++) t.lineTo(f.s[k][0], f.s[k][1]); t.closePath();
        t.fillStyle = f.c; t.fill(); if (f.edge) { t.strokeStyle = f.c; t.lineWidth = .8; t.stroke(); }
      }
      this.buildings2d(t, m, moving);
      this.terrKeyFull = want;
    }
    this.terrKey = key;
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, this.canvas.width, this.canvas.height); ctx.drawImage(this.terr, 0, 0);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.lineCap = 'round'; ctx.lineWidth = 1.4;
    const T = this.T, tr = this.trail;
    for (let i = 0; i < this.N; i++) {
      const fade = Math.max(0, Math.min(1, this.age[i] / 20, (240 - this.age[i]) / 30)); if (fade <= 0) continue;
      const c = Airport3DEngine.color(this.spd[i]), base = i * T * 3, pts = [];
      for (let k = 0; k < T; k++) { const q = this.proj(m, tr[base + k * 3], tr[base + k * 3 + 1], tr[base + k * 3 + 2]); if (!q) break; pts.push(q); }
      if (pts.length < 2) continue;
      ctx.strokeStyle = `rgb(${c[0] * 255 | 0},${c[1] * 255 | 0},${c[2] * 255 | 0})`;
      ctx.globalAlpha = .32 * fade; ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]); for (let k = 1; k < pts.length; k++) ctx.lineTo(pts[k][0], pts[k][1]); ctx.stroke();
      ctx.globalAlpha = .9 * fade; ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]); for (let k = 1; k < Math.min(4, pts.length); k++) ctx.lineTo(pts[k][0], pts[k][1]); ctx.stroke();
    }
    ctx.globalAlpha = 1;
    if (this.ND) { // precipitation: short blue strokes for rain, white dots for snow
      ctx.lineWidth = 1.2; ctx.strokeStyle = 'rgba(170,212,240,.8)'; ctx.beginPath();
      const flakes = [];
      for (let i = 0; i < this.ND; i++) { if (!this.dOn[i]) continue;
        const g = this.ground(this.dx[i], this.dz[i]), a = this.proj(m, this.dx[i], this.y(g + this.dy[i]), this.dz[i]); if (!a) continue;
        if (this.dSnow[i]) { flakes.push(a); continue; }
        const b = this.proj(m, this.dx[i], this.y(g + this.dy[i] + 9 + this.cam.dist * 9), this.dz[i]); if (!b) continue; ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); }
      ctx.stroke(); ctx.fillStyle = 'rgba(244,248,252,.9)'; for (const a of flakes) ctx.fillRect(a[0] - .9, a[1] - .9, 1.8, 1.8);
    }
    if (this.state.clouds && this.scene.weather) {
      const ck = this.terrKey + '|' + this.state.hour + '|' + this.state.look;
      if (ck !== this.cloudKey) { if (!this.cloudCv || this.cloudCv.width !== this.canvas.width || this.cloudCv.height !== this.canvas.height) { this.cloudCv = document.createElement('canvas'); this.cloudCv.width = this.canvas.width; this.cloudCv.height = this.canvas.height; }
        const t = this.cloudCv.getContext('2d'), eye = this.eye, night = this.state.look === 'night'; t.setTransform(dpr, 0, 0, dpr, 0, 0); t.clearRect(0, 0, this.VW, this.VH);
        const cells = this.cloudCells().map(f => ({ ...f, d: Math.hypot(f.c[0] - eye[0], f.c[1] - eye[1], f.c[2] - eye[2]) })).sort((a, b) => b.d - a.d);
        for (const f of cells) { const S = f.p.map(q => this.proj(m, ...q)); if (S.some(q => !q)) continue;
          t.beginPath(); t.moveTo(S[0][0], S[0][1]); for (let k = 1; k < 4; k++) t.lineTo(S[k][0], S[k][1]); t.closePath();
          t.fillStyle = night ? `rgba(188,200,208,${f.a.toFixed(3)})` : `rgba(246,248,250,${f.a.toFixed(3)})`; t.fill(); }
        this.cloudKey = ck; }
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.drawImage(this.cloudCv, 0, 0); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    const [mx, mz] = this.center, g0 = this.ground(mx, mz), mb = this.proj(m, mx, this.y(g0), mz), mt = this.proj(m, mx, this.y(g0 + 180), mz);
    this.mastPx = mb && mt ? Math.hypot(mb[0] - mt[0], mb[1] - mt[1]) : 0;
    if (mb && mt && this.cam.dist <= 14) {
      ctx.strokeStyle = 'rgba(255,255,255,.75)'; ctx.lineWidth = 1.2; ctx.beginPath(); ctx.moveTo(mb[0], mb[1]); ctx.lineTo(mt[0], mt[1]); ctx.stroke();
      for (const a of [10, 80, 120, 180]) { const q = this.proj(m, mx, this.y(g0 + a), mz); if (!q) continue; ctx.beginPath(); ctx.moveTo(q[0] - 4, q[1]); ctx.lineTo(q[0] + 4, q[1]); ctx.stroke(); }
    }
  }
  drawLabels(m) {
    const cam = this.cam;
    { const [mx, mz] = this.center, g0 = this.ground(mx, mz), b = this.proj(m, mx, this.y(g0), mz), t = this.proj(m, mx, this.y(g0 + 180), mz); this.mastPx = b && t ? Math.hypot(b[0] - t[0], b[1] - t[1]) : 0; }
    // labels, nudged upwards where two would overlap; none under the panels
    const placed = [];
    if (!this.panels || this.frameNo++ % 30 === 0) this.panels = Array.from(this.host.querySelectorAll('.fra3d-panel')).map(e => [e.offsetLeft - 8, e.offsetTop - 8, e.offsetLeft + e.offsetWidth + 8, e.offsetTop + e.offsetHeight + 8]);
    for (const it of this.items) {
      const y = it.agl ? this.y(this.ground(it.x, it.z) + it.agl) : this.y(this.ground(it.x, it.z)) + (it.lift || .03) * Math.max(1, this.exag / 2), p = [it.x, y, it.z, 1];
      const cx = m[0]*p[0]+m[4]*p[1]+m[8]*p[2]+m[12], cy = m[1]*p[0]+m[5]*p[1]+m[9]*p[2]+m[13], cw = m[3]*p[0]+m[7]*p[1]+m[11]*p[2]+m[15];
      if (cw <= .05) { it.el.style.display = 'none'; continue; }
      const sx = (cx / cw * .5 + .5) * this.VW; let sy = (.5 - cy / cw * .5) * this.VH - 6;
      if (sx < 0 || sx > this.VW || sy < 0 || sy > this.VH || (it.cls.includes('town') && cam.dist > 26)) { it.el.style.display = 'none'; continue; }
      const w = it.t.length * 7.4 + 18, h = 24;
      if (this.panels.some(r => sx + w / 2 > r[0] && sx - w / 2 < r[2] && sy > r[1] && sy - h < r[3])) { it.el.style.display = 'none'; continue; }
      if (it.agl) { it.el.style.display = this.mastPx > 70 ? 'block' : 'none'; it.el.style.transform = `translate(${(sx + 7).toFixed(1)}px, ${(sy + 6).toFixed(1)}px) translate(0, -50%)`; continue; }
      for (let n = 0; n < 6; n++) {
        const hit = placed.find(b => Math.abs(b.x - sx) < (b.w + w) / 2 + 2 && Math.abs(b.y - sy) < h + 2);
        if (!hit) break; sy = hit.y - h - 3;
      }
      placed.push({ x: sx, y: sy, w });
      it.el.style.display = 'block';
      it.el.style.transform = `translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px) translate(-50%, -100%)`;
    }
  }

  // ---------- template values ----------
  renderVals() {
    const s = this.scene, st = this.state, lv = s ? s.wind.levels_m : [10, 80, 120, 180];
    const chip = (on) => 'chip' + (on ? ' on' : '');
    const levels = [{ id: 'all', label: 'All' }, ...lv.map(h => ({ id: String(h), label: h + ' m' }))].map(l => ({ ...l, on: st.level === l.id, cls: chip(st.level === l.id),
      pick: () => { this.setState({ level: l.id }, () => { if (this.gl && this.N) for (let i = 0; i < this.N; i++) this.spawn(i, true); }); } }));
    const hasWN = Boolean(s && s.wind_terrain);
    const fields = [['terrain', 'Terrain (WindNinja)'], ['icon', 'Model (ICON-D2)']].filter(([id]) => id === 'icon' || hasWN || !s).map(([id, label]) => {
      const on = (st.field === id && (id === 'icon' || hasWN)) || (id === 'icon' && st.field === 'terrain' && s && !hasWN);
      return { label, on, cls: chip(on), pick: () => this.setState({ field: id }, () => { if (this.N) for (let i = 0; i < this.N; i++) this.spawn(i, true); }) }; });
    const terrainOn = st.field === 'terrain' && hasWN;
    const fieldNote = terrainOn ? 'Mass-conserving model, 150 m grid: wind is steered around hills and over forest. Inflow: ICON-D2 average.' : 'Raw model field, 2.2 km grid; knows the terrain only coarsely.';
    const exags = [1, 2, 4].map(e => ({ label: e === 1 ? 'Real' : e + '×', on: st.exag === e, cls: chip(st.exag === e), pick: () => this.setState({ exag: e }) }));
    const views = Object.entries(this.center ? this.views() : { airport: { label: 'Airport' }, terminal: { label: 'Terminal 1' }, rwy18: { label: 'Runway 18' }, skyline: { label: 'Skyline' }, model: { label: 'Whole model' } })
      .map(([id, v]) => ({ label: v.label, on: st.view === id, cls: chip(st.view === id), pick: () => this.setState({ view: id }, () => { if (this.cam) { this.resetCamera(id); if (this.ND) for (let i = 0; i < this.ND; i++) this.dropSpawn(i, true); } }) }));
    const bi = this.bldInfo, nB = this.blds ? this.blds.length : 0, hb = bi ? bi.height_basis : null, pc = (...k) => Math.round(k.reduce((a, x) => a + (hb[x] || 0), 0) / nB * 100);
    const bldSource = bi ? `Buildings: Overture Maps (OpenStreetMap contributors, ODbL; Microsoft ML Buildings), release ${bi.source.match(/\d{4}-\d{2}-\d{2}/)?.[0] || ''}.` : '';
    const bldLimits = hb && nB ? `Building heights: ${pc('mapped', 'floors')} % from mapped heights or floor counts, ${pc('surface model')} % from the surface model, ${pc('class default', 'estimate')} % estimated from building type and size. Buildings under 200 m² (80 m² at the airport) are missing.` : 'No building data; terminals only.';
    const wxLayers = [['rain', 'Precipitation'], ['clouds', 'Clouds']].map(([id, label]) => ({ label, on: Boolean(st[id]), cls: chip(Boolean(st[id])),
      pick: () => this.setState({ [id]: !st[id] }, () => { if (this.ND) for (let i = 0; i < this.ND; i++) this.dropSpawn(i, true); }) }));
    const W = s && s.weather, hasWx = Boolean(W && st.loaded && this.center);
    let wxRows = [], pBars = [], pMaxText = '', pFirst = '', pLast = '';
    if (hasWx) {
      const [cx, cz] = this.center, hr = st.hour ?? 0, at = (k, h) => this.wx(k, cx, cz, h), g = this.ground(cx, cz), nf = (v, d) => v.toLocaleString('en-GB', { minimumFractionDigits: d, maximumFractionDigits: d });
      const p = at('precip_mmh'), sn = at('snow_mmh'), ceil = at('ceiling_m'), t2 = at('t2m_c'), gust = at('gust_kt'), h0 = at('hzerocl_m'), lpi = at('lpi');
      const kind = p == null || p < .05 ? 'dry' : sn / p > .8 ? 'snow' : sn / p > .2 ? 'sleet' : 'rain';
      wxRows = [
        { k: 'Precipitation', v: p == null ? '—' : nf(p, 1), u: ` mm/h · ${kind}` },
        { k: 'Cloud ceiling', v: ceil == null ? 'none' : nf(Math.round((ceil - g) / 10) * 10, 0), u: ceil == null ? '' : ` m · ${nf(Math.round((ceil - g) * 3.281 / 100) * 100, 0)} ft` },
        { k: 'Cloud low / mid / high', v: `${Math.round(at('clcl') ?? 0)} / ${Math.round(at('clcm') ?? 0)} / ${Math.round(at('clch') ?? 0)}`, u: ' %' },
        { k: 'Gusts', v: gust == null ? '—' : nf(gust, 0), u: ' kt' },
        { k: 'Temperature', v: t2 == null ? '—' : nf(t2, 1), u: ' °C' },
        { k: 'Freezing level', v: h0 == null ? '—' : nf(Math.round(h0 / 10) * 10, 0), u: ' m AMSL' },
      ];
      if (lpi != null && lpi > .5) wxRows.push({ k: 'Thunderstorm potential', v: nf(lpi, 1), u: ' J/kg (LPI)' });
      const ts = W.times, vals = ts.map((_, h) => [at('precip_mmh', h) || 0, at('snow_mmh', h) || 0]), mx = Math.max(1, ...vals.map(v => v[0]));
      const hm = t => t.slice(11, 16);
      pBars = vals.map(([pp, ss], h) => { const sh = Math.min(ss, pp), rn = pp - sh, on = h === hr;
        return { hr: (rn / mx * 48).toFixed(1) + 'px', hs: (sh / mx * 48).toFixed(1) + 'px', rr: sh > 0 ? '0' : '2px 2px 0 0', bg: on ? '#ffffff24' : '#ffffff0a', ring: on ? 'inset 0 0 0 1px #e7f36d' : 'none',
          tip: `${hm(ts[h])} UTC: ${nf(pp, 1)} mm, of which snow ${nf(sh, 1)} mm`, pick: () => this.setState({ hour: h }, () => { if (this.ND) for (let i = 0; i < this.ND; i++) this.dropSpawn(i, true); }) }; });
      const tot = vals.reduce((a, v) => a + v[0], 0);
      pMaxText = tot < .05 ? 'no precipitation' : `Total ${nf(tot, 1)} mm`;
      const dm = t => new Date(t.replace(/Z$/, ':00Z')).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', timeZone: 'UTC' }) + ' ' + hm(t); pFirst = dm(ts[0]); pLast = dm(ts[ts.length - 1]) + ' UTC';
    }
    const wxSource = s ? (s.weather ? `Wind and weather: DWD ICON-D2 (Deutscher Wetterdienst Open Data, 2.2 km), run ${s.weather.run.replace('T', ' ').replace(':00Z', '')} UTC, fetched ${s.weather.fetched_at.replace('T', ' ').replace('Z', '')} UTC. Forecast values, not measurements; airport values averaged from the four nearest model cells.` : `Wind: DWD ICON-D2 via Open-Meteo, 2.2 km, fetched ${s.wind.fetched_at.replace('T', ' ').replace('Z', '')} UTC.`) : '';
    const looks = [['night', 'Night'], ['sat', 'Satellite']].map(([id, label]) => ({ label, on: st.look === id, cls: chip(st.look === id), pick: () => this.setState({ look: id }) }));
    const fmt = t => { const d = new Date(t.replace(/Z$/, ':00Z')); return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', timeZone: 'UTC' }) + ' ' + d.toISOString().slice(11, 16) + ' UTC'; };
    const hour = st.hour ?? 0, times = s ? s.wind.times : [];
    let profile = [], shearText = '';
    if (s && st.loaded) {
      const save = this.state.hour; const [cx, cz] = this.center;
      const rows = lv.slice().reverse().map(h => { const [u, v] = this.wind(cx, cz, h); const kt = Math.hypot(u, v);
        const to = (Math.atan2(u, -v) * 180 / Math.PI + 360) % 360, from = (to + 180) % 360;
        return { h: h + ' m', kt: kt.toFixed(0), ktN: kt, rot: to.toFixed(0), rotT: "rotate(" + to.toFixed(0) + "deg)", from: String(Math.round(from)).padStart(3, '0') + '°', dirText: 'from ' + Math.round(from) + ' degrees',
          pct: Math.min(100, kt / 40 * 100).toFixed(0) + '%', color: 'rgb(' + Airport3DEngine.color(kt).map(c => Math.round(c * 255)).join(',') + ')',
          bg: st.level === String(h) ? '#ffffff14' : 'transparent', fromN: from }; });
      profile = rows; void save;
      const top = rows[0], low = rows[rows.length - 1];
      const turn = Math.round(((top.fromN - low.fromN + 540) % 360) - 180);
      shearText = `From 10 m to 180 m the wind ${top.ktN >= low.ktN ? 'increases' : 'decreases'} by ${Math.abs(Math.round(top.ktN - low.ktN))} kt and veers ${Math.abs(turn)}° ${turn >= 0 ? 'clockwise' : 'anticlockwise'}. Values at the airport centre, ${terrainOn ? 'WindNinja' : 'ICON-D2'}.`;
    }
    return {
      fields, fieldNote, levels, exags, looks, wxLayers, hasWx, wxRows, pBars, pMaxText, pFirst, pLast, wxSource, views, bldSource, bldLimits, bldCount: nB ? nB.toLocaleString('en-GB') : '—', hour, hourMax: Math.max(0, times.length - 1),
      onHour: e => this.setState({ hour: Number(e.target.value) }, () => { if (this.ND) for (let i = 0; i < this.ND; i++) this.dropSpawn(i, true); }),
      timeLabel: times.length ? fmt(times[hour]) : '—', timeFirst: times.length ? fmt(times[0]) : '', timeLast: times.length ? fmt(times[times.length - 1]) : '',
      profile, profileTime: times.length ? fmt(times[hour]) : '', shearText, fetched: s ? s.wind.fetched_at.replace('T', ' ').replace('Z', '') : '—',
      exagText: st.exag === 1 ? 'at real height' : st.exag + '× exaggerated',
      showLoading: !st.drawn || Boolean(st.error), loadingText: st.error || (st.loaded ? 'Loading satellite image …' : 'Loading terrain, satellite image and wind …'),
    };
  }
}
