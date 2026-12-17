/* Driving mode: you ride through the quarter, so far on a skateboard (arcade). Loaded by index.html on demand.
   This file holds what every vehicle shares: controls (touch stick and buttons, keyboard, gamepad), collisions with
   walls, trees and lamp posts, the ground underneath (street or meadow), the chase camera, the score and the sounds.
   A vehicle comes from its own module (skateboard.js); a car can join VEHICLES later. */
import * as THREE from 'three';
import { createSkateboard } from './skateboard.js';

const VEHICLES = { skateboard: createSkateboard };
const STEP = 1 / 120;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const V3 = THREE.Vector3;

/* ---------- a uniform grid over items with a bounding box, for quick nearby lookups ---------- */
function spatial(cell, n) {
  const m = new Map(), mark = new Uint32Array(n);
  let stamp = 0;
  const key = (i, j) => (i + 32768) * 65536 + (j + 32768);
  return {
    add(id, x0, z0, x1, z1) {
      for (let i = Math.floor(x0 / cell); i <= Math.floor(x1 / cell); i++)
        for (let j = Math.floor(z0 / cell); j <= Math.floor(z1 / cell); j++) { const k = key(i, j); let a = m.get(k); if (!a) m.set(k, a = []); a.push(id); }
    },
    query(x0, z0, x1, z1, out) {
      out.length = 0; stamp++;
      for (let i = Math.floor(x0 / cell); i <= Math.floor(x1 / cell); i++)
        for (let j = Math.floor(z0 / cell); j <= Math.floor(z1 / cell); j++) {
          const a = m.get(key(i, j)); if (!a) continue;
          for (const id of a) if (mark[id] !== stamp) { mark[id] = stamp; out.push(id); }
        }
      return out;
    },
  };
}

/* ---------- the world as the vehicle feels it ---------- */
export function buildEnv(W) {   // exported for tests
  const H = W.H, st = W.streets;
  // the built streets (strassen.js) where there are any, the terrain elsewhere
  const ground = st ? (x, z) => st.heightAt(x, z) ?? W.groundAt(x, z) : W.groundAt;
  // walls: segments x1 z1 x2 z2
  const ws = Float32Array.from(W.walls), nW = ws.length / 4, wIdx = spatial(8, nW);
  for (let i = 0; i < nW; i++) { const a = ws[4 * i], b = ws[4 * i + 1], c = ws[4 * i + 2], d = ws[4 * i + 3]; wIdx.add(i, Math.min(a, c), Math.min(b, d), Math.max(a, c), Math.max(b, d)); }
  // posts, trunks, lamp poles: circles x z r
  const circ = [];
  for (let i = 0; i < W.posts.length; i += 2) circ.push(W.posts[i], W.posts[i + 1], 0.1);
  for (let i = 0; i < W.trunks.length; i += 3) circ.push(W.trunks[i], W.trunks[i + 1], W.trunks[i + 2]);
  for (let i = 0; i < W.data.lamps.length; i += 3) circ.push(W.data.lamps[i], W.data.lamps[i + 2], 0.1);
  if (st) { for (const [x, , z] of st.lamps) circ.push(x, z, 0.1); for (const [x, z, r] of st.poles) circ.push(x, z, r); }
  const cs = Float32Array.from(circ), nC = cs.length / 3, cIdx = spatial(8, nC);
  for (let i = 0; i < nC; i++) { const r = cs[3 * i + 2]; cIdx.add(i, cs[3 * i] - r, cs[3 * i + 1] - r, cs[3 * i] + r, cs[3 * i + 1] + r); }
  // bushes slow you down but do not stop you
  const bs = Float32Array.from(W.bushes), nB = bs.length / 3, bIdx = spatial(8, nB);
  for (let i = 0; i < nB; i++) { const r = bs[3 * i + 2]; bIdx.add(i, bs[3 * i] - r, bs[3 * i + 1] - r, bs[3 * i] + r, bs[3 * i + 1] + r); }
  // paved ways from the map: rolling resistance by kind (m/s² of braking)
  const PAVED = new Set([...W.CAR, 'footway', 'cycleway', 'pedestrian', 'living_street', 'steps']), MEDIUM = new Set(['track', 'path', 'bridleway']);
  const rs = [];
  for (const r of W.data.roads) {
    if (!PAVED.has(r.c) && !MEDIUM.has(r.c)) continue;
    const hw = (W.RW[r.c] || 3) / 2 + (W.CAR.has(r.c) ? 1.0 : 0.3), fr = PAVED.has(r.c) ? 0.12 : 0.35;
    for (let i = 0; i < r.p.length - 2; i += 2) rs.push(r.p[i], r.p[i + 1], r.p[i + 2], r.p[i + 3], hw, fr);
  }
  const rsA = Float32Array.from(rs), nR = rsA.length / 6, rIdx = spatial(12, nR);
  for (let i = 0; i < nR; i++) { const o = 6 * i, hw = rsA[o + 4]; rIdx.add(i, Math.min(rsA[o], rsA[o + 2]) - hw, Math.min(rsA[o + 1], rsA[o + 3]) - hw, Math.max(rsA[o], rsA[o + 2]) + hw, Math.max(rsA[o + 1], rsA[o + 3]) + hw); }
  // on the orthophoto: grey and unsaturated is paved (drives, yards, squares), green or field coloured is not
  const masks = [];
  if (W.ortho) W.ortho.zones.forEach((Z, i) => {
    const img = W.ortho.images[i], n = 1024;
    if (!img) return;
    const c = document.createElement('canvas'); c.width = c.height = n;
    const x = c.getContext('2d', { willReadFrequently: true }); x.drawImage(img, 0, 0, n, n);
    const d = x.getImageData(0, 0, n, n).data, raw = new Uint8Array(n * n), m = new Uint8Array(n * n);
    for (let p = 0, q = 0; p < raw.length; p++, q += 4) {
      const r = d[q], g = d[q + 1], b = d[q + 2], mx = Math.max(r, g, b), mn = Math.min(r, g, b);
      raw[p] = mx - mn < 34 && 2 * g - r - b < 16 ? 0 : 1;
    }
    for (let y = 1; y < n - 1; y++) for (let xx = 1; xx < n - 1; xx++) { // majority of the 3 x 3 neighbourhood
      let sum = 0; for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) sum += raw[(y + dy) * n + xx + dx];
      m[y * n + xx] = sum >= 5 ? 1 : 0;
    }
    masks.push({ x0: Z.x0, z0: Z.z0, size: Z.size, n, m });
  });
  const ids = [];
  function segDist2(px, pz, ax, az, bx, bz, out) {
    const dx = bx - ax, dz = bz - az, l2 = dx * dx + dz * dz;
    const t = l2 > 0 ? clamp(((px - ax) * dx + (pz - az) * dz) / l2, 0, 1) : 0;
    out.x = ax + dx * t; out.z = az + dz * t;
    return (px - out.x) ** 2 + (pz - out.z) ** 2;
  }
  const q = { x: 0, z: 0 };
  // rolling resistance by the kind of the built surface: asphalt, gutter setts, curb, sidewalk pavers, paved strip,
  // edging, footpath pavers, gravel, asphalt path
  const SURF = [0.1, 0.3, 0.16, 0.18, 0.2, 0.22, 0.18, 0.45, 0.11];
  function friction(x, z) {
    if (st) { const k = st.kindAt(x, z); if (k >= 0) return SURF[k] ?? 0.12; }
    let f = 9;   // m/s²: 0.12 street, 0.35 track, 0.6 and more meadow or field
    for (const i of rIdx.query(x, z, x, z, ids)) { const o = 6 * i, hw = rsA[o + 4]; if (rsA[o + 5] < f && segDist2(x, z, rsA[o], rsA[o + 1], rsA[o + 2], rsA[o + 3], q) <= hw * hw) f = rsA[o + 5]; }
    if (f < 0.6) return f;
    for (const M of masks) {
      const u = (x - M.x0) / M.size, v = (z - M.z0) / M.size;
      if (u > 0.002 && u < 0.998 && v > 0.002 && v < 0.998) return M.m[Math.floor(v * M.n) * M.n + Math.floor(u * M.n)] ? 0.6 : 0.15;
    }
    return f < 9 ? f : 0.6;
  }
  function soft(x, z) {
    let k = 0;
    for (const i of bIdx.query(x, z, x, z, ids)) { const r = bs[3 * i + 2] * 0.8; if ((x - bs[3 * i]) ** 2 + (z - bs[3 * i + 1]) ** 2 < r * r) k = 2.5; }
    return k;
  }
  const hit = { x: 0, z: 0, nx: 0, nz: 0 };
  function collide(x, z, r) {
    let px = x, pz = z, nx = 0, nz = 0, any = false;
    for (let it = 0; it < 3; it++) {
      let moved = false;
      for (const i of wIdx.query(px - r, pz - r, px + r, pz + r, ids)) {
        const d2 = segDist2(px, pz, ws[4 * i], ws[4 * i + 1], ws[4 * i + 2], ws[4 * i + 3], q);
        if (d2 >= r * r) continue;
        let d = Math.sqrt(d2), ux = px - q.x, uz = pz - q.z;
        if (d < 1e-4) { ux = -(ws[4 * i + 3] - ws[4 * i + 1]); uz = ws[4 * i + 2] - ws[4 * i]; d = Math.hypot(ux, uz) || 1; ux /= d; uz /= d; d = 0; }
        else { ux /= d; uz /= d; }
        px += ux * (r - d); pz += uz * (r - d); nx += ux; nz += uz; moved = any = true;
      }
      for (const i of cIdx.query(px - r - 1, pz - r - 1, px + r + 1, pz + r + 1, ids)) {
        const cr = cs[3 * i + 2] + r, dx = px - cs[3 * i], dz = pz - cs[3 * i + 1], d2 = dx * dx + dz * dz;
        if (d2 >= cr * cr) continue;
        const d = Math.sqrt(d2) || 1e-4, ux = dx / d, uz = dz / d;
        px += ux * (cr - d); pz += uz * (cr - d); nx += ux; nz += uz; moved = any = true;
      }
      if (!moved) break;
    }
    const lim = H - 6;   // the edge of the mapped square
    if (Math.abs(px) > lim) { nx += -Math.sign(px); px = Math.sign(px) * lim; any = true; }
    if (Math.abs(pz) > lim) { nz += -Math.sign(pz); pz = Math.sign(pz) * lim; any = true; }
    if (!any) return null;
    const l = Math.hypot(nx, nz) || 1;
    hit.x = px; hit.z = pz; hit.nx = nx / l; hit.nz = nz / l;
    return hit;
  }
  function blocked(ax, az, bx, bz) { // fraction of the way a -> b that is free of walls (for the camera)
    let tMin = 1;
    for (const i of wIdx.query(Math.min(ax, bx), Math.min(az, bz), Math.max(ax, bx), Math.max(az, bz), ids)) {
      const cx = ws[4 * i], cz = ws[4 * i + 1], ex = ws[4 * i + 2] - cx, ez = ws[4 * i + 3] - cz, dx = bx - ax, dz = bz - az;
      const den = dx * ez - dz * ex; if (Math.abs(den) < 1e-9) continue;
      const t = ((cx - ax) * ez - (cz - az) * ex) / den, u = ((cx - ax) * dz - (cz - az) * dx) / den;
      if (t > 0 && t < tMin && u >= 0 && u <= 1) tMin = t;
    }
    return tMin;
  }
  function spawn() { // on the street in front of your house, looking along it
    const hx = W.home ? W.home.x + W.home.fx * 8 : 0, hz = W.home ? W.home.z + W.home.fz * 8 : 0;
    let best = null;
    for (const r of W.data.roads) {
      if (!W.CAR.has(r.c) || r.c === 'service') continue;
      const p = r.p, n = p.length / 2;
      for (let i = 0; i < n - 1; i++) {
        const d2 = segDist2(hx, hz, p[2 * i], p[2 * i + 1], p[2 * i + 2], p[2 * i + 3], q);
        if (best && d2 >= best.d2) continue;
        let ahead = Math.hypot(p[2 * i + 2] - q.x, p[2 * i + 3] - q.z), back = Math.hypot(q.x - p[2 * i], q.z - p[2 * i + 1]);
        for (let j = i + 1; j < n - 1; j++) ahead += Math.hypot(p[2 * j + 2] - p[2 * j], p[2 * j + 3] - p[2 * j + 1]);
        for (let j = 0; j < i; j++) back += Math.hypot(p[2 * j + 2] - p[2 * j], p[2 * j + 3] - p[2 * j + 1]);
        const sg = ahead >= back ? 1 : -1, dx = (p[2 * i + 2] - p[2 * i]) * sg, dz = (p[2 * i + 3] - p[2 * i + 1]) * sg;
        best = { d2, x: q.x, z: q.z, h: Math.atan2(dx, -dz) };
      }
    }
    return best || { x: hx, z: hz, h: 0 };
  }
  return { ground, friction, soft, collide, blocked, spawn };
}

/* ---------- sounds: rolling wheels, the pop of the tail, landings (Web Audio, nothing to download) ---------- */
function createAudio() {
  let ac = null, gain = null, filt = null, on = true;
  function init() {
    if (ac) { if (ac.state === 'suspended') ac.resume(); return; }
    try { ac = new (window.AudioContext || window.webkitAudioContext)(); } catch { return; }
    const len = ac.sampleRate * 2, buf = ac.createBuffer(1, len, ac.sampleRate), d = buf.getChannelData(0);
    let last = 0; for (let i = 0; i < len; i++) { last = (last + 0.04 * (Math.random() * 2 - 1)) / 1.04; d[i] = last * 3.2; }
    const src = ac.createBufferSource(); src.buffer = buf; src.loop = true;
    filt = ac.createBiquadFilter(); filt.type = 'bandpass'; filt.Q.value = 0.7; filt.frequency.value = 400;
    gain = ac.createGain(); gain.gain.value = 0;
    src.connect(filt).connect(gain).connect(ac.destination); src.start();
  }
  function burst(dur, f0, f1, vol, type = 'triangle') {
    if (!ac || !on) return;
    const t = ac.currentTime, o = ac.createOscillator(), g = ac.createGain();
    o.type = type; o.frequency.setValueAtTime(f0, t); o.frequency.exponentialRampToValueAtTime(f1, t + dur);
    g.gain.setValueAtTime(vol, t); g.gain.exponentialRampToValueAtTime(0.001, t + dur);
    o.connect(g).connect(ac.destination); o.start(t); o.stop(t + dur + 0.02);
  }
  return {
    init,
    roll(speed, grounded, rough) {
      if (!ac) return;
      const t = ac.currentTime, v = on && grounded ? clamp(speed / 8, 0, 1) : 0;
      gain.gain.setTargetAtTime(v * (rough ? 0.5 : 0.32), t, 0.06);
      filt.frequency.setTargetAtTime(rough ? 160 + speed * 25 : 320 + speed * 90, t, 0.1);
    },
    pop() { burst(0.05, 900, 200, 0.35, 'square'); burst(0.09, 180, 60, 0.4); },
    land(hard) { burst(0.12, 140, 50, 0.3 + hard * 0.3); burst(0.04, 1200, 300, 0.12, 'square'); },
    crash() { burst(0.25, 120, 40, 0.5, 'sawtooth'); },
    toggle() { on = !on; if (!on && gain) gain.gain.value = 0; return on; },
    get on() { return on; },
  };
}

/* ---------- screen: speed, points, trick names, the stick and buttons ---------- */
const CSS = `
#g{position:fixed;inset:0;z-index:5;touch-action:none;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none;font-family:Barlow,system-ui,sans-serif;color:#fff}
#g[hidden]{display:none}
#g .hud{position:absolute;top:max(10px,env(safe-area-inset-top));left:max(14px,env(safe-area-inset-left));text-shadow:0 1px 3px rgba(0,0,0,.55),0 0 14px rgba(0,0,0,.25);pointer-events:none}
#g .spd{font:700 46px/1 Barlow,sans-serif;font-variant-numeric:tabular-nums}
#g .spd small{font-size:17px;font-weight:600;margin-left:5px}
#g .pts{font:600 18px/1.3 Barlow,sans-serif;margin-top:4px;font-variant-numeric:tabular-nums}
#g .msg{position:absolute;top:16%;left:8%;right:8%;text-align:center;font:700 clamp(28px,6vw,46px)/1.1 Barlow,sans-serif;text-shadow:0 2px 4px rgba(0,0,0,.5),0 0 20px rgba(0,0,0,.3);opacity:0;transform:translateY(8px);transition:opacity .2s,transform .2s;pointer-events:none}
#g .msg small{display:block;font-size:.55em;font-weight:600;margin-top:4px}
#g .msg.show{opacity:1;transform:none}
#g .tip{position:absolute;bottom:max(14px,env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);background:rgba(20,26,32,.72);border-radius:10px;padding:6px 12px;font:600 15px Barlow,sans-serif;pointer-events:none;white-space:nowrap;transition:opacity .3s}
#g .tr{position:absolute;top:max(10px,env(safe-area-inset-top));right:max(12px,env(safe-area-inset-right));display:flex;gap:8px}
#g .tr button{min-width:48px;height:48px;border-radius:24px;border:0;padding:0 14px;background:rgba(255,255,255,.94);color:#17202a;font:700 15px Barlow,sans-serif;box-shadow:0 2px 10px rgba(0,0,0,.25);cursor:pointer}
#g .stick{position:absolute;width:136px;height:136px;margin:-68px 0 0 -68px;border-radius:50%;background:rgba(255,255,255,.16);border:2px solid rgba(255,255,255,.6);pointer-events:none;transition:opacity .2s}
#g .stick.idle{opacity:.55}
#g .knob{position:absolute;left:50%;top:50%;width:60px;height:60px;margin:-30px 0 0 -30px;border-radius:50%;background:rgba(255,255,255,.9);box-shadow:0 2px 8px rgba(0,0,0,.3)}
#g .stick span{position:absolute;left:0;right:0;font:700 12px Barlow,sans-serif;text-align:center;text-shadow:0 1px 2px rgba(0,0,0,.6)}
#g .stick .up{top:-22px}#g .stick .dn{bottom:-22px}
#g .btn{position:absolute;border-radius:50%;border:3px solid rgba(255,255,255,.85);display:grid;place-items:center;font:700 17px Barlow,sans-serif;box-shadow:0 3px 12px rgba(0,0,0,.3);cursor:pointer;touch-action:none}
#g .jump{right:max(20px,env(safe-area-inset-right));bottom:max(20px,env(safe-area-inset-bottom));width:108px;height:108px;background:rgba(180,70,47,.9);color:#fff}
#g .trick{right:calc(max(20px,env(safe-area-inset-right)) + 122px);bottom:calc(max(20px,env(safe-area-inset-bottom)) + 52px);width:80px;height:80px;background:rgba(255,255,255,.92);color:#17202a}
#g .btn.on{transform:scale(.92);filter:brightness(1.15)}
#g .help{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:min(440px,calc(100% - 32px));max-height:calc(100% - 24px);overflow:auto;background:#fff;color:#17202a;border-radius:16px;padding:16px 18px 14px;box-shadow:0 10px 40px rgba(0,0,0,.35);touch-action:auto}
#g .help h2{margin:0 0 6px;font:700 21px Barlow,sans-serif}
#g .help p{margin:6px 0;font:400 16px/1.4 Barlow,sans-serif}
#g .help b{font-weight:600}
#g .help .go{display:block;width:100%;min-height:50px;margin-top:10px;border:0;border-radius:12px;background:#b4462f;color:#fff;font:700 18px Barlow,sans-serif;cursor:pointer}
#g.desk .btn,#g.desk .stick{display:none}
@media (orientation:portrait){#g .trick{right:calc(max(20px,env(safe-area-inset-right)) + 14px);bottom:calc(max(20px,env(safe-area-inset-bottom)) + 126px)}}
@media (max-height:430px){#g .spd{font-size:38px}#g .jump{width:96px;height:96px}#g .trick{width:72px;height:72px;right:calc(max(20px,env(safe-area-inset-right)) + 110px);bottom:calc(max(20px,env(safe-area-inset-bottom)) + 44px)}}
`;
function buildUI(touch) {
  if (!document.getElementById('g-css')) { const st = document.createElement('style'); st.id = 'g-css'; st.textContent = CSS; document.head.appendChild(st); }
  const g = document.createElement('div'); g.id = 'g'; g.hidden = true;
  if (!touch) g.classList.add('desk');
  g.innerHTML = `
    <div class="hud" aria-live="off"><div class="spd"><span>0</span><small>km/h</small></div><div class="pts">Punkte 0</div></div>
    <div class="msg" role="status" aria-live="polite"></div>
    <div class="tip" hidden></div>
    <div class="tr">
      <button type="button" class="snd" aria-label="Ton aus">Ton aus</button>
      <button type="button" class="rst" aria-label="Neu aufstellen">Neu</button>
      <button type="button" class="end" aria-label="Fahren beenden">Beenden</button>
    </div>
    <div class="stick idle"><span class="up">anschubsen</span><div class="knob"></div><span class="dn">bremsen</span></div>
    <div class="btn trick" role="button" aria-label="Trick">Trick</div>
    <div class="btn jump" role="button" aria-label="Sprung">Sprung</div>
    <div class="help" role="dialog" aria-label="So fährst du">
      <h2>So fährst du</h2>
      ${touch ? `<p><b>Linker Daumen</b>: Stick nach vorn schubst an, nach hinten bremst, links und rechts lenkt.</p>
      <p><b>Rechts tippen</b>: Sprung (Ollie). <b>Trick</b>: Kickflip, mit Stick links ein Heelflip, mit Stick nach hinten ein Shove-it.</p>`
      : `<p><b>Pfeiltasten oder WASD</b>: vorn schubst an, hinten bremst, links und rechts lenkt.</p>
      <p><b>Leertaste</b>: Sprung (Ollie). <b>F</b>: Kickflip, mit links ein Heelflip, mit hinten ein Shove-it. <b>R</b> stellt dich neu auf, <b>Esc</b> beendet. Ein Gamepad geht auch.</p>`}
      <p>In der Luft lenken dreht dich: 180 und 360 bringen Extrapunkte. Hohe Bordsteine nimmst du mit einem Sprung, abgesenkte an den Einfahrten rollst du hoch. Auf Pflaster und Schotter rollt es zäher, auf Wiesen schlecht. An Wänden, Bäumen und Bordsteinen stürzt du, wenn du zu schnell bist.</p>
      <p class="port" hidden><b>Tipp</b>: Halte das Handy quer.</p>
      <button type="button" class="go">Los geht's</button>
    </div>`;
  document.body.appendChild(g);
  const $ = s => g.querySelector(s);
  return { root: g, $, spd: $('.spd span'), pts: $('.pts'), msg: $('.msg'), tip: $('.tip'), stick: $('.stick'), knob: $('.knob'), jump: $('.jump'), trick: $('.trick'), help: $('.help') };
}

/* ---------- the game ---------- */
export async function createGame(W) {
  const { scene, camera, renderer, sun, sunDir } = W;
  const env = buildEnv(W), audio = createAudio(), ui = buildUI(W.touch);
  const input = { x: 0, y: 0 }, stick = { id: null, x0: 0, y0: 0, x: 0, y: 0 }, keys = new Set();
  let veh = null, active = false, running = false, last = 0, acc = 0, score = 0, camYaw = 0, snap = true, msgT = 0, tipT = 0, roughT = 0, roughTold = false, curbTold = false, savedFov = camera.fov;
  const camPos = new V3(), look = new V3();
  const emit = (type, d) => {
    if (type === 'pop') audio.pop();
    else if (type === 'land') {
      audio.land(clamp(d.air - 0.4, 0, 1)); navigator.vibrate?.(12);
      if (d.pts) { score += d.pts; showMsg(d.names.join(' + '), '+' + d.pts); }
    } else if (type === 'bail') { audio.crash(); navigator.vibrate?.([50, 40, 70]); showMsg('Autsch!', d === 'wall' ? 'Zu schnell gegen das Hindernis' : d === 'curb' ? 'Gegen den Bordstein: hoch kommst du mit einem Sprung' : 'Schief gelandet'); }
    else if (type === 'curb' && !curbTold) { curbTold = true; showTip('Bordstein! Mit einem Sprung kommst du hoch.', 4); }
  };
  function showMsg(t, sub) {
    ui.msg.textContent = t;
    if (sub) { const s = document.createElement('small'); s.textContent = sub; ui.msg.append(s); }
    ui.msg.classList.add('show'); msgT = 1.6;
  }
  function showTip(t, sec = 3) { ui.tip.textContent = t; ui.tip.hidden = false; tipT = sec; }

  /* touch: floating stick on the left half, jump on the right half, the trick button */
  const R = 56;
  function setStick(e) {
    let dx = e.clientX - stick.x0, dy = e.clientY - stick.y0; const l = Math.hypot(dx, dy);
    if (l > R) { dx *= R / l; dy *= R / l; }
    ui.knob.style.transform = `translate(${dx}px,${dy}px)`;
    const dz = v => Math.abs(v) < 0.14 ? 0 : (v - Math.sign(v) * 0.14) / 0.86;
    stick.x = dz(dx / R); stick.y = dz(-dy / R);
  }
  function placeStick(x, y) { ui.stick.style.left = x + 'px'; ui.stick.style.top = y + 'px'; }
  function homeStick() { placeStick(Math.max(110, innerWidth * 0.14), innerHeight - Math.max(110, innerHeight * 0.26)); ui.knob.style.transform = ''; ui.stick.classList.add('idle'); }
  const press = (el, fn) => {
    el.addEventListener('pointerdown', e => { e.preventDefault(); e.stopPropagation(); audio.init(); el.classList.add('on'); fn(); });
    for (const t of ['pointerup', 'pointercancel', 'pointerleave']) el.addEventListener(t, () => el.classList.remove('on'));
  };
  const trickKind = () => (input.y < -0.5 ? 'shuvit' : input.x < -0.5 ? 'heelflip' : 'kickflip');
  press(ui.jump, () => running && veh.ollie());
  press(ui.trick, () => running && veh.trick(trickKind()));
  ui.root.addEventListener('pointerdown', e => {
    if (!running || e.target.closest('button,.btn,.help')) return;
    audio.init();
    if (e.clientX < innerWidth * 0.5) {
      if (stick.id !== null) return;
      stick.id = e.pointerId; stick.x0 = e.clientX; stick.y0 = e.clientY; placeStick(e.clientX, e.clientY); ui.stick.classList.remove('idle');
      ui.root.setPointerCapture?.(e.pointerId); setStick(e);
    } else veh.ollie();
  });
  ui.root.addEventListener('pointermove', e => { if (e.pointerId === stick.id) setStick(e); });
  const release = e => { if (e.pointerId === stick.id) { stick.id = null; stick.x = stick.y = 0; homeStick(); } };
  ui.root.addEventListener('pointerup', release); ui.root.addEventListener('pointercancel', release);
  ui.root.addEventListener('contextmenu', e => e.preventDefault());
  addEventListener('resize', () => { if (active && stick.id === null) homeStick(); });
  ui.$('.end').addEventListener('click', () => stop());
  ui.$('.rst').addEventListener('click', () => { if (veh) { placeAtStart(); showMsg('Neu aufgestellt'); } });
  ui.$('.snd').addEventListener('click', e => { audio.init(); const on = audio.toggle(); e.currentTarget.textContent = on ? 'Ton aus' : 'Ton an'; e.currentTarget.setAttribute('aria-label', on ? 'Ton aus' : 'Ton an'); });
  ui.$('.go').addEventListener('click', () => { audio.init(); ui.help.hidden = true; running = true; last = 0; });

  /* keyboard and gamepad */
  const onKey = e => {
    if (!active) return;
    const k = e.key.toLowerCase(), down = e.type === 'keydown';
    if (['arrowup', 'arrowdown', 'arrowleft', 'arrowright', ' ', 'w', 'a', 's', 'd', 'f', 'e', 'r', 'escape'].includes(k)) e.preventDefault();
    if (down) {
      if (!ui.help.hidden && (k === ' ' || k === 'enter')) { ui.$('.go').click(); return; }
      if (k === 'escape') { stop(); return; }
      if (!running || e.repeat) { keys.add(k); return; }
      audio.init();
      if (k === ' ') veh.ollie(); else if (k === 'f' || k === 'e') veh.trick(trickKind()); else if (k === 'r') placeAtStart();
      keys.add(k);
    } else keys.delete(k);
  };
  let padPrev = [];
  function readInput() {
    let x = stick.x, y = stick.y;
    const kx = (keys.has('arrowright') || keys.has('d') ? 1 : 0) - (keys.has('arrowleft') || keys.has('a') ? 1 : 0);
    const ky = (keys.has('arrowup') || keys.has('w') ? 1 : 0) - (keys.has('arrowdown') || keys.has('s') ? 1 : 0);
    if (kx) x = kx; if (ky) y = ky;
    const pad = navigator.getGamepads ? [...navigator.getGamepads()].find(p => p) : null;
    if (pad) {
      const ax = pad.axes[0] || 0, ay = -(pad.axes[1] || 0), b = i => !!pad.buttons[i]?.pressed;
      if (Math.abs(ax) > 0.15) x = ax; if (Math.abs(ay) > 0.15) y = ay;
      if (b(7) || b(12)) y = Math.max(y, b(7) ? pad.buttons[7].value || 1 : 1); if (b(6) || b(13)) y = -1;
      const now = [b(0), b(2) || b(1)];
      if (running) { if (now[0] && !padPrev[0]) veh.ollie(); if (now[1] && !padPrev[1]) veh.trick(trickKind()); }
      padPrev = now;
    }
    input.x = clamp(x, -1, 1); input.y = clamp(y, -1, 1);
  }

  let start = null;
  function placeAtStart() {
    if (!start) start = env.spawn();
    veh.reset(start.x, start.z, start.h, env.ground(start.x, start.z));
    camYaw = start.h; snap = true;
  }

  function begin(kind = 'skateboard') {
    if (!veh || veh.name !== kind) { if (veh) scene.remove(veh.object); veh = VEHICLES[kind](); }
    scene.add(veh.object);
    placeAtStart();
    active = true; running = false; score = 0; ui.pts.textContent = 'Punkte 0';
    ui.root.hidden = false; ui.help.hidden = false; homeStick();
    ui.$('.port').hidden = !(W.touch && innerHeight > innerWidth);
    addEventListener('keydown', onKey); addEventListener('keyup', onKey);
    savedFov = camera.fov;
    if (W.touch) W.setPixelRatio(Math.min(devicePixelRatio, 1.5));
    for (const s of W.sprites) s.visible = false;
    W.setLabels(false);
    if (!W.touch) ui.$('.go').focus();
  }
  function stop() {
    if (!active) return;
    active = running = false; ui.root.hidden = true; keys.clear(); stick.id = null; stick.x = stick.y = 0;
    removeEventListener('keydown', onKey); removeEventListener('keyup', onKey);
    audio.roll(0, false, false);
    const s = veh.state, fx = Math.sin(camYaw), fz = -Math.cos(camYaw);
    scene.remove(veh.object);
    camera.fov = savedFov; camera.updateProjectionMatrix();
    if (W.touch) W.setPixelRatio(Math.min(devicePixelRatio, 2));
    W.setLabels(true);
    W.onExit(new V3(s.x - fx * 28, s.y + 22, s.z - fz * 28), new V3(s.x, s.y, s.z));
  }

  function frame(now) {
    const dt = last ? Math.min(0.1, (now - last) / 1000) : 0; last = now;
    camera.fov = innerHeight > innerWidth ? 72 : 60;
    readInput();
    const s = veh.state;
    if (running) {
      acc += dt;
      while (acc >= STEP) { veh.update(STEP, input, env, emit); acc -= STEP; }
    }
    veh.pose(dt, input, env);
    // chase camera: behind and above, turning with the direction of travel, never through a wall or into the ground
    const sp = veh.speed();
    const ty = veh.travelYaw(), yawT = ty === null ? camYaw : ty;
    let dy = ((yawT - camYaw + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;
    camYaw += dy * (snap ? 1 : 1 - Math.exp(-dt * (s.air ? 1.5 : 3.2)));
    const rig = veh.cameraRig(), fx = Math.sin(camYaw), fz = -Math.cos(camYaw);
    let cx = s.x - fx * rig.dist, cz = s.z - fz * rig.dist;
    const free = env.blocked(s.x, s.z, cx, cz);
    if (free < 1) { const t = Math.max(0.12, free - 0.25 / rig.dist); cx = s.x + (cx - s.x) * t; cz = s.z + (cz - s.z) * t; }
    const cy = Math.max(s.y + rig.height, env.ground(cx, cz) + 0.7);
    if (snap) camPos.set(cx, cy, cz); else { const k = 1 - Math.exp(-dt * 9); camPos.x += (cx - camPos.x) * k; camPos.z += (cz - camPos.z) * k; camPos.y += (cy - camPos.y) * (1 - Math.exp(-dt * 6)); }
    snap = false;
    camera.position.copy(camPos);
    look.set(s.x + fx * 3.5, s.y + rig.look, s.z + fz * 3.5);
    camera.lookAt(look); camera.updateProjectionMatrix();
    // sharp shadows around the rider
    const c = sun.shadow.camera, span = 70;
    if (c.right !== span) { c.left = c.bottom = -span; c.right = c.top = span; c.updateProjectionMatrix(); }
    sun.target.position.set(s.x + fx * 35, s.y, s.z + fz * 35); sun.position.copy(sun.target.position).addScaledVector(sunDir, 600);
    // the screen
    ui.spd.textContent = Math.round(sp * 3.6);
    ui.pts.textContent = 'Punkte ' + score;
    if (msgT > 0 && (msgT -= dt) <= 0) ui.msg.classList.remove('show');
    if (tipT > 0 && (tipT -= dt) <= 0) ui.tip.hidden = true;
    roughT = s.rough && !s.air && input.y > 0.3 ? roughT + dt : 0;
    if (roughT > 1.5 && !roughTold) { roughTold = true; showTip('Auf der Wiese rollt es schlecht. Zurück auf die Straße!', 4); }
    audio.roll(sp, !s.air && s.bail <= 0, s.rough);
  }

  return {
    get active() { return active; },
    start: begin, stop, frame,
  };
}
