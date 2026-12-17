/* Skateboard for the driving mode: a low-poly rider on a board, arcade physics and tricks.
   A vehicle module exports a factory that returns
     { object, state, radius, reset(x, z, heading, y), update(dt, input, env, emit), pose(dt, input, env), ollie(), trick(kind),
       speed(), travelYaw() (direction of travel or null), cameraRig() }
   state: x, y, z (metres, y = height of the wheels' contact), h (heading, 0 = north, clockwise), v (speed along the heading),
   air (in the air), vx / vz (horizontal velocity while in the air).
   env (from fahren.js): ground(x, z), friction(x, z) (rolling resistance in m/s²; from 0.6 on it is a meadow, which brakes
   the more the faster you are), soft(x, z) (extra drag in bushes),
   collide(x, z, r) -> { x, z, nx, nz } or null.
   emit(type, data): 'pop', 'land' ({ air, names, pts }), 'bail' (reason), 'up' (back on the board), 'curb' (stopped by a step). */
import * as THREE from 'three';

const V3 = THREE.Vector3;
const GRAV = 9.81;      // pulls the board down slopes
const G_AIR = 12;       // a little more in the air: snappy jumps
const OLLIE = 4.6;      // take-off speed: about 0.9 m high, 0.75 s in the air
const PUSH = 2.4;       // m/s² from pushing at standstill, less the faster you go
const PUSH_MAX = 7;     // m/s where pushing stops helping (25 km/h); downhill it gets faster
const V_MAX = 16;
const CRASH = 4.2;      // m/s into a wall and you fall
const STEP_UP = 0.06;   // a step higher than this stops the wheels (a 12 cm curb does, a lowered 3 cm one does not)
const CURB_CRASH = 3.2; // m/s into such a step and you fall
export const TRICKS = {
  kickflip: { name: 'Kickflip', pts: 150, dur: 0.42 },
  heelflip: { name: 'Heelflip', pts: 150, dur: 0.42 },
  shuvit: { name: 'Shove-it', pts: 100, dur: 0.36 },
};
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const damp = (a, b, k, dt) => a + (b - a) * (1 - Math.exp(-k * dt));

export function createSkateboard() {
  /* ---------- model: forward is -z, the rider faces +x (regular stance, left foot in front) ---------- */
  const root = new THREE.Group(), rig = new THREE.Group(), board = new THREE.Group(), rider = new THREE.Group();
  root.add(rig); rig.add(board, rider);
  const lam = c => new THREE.MeshLambertMaterial({ color: c });
  const M = { grip: lam('#25272a'), wood: lam('#d39556'), graphic: lam('#c8462e'), metal: lam('#a9adb2'), wheel: lam('#f1ede2'),
    hoodie: lam('#c8462e'), pants: lam('#2f3e56'), shoe: lam('#f3f3f0'), sole: lam('#3a3a3a'), skin: lam('#e2b48d'), helmet: lam('#1f6f8b'), visor: lam('#1d2226') };
  const mesh = (g, m, parent, x = 0, y = 0, z = 0) => { const o = new THREE.Mesh(g, m); o.position.set(x, y, z); o.castShadow = true; parent.add(o); return o; };
  // the board: deck with kicked nose and tail, trucks, wheels; its pivot sits in the deck for the flips
  const DECK = 0.085;
  board.position.y = DECK;
  mesh(new THREE.BoxGeometry(0.21, 0.012, 0.6), M.grip, board, 0, 0.006, 0);
  mesh(new THREE.BoxGeometry(0.205, 0.008, 0.6), M.wood, board, 0, -0.004, 0);
  mesh(new THREE.BoxGeometry(0.2, 0.003, 0.56), M.graphic, board, 0, -0.0095, 0);
  for (const sg of [-1, 1]) {
    const kick = new THREE.Group(); kick.position.set(0, 0, sg * 0.3); kick.rotation.x = sg * 0.38; board.add(kick);
    mesh(new THREE.BoxGeometry(0.21, 0.012, 0.14), M.grip, kick, 0, 0.006, sg * 0.06);
    mesh(new THREE.BoxGeometry(0.205, 0.008, 0.14), M.wood, kick, 0, -0.004, sg * 0.06);
    mesh(new THREE.BoxGeometry(0.16, 0.03, 0.05), M.metal, board, 0, -0.026, sg * 0.21);
  }
  const wheels = [], wheelG = new THREE.CylinderGeometry(0.028, 0.028, 0.034, 12).rotateZ(Math.PI / 2);
  for (const x of [-0.088, 0.088]) for (const z of [-0.21, 0.21]) wheels.push(mesh(wheelG, M.wheel, board, x, 0.028 - DECK, z));
  // the rider: limbs are unit cylinders stretched between joints (two-bone IK for legs and arms)
  const limbG = (r0, r1) => new THREE.CylinderGeometry(r1, r0, 1, 8);
  const limb = (g, m) => mesh(g, m, rider);
  const L = {
    thighF: limb(limbG(0.088, 0.072), M.pants), shinF: limb(limbG(0.07, 0.056), M.pants),
    thighB: limb(limbG(0.088, 0.072), M.pants), shinB: limb(limbG(0.07, 0.056), M.pants),
    uarmF: limb(limbG(0.064, 0.054), M.hoodie), farmF: limb(limbG(0.054, 0.044), M.hoodie),
    uarmB: limb(limbG(0.064, 0.054), M.hoodie), farmB: limb(limbG(0.054, 0.044), M.hoodie),
  };
  const torso = mesh(new THREE.BoxGeometry(0.25, 0.5, 0.39), M.hoodie, rider);
  const pelvis = mesh(new THREE.BoxGeometry(0.22, 0.17, 0.34), M.pants, rider);
  const head = new THREE.Group(); rider.add(head);
  mesh(new THREE.SphereGeometry(0.108, 14, 10), M.skin, head);
  mesh(new THREE.SphereGeometry(0.125, 16, 8, 0, Math.PI * 2, 0, Math.PI * 0.55), M.helmet, head, 0, 0.012, 0);
  mesh(new THREE.BoxGeometry(0.12, 0.022, 0.06), M.helmet, head, 0.0, 0.045, -0.105);
  const neck = mesh(new THREE.CylinderGeometry(0.045, 0.05, 0.1, 8), M.skin, rider);
  const feet = [0, 1].map(() => { const f = new THREE.Group(); rider.add(f); mesh(new THREE.BoxGeometry(0.27, 0.075, 0.105), M.shoe, f, 0.06, 0.03, 0); mesh(new THREE.BoxGeometry(0.275, 0.022, 0.11), M.sole, f, 0.06, -0.012, 0); return f; });
  const hands = [0, 1].map(() => mesh(new THREE.SphereGeometry(0.045, 8, 6), M.skin, rider));

  const _u = new V3(0, 1, 0), _d = new V3(), _q = new THREE.Quaternion();
  function seg(o, a, b) { _d.subVectors(b, a); const l = _d.length() || 1e-4; o.position.addVectors(a, b).multiplyScalar(0.5); o.quaternion.setFromUnitVectors(_u, _d.divideScalar(l)); o.scale.set(1, l, 1); }
  const _t = new V3(), _b = new V3();
  function ik(root, target, l1, l2, hint, out) { // knee / elbow position for a joint chain root -> target
    _d.subVectors(target, root); let dist = _d.length(); _d.divideScalar(dist || 1);
    dist = clamp(dist, 0.02, l1 + l2 - 1e-3);
    const a = (l1 * l1 - l2 * l2 + dist * dist) / (2 * dist), hh = Math.sqrt(Math.max(0, l1 * l1 - a * a));
    _b.copy(hint).addScaledVector(_d, -hint.dot(_d)).normalize();
    out.copy(root).addScaledVector(_d, a).addScaledVector(_b, hh);
    return _t.copy(root).addScaledVector(_d, dist);   // the reachable end point
  }

  /* ---------- state ---------- */
  const s = { x: 0, y: 0, z: 0, h: 0, v: 0, vy: 0, vyG: 0, air: false, vx: 0, vz: 0, airT: 0, spin: 0, trick: null, trickT: 0, done: [],
    bail: 0, bailWhy: '', revert: 0, revYaw: 0, revTx: 0, revTz: 0, pushPh: 0, pushing: false, crouch: 0.25, absorb: 0, lean: 0, rough: false, n: new V3(0, 1, 0), wheel: 0, flipVis: null };
  function reset(x, z, h, y) {
    Object.assign(s, { x, z, h, y, v: 0, vy: 0, vyG: 0, air: false, vx: 0, vz: 0, airT: 0, spin: 0, trick: null, trickT: 0, done: [], bail: 0, revert: 0, absorb: 0, lean: 0 });
    rider.rotation.set(0, 0, 0); rider.position.set(0, 0, 0); board.rotation.set(0, 0, 0);
  }
  let emit = () => {};
  function takeoff(vy) {
    const fx = Math.sin(s.h), fz = -Math.cos(s.h);
    s.air = true; s.vx = fx * s.v; s.vz = fz * s.v; s.vy = vy; s.airT = 0; s.spin = 0; s.done = [];
  }
  function ollie() {
    if (s.air || s.bail > 0 || s.revert > 0) return false;
    takeoff(Math.max(0, s.vyG) + OLLIE); s.y += 0.02; emit('pop'); return true;
  }
  function trick(kind) {
    if (s.bail > 0) return;
    if (!s.air && !ollie()) return;
    if (!s.trick && s.airT < 0.5) { s.trick = kind; s.trickT = 0; s.flipVis = kind; }
  }
  function bail(why) {
    s.bail = 1.6; s.bailWhy = why; s.trick = null; s.flipVis = null;
    if (s.air) { s.v = Math.hypot(s.vx, s.vz) * 0.5; s.h = Math.atan2(s.vx, -s.vz); s.air = false; } else s.v *= 0.45;
    emit('bail', why);
  }
  function land(g) {
    const fx = Math.sin(s.h), fz = -Math.cos(s.h), sp = Math.hypot(s.vx, s.vz), impact = -s.vy, air = s.airT;
    s.y = g; s.air = false;
    let ok = true;
    if (s.trick) { if (s.trickT / TRICKS[s.trick].dur > 0.72) s.done.push(s.trick); else ok = false; s.trick = null; }   // a flip must be (nearly) round
    s.flipVis = null;
    const v = s.vx * fx + s.vz * fz;
    if (sp > 0.6 && Math.abs(v / sp) < 0.6) ok = false;   // landed sideways
    if (impact > 11) ok = false;
    s.vy = 0; s.vyG = 0; s.v = v;
    if (!ok) { bail('land'); return; }
    if (v < -0.5) { s.revert = 0.35; s.revYaw = s.h + Math.PI; s.revTx = fx * v; s.revTz = fz * v; }   // landed backwards: swing the board round (a revert)
    s.absorb = clamp(impact / 8, 0.25, 0.8);
    const names = [], deg = Math.abs(s.spin) * 180 / Math.PI;
    let pts = 0;
    if (deg >= 320) { names.push('360'); pts += 250; } else if (deg >= 150) { names.push('180'); pts += 100; }
    for (const k of s.done) { names.push(TRICKS[k].name); pts += TRICKS[k].pts; }
    if (!names.length && air > 0.45) { names.push('Ollie'); pts += 50; }
    if (names.length > 1) pts = Math.round(pts * 1.25);
    s.done = []; s.spin = 0;
    emit('land', { air, names, pts });
  }

  /* ---------- physics, one fixed step ---------- */
  function update(dt, inp, env, em) {
    emit = em;
    if (s.bail > 0) {   // fallen: the board slides out, then the rider gets up again
      s.bail -= dt;
      s.v = damp(s.v, 0, 2.5, dt);
      const bx = s.x + Math.sin(s.h) * s.v * dt, bz = s.z - Math.cos(s.h) * s.v * dt;
      if (env.ground(bx, bz) - s.y > STEP_UP) s.v = 0; else { s.x = bx; s.z = bz; }   // not up a curb
      const hit = env.collide(s.x, s.z, 0.3); if (hit) { s.x = hit.x; s.z = hit.z; s.v = 0; }
      s.y = env.ground(s.x, s.z);
      if (s.bail <= 0) { s.v = 0; s.vy = s.vyG = 0; rider.rotation.set(0, 0, 0); rider.position.set(0, 0, 0); emit('up'); }
      return;
    }
    const endRevert = () => { s.h = s.revYaw; s.v = Math.hypot(s.revTx, s.revTz); s.revert = 0; };
    let fx = Math.sin(s.h), fz = -Math.cos(s.h);
    if (!s.air && s.revert > 0) { // keep rolling the way you go while the board swings round
      const d = ((s.revYaw - s.h + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;
      s.h += d * Math.min(1, dt / s.revert); s.revert -= dt;
      s.x += s.revTx * dt; s.z += s.revTz * dt;
      if (s.revert <= 0) endRevert();
      fx = Math.sin(s.h); fz = -Math.cos(s.h);
    } else if (!s.air) {
      const fr = env.friction(s.x, s.z); s.rough = fr >= 0.6;
      const e = 0.6, gx = (env.ground(s.x + e, s.z) - env.ground(s.x - e, s.z)) / (2 * e), gz = (env.ground(s.x, s.z + e) - env.ground(s.x, s.z - e)) / (2 * e);
      const sl = gx * fx + gz * fz;
      let a = -GRAV * sl / Math.sqrt(1 + sl * sl);
      s.pushing = inp.y > 0.25 && s.v > -0.3 && s.v < PUSH_MAX && s.revert <= 0;
      if (s.pushing) a += PUSH * inp.y * (1 - Math.max(0, s.v) / PUSH_MAX) * (s.rough ? 0.5 : 1);
      let fric = fr + (s.rough ? 0.5 * Math.abs(s.v) : 0) + 0.004 * s.v * s.v + env.soft(s.x, s.z);
      if (inp.y < -0.25) fric += 5.5 * -inp.y;
      const nv = s.v + a * dt;
      s.v = clamp(Math.abs(nv) <= fric * dt ? 0 : nv - Math.sign(nv) * fric * dt, -6, V_MAX);
      const sp = Math.abs(s.v), rate = (0.8 + Math.min(sp, 2) * 0.6) / (1 + sp / 8);
      s.h += inp.x * rate * dt * (s.v < -0.05 ? -1 : 1);
      fx = Math.sin(s.h); fz = -Math.cos(s.h);
      const nx = s.x + fx * s.v * dt, nz = s.z + fz * s.v * dt;
      if (env.ground(nx, nz) - s.y > STEP_UP) {   // a curb or another step up: the wheels hit it
        const e = 0.2, gx = env.ground(nx + e, nz) - env.ground(nx - e, nz), gz = env.ground(nx, nz + e) - env.ground(nx, nz - e);
        let ux = -gx, uz = -gz; const l = Math.hypot(ux, uz);   // pointing down the step, back to where you come from
        if (l > 1e-4) { ux /= l; uz /= l; } else { ux = -fx; uz = -fz; }
        const vx = fx * s.v, vz = fz * s.v, vn = vx * ux + vz * uz;
        if (vn < -CURB_CRASH) { bail('curb'); return; }
        if (vn < 0) {   // slide along it
          const tx = vx - ux * vn * 1.1, tz = vz - uz * vn * 1.1, sp = Math.hypot(tx, tz) * 0.9;
          if (sp > 0.2) { const yaw = Math.atan2(tx, -tz); s.h = s.v >= 0 ? yaw : yaw + Math.PI; }
          s.v = Math.sign(s.v) * sp;
          if (-vn > 0.8) emit('curb');
        }
      } else { s.x = nx; s.z = nz; }
      if (s.pushing) s.pushPh = (s.pushPh + dt * 1.5) % 1; else s.pushPh = s.pushPh > 0.55 && s.pushPh < 0.98 ? Math.min(0.999, s.pushPh + dt * 2) : 0;
    } else {
      s.x += s.vx * dt; s.z += s.vz * dt;
      s.vy -= G_AIR * dt; s.y += s.vy * dt; s.airT += dt;
      const turn = inp.x * 5.2 * dt; s.h += turn; s.spin += turn;
      if (s.trick) { s.trickT += dt; if (s.trickT >= TRICKS[s.trick].dur) { s.done.push(s.trick); s.trick = null; s.flipVis = null; } }
    }
    const hit = env.collide(s.x, s.z, 0.3);
    if (hit) {
      if (s.revert > 0) { endRevert(); fx = Math.sin(s.h); fz = -Math.cos(s.h); }
      s.x = hit.x; s.z = hit.z;
      let vx = s.air ? s.vx : fx * s.v, vz = s.air ? s.vz : fz * s.v;
      const vn = vx * hit.nx + vz * hit.nz;
      if (vn < 0) {
        if (-vn > CRASH) { bail('wall'); return; }
        vx -= hit.nx * vn * 1.05; vz -= hit.nz * vn * 1.05;
        if (s.air) { s.vx = vx * 0.9; s.vz = vz * 0.9; }
        else {
          const sp = Math.hypot(vx, vz) * 0.94;
          if (sp > 0.2) { const yaw = Math.atan2(vx, -vz); s.h = s.v >= 0 ? yaw : yaw + Math.PI; }
          s.v = Math.sign(s.v) * sp;
        }
      }
    }
    const g = env.ground(s.x, s.z);
    if (!s.air) {
      const vyG = (g - s.y) / dt;
      if (vyG < s.vyG - G_AIR * 2.2 * dt && s.y - g > 0.03) takeoff(s.vyG);   // the ground falls away faster than gravity pulls
      else { s.vyG = vyG; s.y = g; }
    }
    if (s.air && s.y <= g) land(g);
  }

  /* ---------- the look: board on the terrain, lean, crouch, push, tricks ---------- */
  const _m = new THREE.Matrix4(), _f = new V3(), _r = new V3(), _bk = new V3(), _n = new V3();
  const P = new V3(), spine = new V3(), nk = new V3(), hipF = new V3(), hipB = new V3(), ftF = new V3(), ftB = new V3(), kn = new V3(), sh = new V3(), hd = new V3(), el = new V3();
  const KNEE = new V3(1, 0.05, 0), ELBOW = new V3(-1, -0.6, 0);
  function pose(dt, inp, env) {
    // orientation from the terrain normal under the board (kept level in the air)
    if (!s.air) { const e = 0.5, gx = env.ground(s.x + e, s.z) - env.ground(s.x - e, s.z), gz = env.ground(s.x, s.z + e) - env.ground(s.x, s.z - e); _n.set(-gx, 2 * e, -gz).normalize(); }
    else _n.set(0, 1, 0);
    s.n.lerp(_n, 1 - Math.exp(-12 * dt)).normalize();
    _f.set(Math.sin(s.h), 0, -Math.cos(s.h)); _f.addScaledVector(s.n, -_f.dot(s.n)).normalize();
    _r.crossVectors(_f, s.n); _bk.copy(_f).negate();
    _m.makeBasis(_r, s.n, _bk); root.quaternion.setFromRotationMatrix(_m);
    root.position.set(s.x, s.y, s.z);
    const sp = Math.abs(s.v);
    // lean into the turn, a little shake on rough ground
    s.lean = damp(s.lean, s.air || s.bail > 0 ? 0 : -inp.x * clamp(sp / 5, 0, 1) * 0.3 * (s.v < -0.05 ? -1 : 1), 8, dt);
    rig.rotation.z = s.lean;
    rig.position.y = s.rough && !s.air && sp > 0.5 ? (Math.random() - 0.5) * 0.012 * clamp(sp / 4, 0, 1) : 0;
    // board: pop (tail down, nose up) after the ollie, then flips and spins
    const t = s.air ? s.airT : 9;
    let pitch = t < 0.1 ? t / 0.1 * 0.42 : Math.max(0, 0.42 - (t - 0.1) * 2.4), flip = 0, shuv = 0, lift = s.air ? Math.min(0.12, t * 0.8) : 0;
    if (s.flipVis && s.trick) {
      const p = clamp(s.trickT / TRICKS[s.trick].dur, 0, 1), e = p * p * (3 - 2 * p);
      if (s.trick === 'kickflip') flip = -2 * Math.PI * e; else if (s.trick === 'heelflip') flip = 2 * Math.PI * e; else shuv = Math.PI * e;
      lift += 0.05;
    }
    board.rotation.set(pitch, shuv, flip, 'YXZ');
    board.position.y = DECK + lift;
    s.wheel += (s.air ? 0 : s.v) * dt / 0.028;
    for (const w of wheels) w.rotation.x = -s.wheel;
    // the rider's crouch: low in the air, a dip after landing
    s.absorb = damp(s.absorb, 0, 5, dt);
    const crouchT = s.bail > 0 ? 0.6 : s.air ? (t < 0.45 ? 0.85 : 0.55) : (s.pushing ? 0.35 : 0.22 + Math.min(0.15, sp * 0.02)) + s.absorb;
    s.crouch = damp(s.crouch, clamp(crouchT, 0, 1), 10, dt);
    const c = s.crouch;
    const deckTop = board.position.y + 0.013 + (s.flipVis ? 0.14 : 0);
    ftF.set(0.0, deckTop, -0.19);
    ftB.set(0.0, deckTop, 0.2);
    let pushing = !s.air && s.bail <= 0 && s.pushPh > 0;
    if (pushing) { // the back foot kicks along the ground beside the board
      const p = s.pushPh;
      if (p < 0.55) ftB.set(0.2, 0.03, -0.12 + p / 0.55 * 0.7);
      else { const q = (p - 0.55) / 0.45; ftB.set(0.2 - q * 0.2, 0.03 + Math.sin(q * Math.PI) * 0.18 + q * (deckTop - 0.03), 0.58 - q * 0.38); }
    }
    P.set(-0.02 - 0.05 * c + (pushing ? 0.04 : 0), deckTop + 0.9 - 0.36 * c - (pushing ? 0.08 : 0), 0.02);
    const tilt = 0.08 + 0.42 * c;
    spine.set(Math.sin(tilt), Math.cos(tilt), 0);
    hipF.copy(P); hipF.z -= 0.095; hipB.copy(P); hipB.z += 0.095;
    { const end = ik(hipF, ftF, 0.45, 0.44, KNEE, kn).clone(); seg(L.thighF, hipF, kn); seg(L.shinF, kn, end); feet[0].position.copy(end); }
    { const end = ik(hipB, ftB, 0.45, 0.44, KNEE, kn).clone(); seg(L.thighB, hipB, kn); seg(L.shinB, kn, end); feet[1].position.copy(end); }
    feet[0].rotation.y = pushing ? -0.9 : 0.12; feet[1].rotation.y = pushing ? -0.3 : -0.1;
    pelvis.position.copy(P); pelvis.quaternion.setFromUnitVectors(_u, spine);
    torso.position.copy(P).addScaledVector(spine, 0.31); torso.quaternion.copy(pelvis.quaternion);
    nk.copy(P).addScaledVector(spine, 0.58);
    neck.position.copy(nk).addScaledVector(spine, 0.04); neck.quaternion.copy(pelvis.quaternion);
    head.position.copy(nk).addScaledVector(spine, 0.15); head.quaternion.copy(pelvis.quaternion);
    // arms: low beside the body when rolling, out for balance in the air and in turns
    const out = s.air ? 1 : clamp(Math.abs(inp.x) * sp / 4, 0, 0.6);
    for (const [i, sg, U, F] of [[0, -1, L.uarmF, L.farmF], [1, 1, L.uarmB, L.farmB]]) {
      sh.copy(nk).addScaledVector(spine, -0.07); sh.z += sg * 0.19;
      hd.set(sh.x + 0.16 - 0.1 * out, sh.y - 0.44 + 0.36 * out, sh.z + sg * (0.12 + 0.3 * out));
      if (pushing && i === 0) hd.set(sh.x + 0.22, sh.y - 0.3, sh.z - 0.28);
      const end = ik(sh, hd, 0.29, 0.27, ELBOW, el).clone();
      seg(U, sh, el); seg(F, el, end); hands[i].position.copy(end);
    }
    // a fall: the rider tips over beside the board
    if (s.bail > 0) {
      const k = clamp((1.6 - s.bail) / 0.35, 0, 1);
      rider.rotation.z = -1.3 * k * k; rider.position.set(0.25 * k, -0.15 * k, 0);
    }
  }

  return {
    name: 'skateboard', object: root, state: s, radius: 0.3, reset, update, pose, ollie, trick,
    speed: () => (s.air ? Math.hypot(s.vx, s.vz) : s.revert > 0 ? Math.hypot(s.revTx, s.revTz) : Math.abs(s.v)),
    travelYaw: () => (s.revert > 0 ? Math.atan2(s.revTx, -s.revTz) : s.air ? (Math.hypot(s.vx, s.vz) > 0.5 ? Math.atan2(s.vx, -s.vz) : null) : s.v < -0.3 ? s.h + Math.PI : s.h),
    cameraRig: () => ({ dist: 4.2 + Math.min(3.5, (s.air ? Math.hypot(s.vx, s.vz) : Math.abs(s.v)) * 0.2), height: 2.0, look: 1.0 }),
  };
}
