/* Detailed houses from a local file (lokal/haeuser.json), shown instead of the cadastre / LoD2 buildings they cover.

   The file is written on the home server by the export of its own 3D house page (Haussteuerung:
   scripts/wohngebiet_haeuser.py). It holds finished triangles in the house model's frame (x east, height, y south,
   metres), their materials and textures, one matrix from that frame into this map's local metres, and a point inside
   every building of data.json that the models replace. It stays on that machine: floor plans and the neighbours'
   building applications do not belong in this public repository. Without the file nothing changes.

   File format (all arrays little-endian, base64):
     matrix     16 numbers, row-major as THREE.Matrix4.set
     ersetzt    [{ punkt: [x, z], gruppe }]   a point inside each replaced building (local metres)
     materialien[{ name, typ, color, roughness, metalness, opacity, transparent, side, map: texture index, ... }]
     texturen   [{ src: data URL or same-origin path, wrapS, wrapT, repeat, offset, rotation, center, colorSpace, flipY }]
     teile      [{ g: group ('haus', 'haus:moebel', 'haus:innentuer', 'n5', 'n12'), m: material index,
                   p: Float32 xyz, n: Int8 normals (x127), u: Float32 uv (optional), c: Uint8 rgb (optional) }]
*/

export async function loadHouses(url) {
  try {
    const r = await fetch(url, { cache: 'no-cache' });
    if (!r.ok) return null;
    const L = await r.json();
    const ok = L && Array.isArray(L.teile) && Array.isArray(L.materialien) && Array.isArray(L.matrix) && L.matrix.length === 16
      && L.matrix.every(Number.isFinite);
    return ok ? L : null;
  } catch (e) { return null; }
}

const bytes = b64 => { const s = atob(b64), u = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i); return u.buffer; };
const PROPS = ['roughness', 'metalness', 'opacity', 'transparent', 'depthWrite', 'depthTest', 'side', 'alphaTest', 'flatShading',
  'vertexColors', 'emissiveIntensity', 'bumpScale', 'shininess', 'polygonOffset', 'polygonOffsetFactor', 'polygonOffsetUnits',
  'envMapIntensity', 'aoMapIntensity'];
const MAPS = ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'bumpMap', 'emissiveMap', 'alphaMap'];

/* builds the houses; returns { group, top (highest point of the own house, scene units), count (triangles) } */
export function buildHouses(THREE, L, { anisotropy = 4 } = {}) {
  const loader = new THREE.TextureLoader();
  const tex = (L.texturen || []).map(t => {
    if (!t || typeof t.src !== 'string' || !/^(data:image\/(png|jpeg);base64,|\/(?!\/)[\w\-/.]+$)/.test(t.src)) return null;
    const x = loader.load(t.src);
    if (t.wrapS) x.wrapS = t.wrapS; if (t.wrapT) x.wrapT = t.wrapT;
    if (t.repeat) x.repeat.fromArray(t.repeat); if (t.offset) x.offset.fromArray(t.offset); if (t.center) x.center.fromArray(t.center);
    x.rotation = t.rotation || 0; x.colorSpace = t.colorSpace || THREE.NoColorSpace; x.flipY = t.flipY !== false;
    if (t.magFilter) x.magFilter = t.magFilter; if (t.minFilter) x.minFilter = t.minFilter;
    x.anisotropy = anisotropy;
    return x;
  });
  const TYPES = { MeshStandardMaterial: THREE.MeshStandardMaterial, MeshPhysicalMaterial: THREE.MeshStandardMaterial,
    MeshLambertMaterial: THREE.MeshLambertMaterial, MeshPhongMaterial: THREE.MeshPhongMaterial, MeshBasicMaterial: THREE.MeshBasicMaterial };
  const mats = L.materialien.map(j => {
    const M = new (TYPES[j.typ] || THREE.MeshStandardMaterial)();
    for (const k of PROPS) if (j[k] !== undefined && k in M) M[k] = j[k];
    for (const k of ['color', 'emissive', 'specular']) if (Number.isFinite(j[k]) && M[k] && M[k].isColor) M[k].setHex(j[k]);
    if (j.normalScale && M.normalScale) M.normalScale.fromArray(j.normalScale);
    for (const k of MAPS) if (Number.isInteger(j[k]) && tex[j[k]] && k in M) M[k] = tex[j[k]];
    M.name = String(j.name || '');
    return M;
  });
  const withColors = new Map();
  const group = new THREE.Group();
  group.name = 'houses from the home server';
  group.matrixAutoUpdate = false;
  group.matrix.set(...L.matrix);
  let count = 0;
  for (const t of L.teile) {
    let M = mats[t.m];
    if (!M || typeof t.p !== 'string' || typeof t.n !== 'string') continue;
    const P = new Float32Array(bytes(t.p)), N = new Int8Array(bytes(t.n)), n = P.length / 3;
    if (!n || N.length !== n * 3) continue;
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(P, 3));
    g.setAttribute('normal', new THREE.BufferAttribute(N, 3, true));
    if (t.u) { const U = new Float32Array(bytes(t.u)); if (U.length === n * 2) g.setAttribute('uv', new THREE.BufferAttribute(U, 2)); }
    if (t.c) {
      const C = new Uint8Array(bytes(t.c));
      if (C.length === n * 3) {
        g.setAttribute('color', new THREE.BufferAttribute(C, 3, true));
        if (!M.vertexColors) { if (!withColors.has(M)) { const M2 = M.clone(); M2.vertexColors = true; withColors.set(M, M2); } M = withColors.get(M); }
      }
    }
    g.computeBoundingSphere();
    const mesh = new THREE.Mesh(g, M), inside = String(t.g).includes(':');
    mesh.castShadow = !M.transparent && !inside;
    mesh.receiveShadow = !M.transparent;
    if (M.transparent) mesh.renderOrder = 2;
    mesh.userData.group = String(t.g);
    group.add(mesh);
    count += n / 3;
  }
  group.updateMatrixWorld(true);
  let top = -Infinity;
  const box = new THREE.Box3();
  for (const m of group.children) if (m.userData.group === 'haus') { box.setFromObject(m); top = Math.max(top, box.max.y); }
  return { group, top, count };
}

/* the buildings of data.json the models replace: a point of the file lies inside the footprint (outline or a roof face) */
export function replacedTest(L, inPoly) {
  const pts = (L && Array.isArray(L.ersetzt) ? L.ersetzt : []).map(e => e && e.punkt).filter(p => Array.isArray(p) && p.length === 2);
  return b => pts.some(([x, z]) => b.p ? inPoly(b.p, x, z)
    : (b.f || []).some(f => { const q = []; for (let i = 0; i < f.length; i += 3) q.push(f[i], f[i + 1]); return inPoly(q, x, z); }));
}
