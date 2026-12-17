// Streets as they are built in Baden-Wuerttemberg: asphalt carriageway, Pflasterrinne (gutter of concrete setts),
// Hochbord 12 cm at sidewalks (lowered at drives), flush Tiefbord and paved strips in the new quarter,
// concrete-paver sidewalks, manhole covers, gullies, markings only where they belong (no lines in Tempo-30 zones),
// street name signs (Zeichen 437), Zone 30 (274.1), give way (205), dead end (357) and delineator posts.
// The layout comes from tools/streets.py (measured on the LGL orthophoto); here it is triangulated, laid on the
// terrain and given procedural surfaces.
import * as THREE from 'three';

const K = { asphalt: 0, gutter: 1, curb: 2, walk: 3, strip: 4, edge: 5, path: 6, gravel: 7, pathAsphalt: 8, face: 9, paint: 10 };
const LIFT = 0.02, RAISE = 0.12, LOWER = 0.03, CURB = 0.15, EDGE = 0.08;
const DENS = 3, MAXLEN = 6;   // ring vertices at most 3 m apart (they sit exactly on the terrain), triangles at most 6 m
const SEAM = 9;              // attribute value of ring edges along the 25 m tile lines (no curb, gutter or edging there)

const u8 = b64 => { const s = atob(b64), u = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i); return u; };

/** rings as tools/streets.py packs them: [rings, extras..., per ring: n, x0 dm, z0 dm, n-1 deltas in cm], attributes per vertex */
function unpack(pk, nattr, nextra) {
  const i16 = new Int16Array(u8(pk.i).buffer), at = u8(pk.a), out = [];
  let p = 0, a = 0;
  for (let k = 0; k < pk.n; k++) {
    const nr = i16[p++], extra = Array.from(i16.subarray(p, p + nextra)); p += nextra;
    const rings = [];
    for (let r = 0; r < nr; r++) {
      const n = i16[p], x = new Float64Array(n), z = new Float64Array(n);
      let cx = i16[p + 1] * 10, cz = i16[p + 2] * 10; p += 3;
      x[0] = cx / 100; z[0] = cz / 100;
      for (let i = 1; i < n; i++) { cx += i16[p++]; cz += i16[p++]; x[i] = cx / 100; z[i] = cz / 100; }
      rings.push({ x, z, a: at.subarray(a, a + n * nattr) }); a += n * nattr;
    }
    out.push({ extra, rings });
  }
  return out;
}

/** split ring edges longer than step; attributes of the edge's start vertex are kept, numeric ones interpolated */
function densify(ring, nattr, step, lerpAttr) {
  const { x, z, a } = ring, n = x.length, X = [], Z = [], A = [];
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n, len = Math.hypot(x[j] - x[i], z[j] - z[i]), m = Math.max(1, Math.ceil(len / step));
    for (let t = 0; t < m; t++) {
      const f = t / m;
      X.push(x[i] + (x[j] - x[i]) * f); Z.push(z[i] + (z[j] - z[i]) * f);
      for (let q = 0; q < nattr; q++) A.push(lerpAttr && lerpAttr[q] ? a[i * nattr + q] * (1 - f) + a[j * nattr + q] * f : a[i * nattr + q]);
    }
  }
  return { x: X, z: Z, a: A, n: X.length };
}

/** tools/streets.py writes exteriors counter-clockwise in (east, north), i.e. clockwise in (x, z): the interior lies
 *  on the right of each edge. Rings that come otherwise are reversed; attributes belong to the edge that starts at
 *  their vertex, so they move along with the edges. */
function orient(rings) {
  rings.forEach((r, k) => {
    let s = 0; for (let i = 0; i < r.n; i++) { const j = (i + 1) % r.n; s += r.x[i] * r.z[j] - r.x[j] * r.z[i]; }
    if ((k === 0) !== (s < 0)) {
      r.x.reverse(); r.z.reverse();
      const na = r.a.length / r.n, A = [];
      for (let i = 0; i < r.n; i++) { const o = (2 * r.n - 2 - i) % r.n; for (let q = 0; q < na; q++) A.push(r.a[o * na + q]); }
      r.a = A;
    }
  });
}
/** offset directions at the ring vertices, scaled so an offset of d moves each edge outward by d.
 *  Where a real edge meets a tile seam the direction runs along the tile line, so the strips of neighbouring tiles meet. */
function miters(r, seam = () => false) {
  const n = r.n, mx = new Float32Array(n), mz = new Float32Array(n), ex = new Float32Array(n), ez = new Float32Array(n);
  for (let i = 0; i < n; i++) { const j = (i + 1) % n; let dx = r.x[j] - r.x[i], dz = r.z[j] - r.z[i]; const l = Math.hypot(dx, dz) || 1; ex[i] = dx / l; ez[i] = dz / l; }
  for (let i = 0; i < n; i++) {
    const h = (i + n - 1) % n, sh = seam(h), si = seam(i);
    // outward normal of an edge (interior on the right): (-dz, dx)
    const n1x = -ez[h], n1z = ex[h], n2x = -ez[i], n2z = ex[i];
    let bx, bz, c;
    if (sh !== si) {
      const [ux, uz, nx, nz] = sh ? [ex[h], ez[h], n2x, n2z] : [-ex[i], -ez[i], n1x, n1z];
      c = ux * nx + uz * nz;
      if (c > 0.3) { mx[i] = ux / c; mz[i] = uz / c; continue; }
      bx = nx; bz = nz;
    } else {
      bx = n1x + n2x; bz = n1z + n2z; const bl = Math.hypot(bx, bz);
      if (bl < 1e-6) { bx = n2x; bz = n2z; } else { bx /= bl; bz /= bl; }
    }
    c = Math.max(0.4, bx * n2x + bz * n2z);
    mx[i] = bx / c; mz[i] = bz / c;
  }
  return { mx, mz, ex, ez };
}

/** geometry buffer: position, normal, surface attributes (kind, brightness, cos 2a, sin 2a) */
class GB {
  constructor() { this.p = []; this.nm = []; this.s = []; this.i = []; }
  v(x, y, z, nx, ny, nz, kind, br, c2, s2) { this.p.push(x, y, z); this.nm.push(nx, ny, nz); this.s.push(kind, br, c2, s2); return this.p.length / 3 - 1; }
  t(a, b, c, up = 1) { // winding so the face looks along +y (up = 1), or along the stored normal (up = 0)
    const P = this.p, ax = P[a * 3], ay = P[a * 3 + 1], az = P[a * 3 + 2];
    const ux = P[b * 3] - ax, uy = P[b * 3 + 1] - ay, uz = P[b * 3 + 2] - az, vx = P[c * 3] - ax, vy = P[c * 3 + 1] - ay, vz = P[c * 3 + 2] - az;
    const cx = uy * vz - uz * vy, cy = uz * vx - ux * vz, cz = ux * vy - uy * vx;
    const d = up ? cy : cx * this.nm[a * 3] + cy * this.nm[a * 3 + 1] + cz * this.nm[a * 3 + 2];
    if (d >= 0) this.i.push(a, b, c); else this.i.push(a, c, b);
  }
  geometry() {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(this.p, 3));
    g.setAttribute('normal', new THREE.Float32BufferAttribute(this.nm, 3));
    g.setAttribute('surf', new THREE.Float32BufferAttribute(this.s, 4));
    g.setIndex(this.p.length / 3 > 65535 ? new THREE.Uint32BufferAttribute(this.i, 1) : new THREE.Uint16BufferAttribute(this.i, 1));
    g.computeBoundingSphere();
    return g;
  }
}

/** a 512x512 RGBA noise tile: r fine grain, g soft blotches, b crack network, a light aggregate speckles */
function noiseTexture() {
  const N = 512, d = new Uint8Array(N * N * 4);
  let seed = 1860; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const lattice = (cells) => { const L = new Float32Array(cells * cells); for (let i = 0; i < L.length; i++) L[i] = rnd(); return L; };
  const smoothNoise = (L, cells, x, y) => {
    const fx = x / N * cells, fy = y / N * cells, x0 = Math.floor(fx), y0 = Math.floor(fy), tx = fx - x0, ty = fy - y0;
    const sx = tx * tx * (3 - 2 * tx), sy = ty * ty * (3 - 2 * ty), g = (i, j) => L[((j % cells + cells) % cells) * cells + ((i % cells + cells) % cells)];
    return (g(x0, y0) * (1 - sx) + g(x0 + 1, y0) * sx) * (1 - sy) + (g(x0, y0 + 1) * (1 - sx) + g(x0 + 1, y0 + 1) * sx) * sy;
  };
  const L1 = lattice(4), L2 = lattice(9), L3 = lattice(23), L4 = lattice(128), L5 = lattice(256);
  const cv = document.createElement('canvas'); cv.width = cv.height = N;
  const cx = cv.getContext('2d'); cx.fillStyle = '#000'; cx.fillRect(0, 0, N, N);
  cx.strokeStyle = '#fff'; cx.lineCap = 'round'; cx.lineJoin = 'round';
  for (let k = 0; k < 26; k++) {          // cracks: wobbly walks, drawn wrapped so the tile repeats
    let x = rnd() * N, y = rnd() * N, a = rnd() * Math.PI * 2; const pts = [[x, y]], len = 40 + rnd() * 160;
    for (let s = 0; s < len; s += 4) { a += (rnd() - 0.5) * 0.9; x += Math.cos(a) * 4; y += Math.sin(a) * 4; pts.push([x, y]); }
    cx.lineWidth = k < 9 ? 3.2 : 1.3;      // the wide ones are sealed with bitumen
    for (const ox of [-N, 0, N]) for (const oy of [-N, 0, N]) { cx.beginPath(); pts.forEach(([px, py], i) => i ? cx.lineTo(px + ox, py + oy) : cx.moveTo(px + ox, py + oy)); cx.stroke(); }
  }
  const cr = cx.getImageData(0, 0, N, N).data;
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
    const i = (y * N + x) * 4;
    d[i] = Math.round(255 * (0.55 * rnd() + 0.45 * smoothNoise(L5, 256, x, y)));
    d[i + 1] = Math.round(255 * (0.55 * smoothNoise(L1, 4, x, y) + 0.3 * smoothNoise(L2, 9, x, y) + 0.15 * smoothNoise(L3, 23, x, y)));
    d[i + 2] = cr[i];
    d[i + 3] = Math.round(255 * (rnd() > 0.93 ? 0.6 + 0.4 * rnd() : 0.25 * smoothNoise(L4, 128, x, y)));
  }
  const t = new THREE.DataTexture(d, N, N, THREE.RGBAFormat);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.generateMipmaps = true; t.anisotropy = 8; t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter;
  t.needsUpdate = true;
  return t;
}

const SURF_GLSL = `
float hsh(vec2 p) { vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
// stones of size sz in running bond (bond 0.5) or stack bond (0): x stone colour, y 1 inside a stone, 0 in a joint
vec2 stones(vec2 uv, vec2 sz, float bond, float joint) {
  vec2 g = uv / sz; g.x += bond * mod(floor(g.y), 2.0);
  vec2 id = floor(g), f = fract(g), fw = fwidth(g), j = joint / sz;
  vec2 e = smoothstep(j - fw, j + fw, min(f, 1.0 - f));
  float inside = mix(e.x * e.y, 0.86, smoothstep(0.15, 0.45, max(fw.x, fw.y)));
  return vec2(hsh(id + 17.0), inside);
}
vec3 streetSurface(vec4 sv, vec3 W) {
  float kind = floor(sv.x + 0.5), br = sv.y;
  vec2 xz = W.xz;
  float th = 0.5 * atan(sv.w, sv.z + 1e-5);
  vec2 dv = vec2(cos(th), sin(th));
  vec2 uv = vec2(dot(xz, dv), dot(xz, vec2(-dv.y, dv.x)));
  vec4 nf = texture2D(tNoise, xz / 1.9), nm = texture2D(tNoise, xz / 31.0 + 0.27), nc = texture2D(tNoise, xz / 9.7 + 0.61);
  vec3 col;
  if (kind < 0.5 || kind > 7.5 && kind < 8.5) {                      // asphalt
    float b = pow(clamp((br * 255.0 - 30.0) / 255.0, 0.2, 0.85), 2.2);
    col = vec3(b) * vec3(0.99, 1.0, 1.03);
    col *= 0.86 + 0.28 * nm.g;                                         // older and newer stretches
    col *= 0.9 + 0.2 * nc.g;
    col *= 0.78 + 0.44 * nf.r;                                         // grain
    col = mix(col, col * 1.55 + 0.03, smoothstep(0.55, 0.9, nf.a));    // light aggregate
    // patches (Flickstellen): darker rectangles along the road, edged with a bitumen seal
    vec2 cs = vec2(11.0, 3.6), cell = floor(uv / cs), lp = fract(uv / cs);
    float hp = hsh(cell + 3.1);
    if (hp > 0.92) {
      vec2 a0 = vec2(0.1 + 0.3 * hsh(cell + 5.7), 0.15), a1 = a0 + vec2(0.25 + 0.3 * hsh(cell + 9.2), 0.45 + 0.35 * hsh(cell + 1.3));
      vec2 fw = fwidth(lp);
      vec2 ins = smoothstep(a0 - fw, a0 + fw, lp) * (1.0 - smoothstep(a1 - fw, a1 + fw, lp));
      float r = ins.x * ins.y;
      vec2 bd = min(abs(lp - a0), abs(lp - a1)) * cs;
      float seal = r * (1.0 - smoothstep(0.03, 0.06, min(bd.x, bd.y)));
      col = mix(col, col * 0.84, r); col = mix(col, vec3(0.04), seal * 0.7);
    }
    float crack = nc.b * smoothstep(0.52, 0.7, nm.r) * (1.0 - smoothstep(0.4, 1.2, length(fwidth(xz / 9.7)) * 512.0));
    col = mix(col, vec3(0.035), crack * 0.85);
  } else if (kind < 1.5) {                                             // gutter: 2-3 rows of light concrete setts
    vec2 s = stones(uv, vec2(0.16, 0.16), 0.0, 0.006);
    col = vec3(0.50, 0.50, 0.49) * (0.9 + 0.18 * s.x) * (0.88 + 0.24 * nf.r);
    col = mix(col * 0.45, col, s.y);
    col *= 0.85 + 0.15 * nm.g;
  } else if (kind < 2.5 || kind > 8.5 && kind < 9.5) {                 // curb / its face: concrete, a joint every metre
    vec2 s = stones(uv, vec2(1.0, 4.0), 0.0, 0.004);
    col = vec3(0.56, 0.56, 0.54) * (0.94 + 0.1 * s.x) * (0.9 + 0.2 * nf.r);
    col = mix(col * 0.5, col, s.y);
  } else if (kind < 3.5) {                                             // sidewalk: grey concrete pavers 20/10 in running bond
    vec2 s = stones(uv, vec2(0.2, 0.1), 0.5, 0.004);
    float b = pow(clamp((br * 255.0 - 22.0) / 255.0, 0.3, 0.9), 2.2);
    col = vec3(b) * vec3(1.0, 0.99, 0.96) * (0.88 + 0.22 * s.x) * (0.88 + 0.24 * nf.r);
    col = mix(col * 0.5, col, s.y);
    col *= 0.88 + 0.2 * nm.g;
  } else if (kind < 4.5) {                                             // paved strip (Schrammbord with the lamps): 20/20 grey
    vec2 s = stones(uv, vec2(0.2, 0.2), 0.5, 0.005);
    float b = pow(clamp((br * 255.0 - 30.0) / 255.0, 0.25, 0.85), 2.2);
    col = vec3(b) * (0.9 + 0.2 * s.x) * (0.88 + 0.24 * nf.r);
    col = mix(col * 0.5, col, s.y);
  } else if (kind < 5.5) {                                             // edging stone (Rasenbord)
    vec2 s = stones(uv, vec2(1.0, 4.0), 0.0, 0.004);
    col = vec3(0.58, 0.58, 0.56) * (0.9 + 0.2 * nf.r);
    col = mix(col * 0.55, col, s.y);
  } else if (kind < 6.5) {                                             // footpath: warm grey pavers
    vec2 s = stones(uv, vec2(0.2, 0.1), 0.5, 0.004);
    col = vec3(0.52, 0.49, 0.44) * (0.88 + 0.22 * s.x) * (0.88 + 0.24 * nf.r);
    col = mix(col * 0.5, col, s.y);
    col *= 0.88 + 0.2 * nm.g;
  } else if (kind < 7.5) {                                             // gravel track
    col = vec3(0.50, 0.45, 0.37) * (0.7 + 0.5 * nf.r) * (0.85 + 0.3 * nm.g);
    col = mix(col, vec3(0.62, 0.58, 0.52), smoothstep(0.5, 0.9, nf.a));
  } else {                                                             // paint: white, worn by the tyres
    col = vec3(0.82) * (0.9 + 0.1 * nf.r);
    col = mix(col, vec3(0.28), smoothstep(0.62, 0.9, nm.r * 0.6 + nf.r * 0.5) * 0.6);
  }
  return col;
}`;

/** the street material; the street names painted on the ground map (alpha above 0.62 there) show on top */
function surfaceMaterial(tNoise, offset, labels) {
  const m = new THREE.MeshLambertMaterial({ color: 0xffffff, polygonOffset: true, polygonOffsetFactor: offset, polygonOffsetUnits: offset * 2 });
  m.onBeforeCompile = sh => {
    Object.assign(sh.uniforms, { tNoise: { value: tNoise }, gMap: { value: labels.tex }, gH: { value: labels.H }, labelK: labels.k });
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nattribute vec4 surf; varying vec4 vSurf; varying vec3 vWp;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvSurf = surf; vWp = (modelMatrix * vec4(transformed, 1.0)).xyz;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nuniform sampler2D tNoise, gMap; uniform float gH, labelK; varying vec4 vSurf; varying vec3 vWp;\n' + SURF_GLSL)
      .replace('#include <map_fragment>', `diffuseColor.rgb *= streetSurface(vSurf, vWp);
vec4 gLab = texture2D(gMap, vec2(vWp.x + gH, gH - vWp.z) / (2.0 * gH));
diffuseColor.rgb = mix(diffuseColor.rgb, gLab.rgb, labelK * smoothstep(0.62, 0.8, gLab.a) * smoothstep(35.0, 90.0, distance(vWp, cameraPosition)));`);
  };
  m.customProgramCacheKey = () => 'street' + offset;
  return m;
}

/** R8 mask over the inner square (2048 px, 0.83 m each): 1 where streets cover the terrain. The terrain shader drops
 *  its fragments there, so the terrain never shows through a street. Eroded by a pixel so it never opens a hole beside one. */
function roadMask(S, H) {
  const N = 2048, k = N / (2 * H);
  const cv = document.createElement('canvas'); cv.width = cv.height = N;
  const cx = cv.getContext('2d');
  const add = (P, pk, nattr, nextra) => {
    for (const pg of unpack(pk, nattr, nextra)) for (const r of pg.rings) {
      for (let i = 0; i < r.x.length; i++) { const X = (r.x[i] + H) * k, Y = (r.z[i] + H) * k; if (i) P.lineTo(X, Y); else P.moveTo(X, Y); }
      P.closePath();
    }
  };
  // one path: the tiles share their seams, so filling them together leaves no antialiased seam lines
  const car = new Path2D(), all = new Path2D();
  add(car, S.A, 4, 0); all.addPath(car); add(all, S.S, 2, 1); add(all, S.W, 1, 1);
  cx.fillStyle = '#fff'; cx.fill(all, 'nonzero');
  cx.strokeStyle = '#fff'; cx.lineJoin = 'round'; cx.lineWidth = 0.4 * k; cx.stroke(car);   // across the curb to the side strips
  const src = cx.getImageData(0, 0, N, N).data, a = new Uint8Array(N * N), b = new Uint8Array(N * N);
  for (let i = 0; i < N * N; i++) a[i] = src[i * 4 + 3];
  for (let y = 0; y < N; y++) { const o = y * N; for (let x = 0; x < N; x++) b[o + x] = Math.min(a[o + Math.max(x - 1, 0)], a[o + x], a[o + Math.min(x + 1, N - 1)]); }
  for (let y = 0; y < N; y++) {
    const o0 = Math.max(y - 1, 0) * N, o1 = y * N, o2 = Math.min(y + 1, N - 1) * N;
    for (let x = 0; x < N; x++) a[o1 + x] = Math.min(b[o0 + x], b[o1 + x], b[o2 + x]);
  }
  const t = new THREE.DataTexture(a, N, N, THREE.RedFormat, THREE.UnsignedByteType);
  t.magFilter = t.minFilter = THREE.LinearFilter; t.generateMipmaps = false; t.needsUpdate = true;
  return t;
}

/** a canvas texture */
function canvasTex(w, h, draw, srgb = true) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c); if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

function manholeTex() {   // cast iron cover D400, 625 mm clear opening, in its frame
  return canvasTex(256, 256, (x, w) => {
    const c = w / 2;
    x.fillStyle = '#5b5c5d'; x.beginPath(); x.arc(c, c, c - 1, 0, Math.PI * 2); x.fill();
    x.fillStyle = '#3d3e40'; x.beginPath(); x.arc(c, c, c * 0.8, 0, Math.PI * 2); x.fill();
    x.save(); x.beginPath(); x.arc(c, c, c * 0.78, 0, Math.PI * 2); x.clip();
    x.fillStyle = '#4c4d4f';
    for (let i = -10; i <= 10; i++) for (let j = -10; j <= 10; j++) if ((i + j) % 2 === 0) x.fillRect(c + i * 12 - 4, c + j * 12 - 4, 8, 8);
    x.restore();
    x.strokeStyle = '#2c2d2e'; x.lineWidth = 5; x.beginPath(); x.arc(c, c, c * 0.8, 0, Math.PI * 2); x.stroke();
    x.fillStyle = '#2a2a2b'; for (const a of [0.6, 3.74]) { x.beginPath(); x.ellipse(c + Math.cos(a) * c * 0.6, c + Math.sin(a) * c * 0.6, 9, 5, a, 0, Math.PI * 2); x.fill(); }
  });
}
function gullyTex() {     // Aufsatz 500x500 with slots along the curb
  return canvasTex(128, 128, (x, w) => {
    x.fillStyle = '#56585a'; x.fillRect(0, 0, w, w);
    x.fillStyle = '#404143'; x.fillRect(10, 10, w - 20, w - 20);
    x.fillStyle = '#111'; for (let i = 0; i < 9; i++) x.fillRect(18 + i * 10.4, 18, 5, w - 36);
  });
}

/** a street name plate (Zeichen 437): white, black border, black DIN-like lettering; one or two lines */
function namePlate(name, font) {
  let lines = [name];
  if (name.length > 20) { const k = name.lastIndexOf('-', 22) > 6 ? name.lastIndexOf('-', 22) + 1 : name.lastIndexOf(' ', 22) > 6 ? name.lastIndexOf(' ', 22) + 1 : 0; if (k) lines = [name.slice(0, k), name.slice(k)]; }
  const H = lines.length === 1 ? 128 : 200, Wp = 640;
  const tex = canvasTex(Wp, H, (x, w, h) => {
    x.fillStyle = '#f7f7f4'; x.fillRect(0, 0, w, h);
    x.strokeStyle = '#151515'; x.lineWidth = 7; x.strokeRect(10, 10, w - 20, h - 20);
    x.fillStyle = '#151515'; x.textAlign = 'center'; x.textBaseline = 'middle';
    const fs = lines.length === 1 ? 62 : 58;
    lines.forEach((l, i) => {
      x.font = `600 ${fs}px ${font}`;
      const mw = x.measureText(l).width, sc = Math.min(1, (w - 56) / mw);
      x.save(); x.translate(w / 2, lines.length === 1 ? h / 2 + 3 : 58 + i * 84); x.scale(sc, 1); x.fillText(l, 0, 0); x.restore();
    });
  });
  return { tex, w: 0.9, h: lines.length === 1 ? 0.18 : 0.28 };
}
function signTex(kind) {
  if (kind === 1) return canvasTex(256, 320, (x, w, h) => {            // Zeichen 274.1: Tempo-30-Zone
    x.fillStyle = '#f5f5f2'; x.fillRect(0, 0, w, h); x.strokeStyle = '#151515'; x.lineWidth = 5; x.strokeRect(8, 8, w - 16, h - 16);
    x.fillStyle = '#151515'; x.font = '600 52px Barlow, sans-serif'; x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillText('ZONE', w / 2, 52);
    x.fillStyle = '#c4161c'; x.beginPath(); x.arc(w / 2, 196, 96, 0, Math.PI * 2); x.fill();
    x.fillStyle = '#fff'; x.beginPath(); x.arc(w / 2, 196, 74, 0, Math.PI * 2); x.fill();
    x.fillStyle = '#151515'; x.font = '600 92px Barlow, sans-serif'; x.fillText('30', w / 2, 200);
  });
  if (kind === 2) return canvasTex(256, 256, (x, w) => {               // Zeichen 205: give way
    x.fillStyle = '#c4161c'; x.beginPath(); x.moveTo(6, 22); x.lineTo(w - 6, 22); x.lineTo(w / 2, w - 18); x.closePath(); x.fill();
    x.fillStyle = '#f5f5f2'; x.beginPath(); x.moveTo(46, 45); x.lineTo(w - 46, 45); x.lineTo(w / 2, w - 66); x.closePath(); x.fill();
  });
  return canvasTex(256, 256, (x, w) => {                               // Zeichen 357: dead end
    x.fillStyle = '#1d5aa8'; x.fillRect(0, 0, w, w); x.strokeStyle = '#f5f5f2'; x.lineWidth = 8; x.strokeRect(10, 10, w - 20, w - 20);
    x.fillStyle = '#f5f5f2'; x.fillRect(w / 2 - 28, 92, 56, 130);
    x.fillStyle = '#c4161c'; x.fillRect(w / 2 - 78, 52, 156, 44);
  });
}

export function buildStreets(env) {
  const { data, scene, tIn, nIn, stepIn, H, font } = env;
  const labels = { tex: env.groundTex || null, H, k: env.labelK || { value: 0 } };
  const S = data.streets;
  if (!S) return null;
  // exact height of the terrain mesh (its triangles, not a bilinear surface)
  const hAt = (x, z) => {
    let c = (x + H) / stepIn, r = (z + H) / stepIn;
    c = Math.min(Math.max(c, 0), nIn - 1.001); r = Math.min(Math.max(r, 0), nIn - 1.001);
    const c0 = c | 0, r0 = r | 0, u = c - c0, v = r - r0, i = r0 * nIn + c0;
    const a = tIn[i], b = tIn[i + 1], d = tIn[i + nIn], e = tIn[i + nIn + 1];
    return (u + v <= 1 ? a + (b - a) * u + (d - a) * v : e + (d - e) * (1 - u) + (b - e) * (1 - v)) / 10;
  };
  const nAt = (x, z) => { // smooth terrain normal, like the vertex normals of the terrain mesh
    const s = stepIn, dx = (hAt(x + s, z) - hAt(x - s, z)) / (2 * s), dz = (hAt(x, z + s) - hAt(x, z - s)) / (2 * s), l = Math.hypot(dx, 1, dz);
    return [-dx / l, 1 / l, -dz / l];
  };
  const top = new GB(), sides = new GB(), paint = new GB();
  let failed = 0;
  const tops = [], topsK = [];   // the surfaces you can ride on, for the physics: [x0, y0, z0, x1, ...] triangles and their kinds
  const V = new THREE.Vector2();

  /** the main direction of a polygon as (cos 2a, sin 2a): length-weighted over its real edges (not the tile seams) */
  const polyDir = (rings, seam) => {
    let c = 0, s = 0;
    for (const r of rings) for (let i = 0; i < r.n; i++) {
      if (seam(r, i)) continue;
      const j = (i + 1) % r.n, dx = r.x[j] - r.x[i], dz = r.z[j] - r.z[i], l2 = dx * dx + dz * dz;
      if (l2 < 1e-6) continue;
      c += (dx * dx - dz * dz) / Math.sqrt(l2); s += 2 * dx * dz / Math.sqrt(l2);
    }
    const l = Math.hypot(c, s);
    return l > 1e-6 ? [c / l, s / l] : [1, 0];
  };
  /** triangulate a polygon (rings already densified and oriented), subdivide to MAXLEN, lay it on the terrain */
  function fill(rings, kindOf, raiseOf, brOf, dirOf) {
    const contour = [], holes = [], all = [];
    rings.forEach((r, k) => {
      const pts = []; for (let i = 0; i < r.n; i++) { pts.push(new THREE.Vector2(r.x[i], r.z[i])); all.push([r, i]); }
      if (k === 0) contour.push(...pts); else holes.push(pts);
    });
    let faces;
    try { faces = THREE.ShapeUtils.triangulateShape(contour, holes); } catch (e) { failed++; return; }
    const base = all.map(([r, i]) => [r.x[i], r.z[i], raiseOf(r, i), brOf(r, i), ...dirOf(r, i)]);
    const cache = new Map(), idx = [];
    const vid = new Map();
    const emit = q => { // q: [x, z, raise, br, c2, s2]
      const y = hAt(q[0], q[1]) + LIFT + q[2], n = nAt(q[0], q[1]);
      return top.v(q[0], y, q[1], n[0], n[1], n[2], kindOf, q[3], q[4], q[5]);
    };
    const P = base.slice();
    const get = i => { if (!vid.has(i)) vid.set(i, emit(P[i])); return vid.get(i); };
    const mid = (i, j) => {
      const key = i < j ? i * 1e7 + j : j * 1e7 + i;
      if (!cache.has(key)) { const a = P[i], b = P[j]; P.push(a.map((v, k) => (v + b[k]) / 2)); cache.set(key, P.length - 1); }
      return cache.get(key);
    };
    const len2 = (i, j) => (P[i][0] - P[j][0]) ** 2 + (P[i][1] - P[j][1]) ** 2;
    const stack = faces.map(f => [f[0], f[1], f[2]]);
    while (stack.length) {
      const [a, b, c] = stack.pop();
      const ab = len2(a, b), bc = len2(b, c), ca = len2(c, a), m = Math.max(ab, bc, ca);
      if (m <= MAXLEN * MAXLEN || stack.length > 4e6) {
        const A = get(a), B = get(b), C = get(c); top.t(A, B, C);
        tops.push(P[a][0], top.p[A * 3 + 1], P[a][1], P[b][0], top.p[B * 3 + 1], P[b][1], P[c][0], top.p[C * 3 + 1], P[c][1]); topsK.push(kindOf);
        continue;
      }
      if (m === ab) { const d = mid(a, b); stack.push([a, d, c], [d, b, c]); }
      else if (m === bc) { const d = mid(b, c); stack.push([a, b, d], [a, d, c]); }
      else { const d = mid(c, a); stack.push([a, b, d], [d, b, c]); }
    }
  }

  /** a strip along the ring edges i selected: inner line at offset o0(i), outer at o1(i) (outward, metres),
   *  heights h0(i), h1(i) above the road; normal null = lying (+y), 'in' = vertical facing into the polygon */
  function strip(G, r, mt, sel, o0, o1, h0, h1, kind, br, normal, ride) {
    const n = r.n;
    for (let i = 0; i < n; i++) {
      if (!sel(i)) continue;
      const j = (i + 1) % n, a2 = Math.atan2(r.z[j] - r.z[i], r.x[j] - r.x[i]), c2 = Math.cos(2 * a2), s2 = Math.sin(2 * a2);
      const vs = [];
      for (const k of [i, j]) {
        const g = hAt(r.x[k], r.z[k]) + LIFT;
        let nx = 0, ny = 1, nz = 0;
        if (normal) { const l = (Math.hypot(mt.mx[k], mt.mz[k]) || 1) * (normal === 'in' ? -1 : 1); nx = mt.mx[k] / l; nz = mt.mz[k] / l; ny = 0; }
        else { const t = nAt(r.x[k], r.z[k]); nx = t[0]; ny = t[1]; nz = t[2]; }
        vs.push(G.v(r.x[k] + mt.mx[k] * o0(i), g + h0(i), r.z[k] + mt.mz[k] * o0(i), nx, ny, nz, kind, br(i), c2, s2),
                G.v(r.x[k] + mt.mx[k] * o1(i), g + h1(i), r.z[k] + mt.mz[k] * o1(i), nx, ny, nz, kind, br(i), c2, s2));
      }
      const up = normal ? 0 : 1;
      G.t(vs[0], vs[2], vs[1], up); G.t(vs[1], vs[2], vs[3], up);
      if (ride) for (const t of [[vs[0], vs[2], vs[1]], [vs[1], vs[2], vs[3]]]) { for (const v of t) tops.push(G.p[v * 3], G.p[v * 3 + 1], G.p[v * 3 + 2]); topsK.push(kind); }
    }
  }

  // ---- carriageway: asphalt, gutters (Pflasterrinne), curbs (Hochbord, lowered at drives, flush Tiefbord)
  const curbLines = [];   // raised curb faces for the physics: x0, z0, x1, z1 (the asphalt edge) and the step height
  for (const pg of unpack(S.A, 4, 0)) {
    const rings = pg.rings.map(r => densify(r, 4, DENS, [false, false, true, true]));
    orient(rings);
    const pd = polyDir(rings, (r, i) => r.a[i * 4 + 1] === SEAM);
    fill(rings, K.asphalt, () => 0, (r, i) => r.a[i * 4 + 2] / 255, () => pd);
    for (const r of rings) {
      const code = i => r.a[i * 4 + 1], seam = i => code(i) === SEAM, mt = miters(r, seam);
      const gut = i => seam(i) ? 0 : r.a[i * 4] / 100, curb = i => code(i) >= 1 && code(i) <= 3, step = i => code(i) === 2 || code(i) === 3;
      strip(top, r, mt, i => gut(i) > 0, i => -gut(i), () => 0, () => 0.003, () => 0.003, K.gutter, () => 0.7, null, false);
      const hIn = i => code(i) === 2 ? RAISE : code(i) === 3 ? LOWER : 0.006, hOut = i => step(i) ? RAISE : 0.006;
      strip(top, r, mt, curb, () => 0, () => CURB, hIn, hOut, K.curb, () => 0.7, null, true);
      strip(sides, r, mt, step, () => 0, () => 0, () => -0.02, hIn, K.face, () => 0.7, 'in', false);
      for (let i = 0; i < r.n; i++) if (step(i)) { const j = (i + 1) % r.n; curbLines.push(r.x[i], r.z[i], r.x[j], r.z[j], code(i) === 2 ? RAISE : LOWER); }
    }
  }
  // ---- side strips: raised sidewalks behind a Hochbord, flush paved strips; an edging stone towards the gardens
  for (const pg of unpack(S.S, 2, 1)) {
    const raised = pg.extra[0] === 1;
    const rings = pg.rings.map(r => densify(r, 2, DENS, [false, true]));
    orient(rings);
    const h = raised ? RAISE : 0.006;
    const pd = polyDir(rings, (r, i) => r.a[i * 2] !== 1);
    fill(rings, raised ? K.walk : K.strip, () => h, (r, i) => r.a[i * 2 + 1] / 255, () => pd);
    for (const r of rings) {
      // flag per vertex: 1 away from the carriageway, 0 at it, SEAM where a tile seam starts
      const mt = miters(r, i => r.a[i * 2] === SEAM), outer = i => r.a[i * 2] === 1 && r.a[((i + 1) % r.n) * 2] !== 0;
      strip(top, r, mt, outer, () => -EDGE, () => 0, () => h + 0.004, () => h + 0.004, K.edge, () => 0.7, null, false);
      if (raised) strip(sides, r, mt, outer, () => 0, () => 0, () => -0.12, () => h + 0.004, K.edge, () => 0.7, 'out', false);
    }
  }
  // ---- footpaths, cycle paths and field tracks
  for (const pg of unpack(S.W, 1, 1)) {
    const kind = pg.extra[0];
    const rings = pg.rings.map(r => densify(r, 1, DENS));
    orient(rings);
    const pd = polyDir(rings, (r, i) => r.a[i] === SEAM);
    fill(rings, kind === 0 ? K.path : kind === 1 ? K.pathAsphalt : K.gravel, () => 0, () => 0.72, () => pd);
    if (kind === 0) for (const r of rings) { const seam = i => r.a[i] === SEAM; strip(top, r, miters(r, seam), i => !seam(i), () => -EDGE, () => 0, () => 0.004, () => 0.004, K.edge, () => 0.7, null, false); }
  }

  // ---- the riding surface for the game: triangles in a grid, raised curbs as low walls
  const CELL = 4, grid = new Map();
  const nt = tops.length / 9;
  for (let t = 0; t < nt; t++) {
    const o = t * 9;
    const x0 = Math.min(tops[o], tops[o + 3], tops[o + 6]), x1 = Math.max(tops[o], tops[o + 3], tops[o + 6]);
    const z0 = Math.min(tops[o + 2], tops[o + 5], tops[o + 8]), z1 = Math.max(tops[o + 2], tops[o + 5], tops[o + 8]);
    for (let cx = Math.floor(x0 / CELL); cx <= Math.floor(x1 / CELL); cx++) for (let cz = Math.floor(z0 / CELL); cz <= Math.floor(z1 / CELL); cz++) {
      const k = cx * 100000 + cz; let l = grid.get(k); if (!l) grid.set(k, l = []); l.push(t);
    }
  }
  const tri = new Float32Array(tops), triK = Uint8Array.from(topsK);
  let lastKind = -1;
  /** height of the street surface at x, z (the highest one: curbs and sidewalks over the road), or null */
  function heightAt(x, z) {
    lastKind = -1;
    const l = grid.get(Math.floor(x / CELL) * 100000 + Math.floor(z / CELL));
    if (!l) return null;
    let best = null;
    for (const t of l) {
      const o = t * 9, ax = tri[o], az = tri[o + 2], bx = tri[o + 3], bz = tri[o + 5], cx = tri[o + 6], cz = tri[o + 8];
      const d = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz);
      if (Math.abs(d) < 1e-9) continue;
      const w0 = ((bz - cz) * (x - cx) + (cx - bx) * (z - cz)) / d, w1 = ((cz - az) * (x - cx) + (ax - cx) * (z - cz)) / d, w2 = 1 - w0 - w1;
      if (w0 < -1e-4 || w1 < -1e-4 || w2 < -1e-4) continue;
      const y = w0 * tri[o + 1] + w1 * tri[o + 4] + w2 * tri[o + 7];
      if (best === null || y > best) { best = y; lastKind = triK[t]; }
    }
    return best;
  }
  /** what lies on top at x, z: a kind of K (asphalt, gutter, curb, walk, ...) or -1 off the streets */
  const kindAt = (x, z) => (heightAt(x, z), lastKind);
  const surfY = (x, z) => heightAt(x, z) ?? hAt(x, z) + LIFT;   // on the built surface, not the terrain below it

  // ---- markings: broken centre lines on the main roads, edge lines out of town, Wartelinien at give-way junctions
  const MARK = [{ w: 0.12, on: 3, off: 6 }, { w: 0.12, on: 6, off: 12 }, { w: 0.12, on: 1e9, off: 0 }, { w: 0.3, on: 0.5, off: 0.25 }];
  for (const m of S.marks) {
    const st = MARK[m.t], p = m.p;
    let along = 0;
    for (let i = 0; i + 3 < p.length; i += 2) {
      const x0 = p[i], z0 = p[i + 1], x1 = p[i + 2], z1 = p[i + 3], L = Math.hypot(x1 - x0, z1 - z0);
      if (L < 1e-3) continue;
      const dx = (x1 - x0) / L, dz = (z1 - z0) / L, nx = -dz * st.w / 2, nz = dx * st.w / 2;
      const a2 = Math.atan2(dz, dx), c2 = Math.cos(2 * a2), s2 = Math.sin(2 * a2);
      let s = 0;
      while (s < L) {
        const ph = (along + s) % (st.on + st.off);
        const inOn = ph < st.on, seg = Math.min(L - s, inOn ? st.on - ph : st.on + st.off - ph, 1.0);
        if (inOn) {
          const xa = x0 + dx * s, za = z0 + dz * s, xb = x0 + dx * (s + seg), zb = z0 + dz * (s + seg);
          const ya = surfY(xa, za) + 0.003, yb = surfY(xb, zb) + 0.003;
          const v0 = paint.v(xa + nx, ya, za + nz, 0, 1, 0, K.paint, 1, c2, s2), v1 = paint.v(xa - nx, ya, za - nz, 0, 1, 0, K.paint, 1, c2, s2);
          const v2 = paint.v(xb + nx, yb, zb + nz, 0, 1, 0, K.paint, 1, c2, s2), v3 = paint.v(xb - nx, yb, zb - nz, 0, 1, 0, K.paint, 1, c2, s2);
          paint.t(v0, v2, v1); paint.t(v1, v2, v3);
        }
        s += seg;
      }
      along += L;
    }
  }

  const tNoise = noiseTexture();
  const group = new THREE.Group(); group.name = 'streets';
  const mTop = surfaceMaterial(tNoise, -2, labels), mSides = surfaceMaterial(tNoise, -1, labels), mPaint = surfaceMaterial(tNoise, -4, labels);
  for (const [G, mat] of [[top, mTop], [sides, mSides], [paint, mPaint]]) {
    if (!G.i.length) continue;
    const mesh = new THREE.Mesh(G.geometry(), mat);
    mesh.receiveShadow = true; mesh.matrixAutoUpdate = false;
    group.add(mesh);
  }

  // ---- furniture
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), one = new THREE.Vector3(1, 1, 1), pv = new THREE.Vector3();
  const place = (mesh, i, x, y, z, a) => { e.set(0, a, 0); q.setFromEuler(e); m4.compose(pv.set(x, y, z), q, one); mesh.setMatrixAt(i, m4); };
  const lam = (c, map) => new THREE.MeshLambertMaterial({ color: c, map: map || null });
  {   // manhole covers and gullies lie in the road
    const holes = S.holes, gl = S.gullies;
    const mh = new THREE.InstancedMesh(new THREE.CircleGeometry(0.39, 24).rotateX(-Math.PI / 2), lam(0xffffff, manholeTex()), holes.length);
    holes.forEach(([x, z], i) => place(mh, i, x, surfY(x, z) + 0.004, z, i * 1.3));
    const gu = new THREE.InstancedMesh(new THREE.PlaneGeometry(0.5, 0.5).rotateX(-Math.PI / 2), lam(0xffffff, gullyTex()), gl.length);
    gl.forEach(([x, z, a], i) => place(gu, i, x, surfY(x, z) + 0.004, z, a));
    for (const m of [mh, gu]) { m.material.polygonOffset = true; m.material.polygonOffsetFactor = -5; m.material.polygonOffsetUnits = -10; m.receiveShadow = true; group.add(m); }
  }
  {   // delineator posts out of town: white, a black band with the reflector
    const P = S.posts;
    const g = new THREE.BoxGeometry(0.1, 1.0, 0.12).translate(0, 0.5, 0);
    const col = [], pos = g.attributes.position;
    for (let i = 0; i < pos.count; i++) { const y = pos.getY(i); const c = y > 0.72 && y < 0.92 ? 0.06 : 0.92; col.push(c, c, c); }
    g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
    const im = new THREE.InstancedMesh(g, new THREE.MeshLambertMaterial({ vertexColors: true }), P.length);
    P.forEach(([x, z, a], i) => place(im, i, x, hAt(x, z), z, a));
    im.castShadow = true; group.add(im);
  }
  const signs = new THREE.Group(); group.add(signs);
  {   // signs on galvanised posts
    const poleG = new THREE.CylinderGeometry(0.03, 0.03, 1, 8).translate(0, 0.5, 0);
    const poleM = lam(0xa9adb1), backM = lam(0x9a9d9f);
    const plateCache = new Map(), signMats = {};
    const plate = (w, h, mat) => new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
    for (const sg of S.signs) {
      const [x, z, a, kind] = sg;
      const g0 = hAt(x, z) + LIFT;
      const pole = new THREE.Mesh(poleG, poleM); pole.position.set(x, g0, z); pole.castShadow = true;
      const top = kind === 0 ? 2.75 : 2.6;
      pole.scale.y = top; signs.add(pole);
      if (kind === 0) {
        const plates = [[sg[4], sg[2]], [sg[6], sg[5]]].filter(([ni]) => ni >= 0);
        plates.forEach(([ni, ang], k) => {
          const name = S.names[ni];
          if (!plateCache.has(name)) { const p = namePlate(name, font); plateCache.set(name, { p, m: lam(0xffffff, p.tex) }); }
          const { p, m } = plateCache.get(name);
          const grp = new THREE.Group(); grp.position.set(x, g0 + top - 0.12 - k * (p.h + 0.05), z); grp.rotation.y = ang;
          const f = plate(p.w, p.h, m), b = plate(p.w, p.h, m); f.position.z = 0.015; b.position.z = -0.015; b.rotation.y = Math.PI;
          const edge = new THREE.Mesh(new THREE.BoxGeometry(p.w, p.h, 0.028), backM);
          f.castShadow = edge.castShadow = true;
          grp.add(f, b, edge); signs.add(grp);
        });
      } else {
        if (!signMats[kind]) signMats[kind] = lam(0xffffff, signTex(kind));
        const [w, h] = kind === 1 ? [0.6, 0.75] : kind === 2 ? [0.9, 0.9] : [0.6, 0.6];
        const grp = new THREE.Group(); grp.position.set(x, g0 + top - h / 2, z); grp.rotation.y = a + Math.PI / 2;
        let face;
        if (kind === 2) { // the triangle sign: a triangle shape, point down
          const sh = new THREE.Shape(); sh.moveTo(-w / 2, h * 0.43); sh.lineTo(w / 2, h * 0.43); sh.lineTo(0, -h * 0.43); sh.closePath();
          const g = new THREE.ShapeGeometry(sh), uv = g.attributes.uv, ps = g.attributes.position;
          for (let i = 0; i < uv.count; i++) uv.setXY(i, ps.getX(i) / w + 0.5, (ps.getY(i) + h * 0.43) / (h * 0.86) * 0.86 + 0.07);
          face = new THREE.Mesh(g, signMats[kind]);
          const back = new THREE.Mesh(g.clone(), backM); back.rotation.y = Math.PI; back.position.z = -0.01; grp.add(back);
        } else {
          face = plate(w, h, signMats[kind]);
          const back = plate(w, h, backM); back.rotation.y = Math.PI; back.position.z = -0.01; grp.add(back);
        }
        face.position.z = 0.005; face.castShadow = true; grp.add(face); signs.add(grp);
        grp.position.add(new THREE.Vector3(Math.sin(a + Math.PI / 2) * 0.05, 0, Math.cos(a + Math.PI / 2) * 0.05));
      }
    }
  }
  scene.add(group);

  const lamps = S.lamps.map(([x, z, a]) => [x, heightAt(x, z) ?? hAt(x, z), z, a]);
  const poles = [...S.signs.map(([x, z]) => [x, z, 0.05]), ...S.posts.map(([x, z]) => [x, z, 0.07])];
  return { group, heightAt, kindAt, K, curbLines, lamps, poles, signs, tris: nt, mask: roadMask(S, H), failed };
}
