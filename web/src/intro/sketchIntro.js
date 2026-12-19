// Opening animation: a sketched gift box pops open and a snow globe jumps out.
// The model is built in Blender (web/blender/build_scene.py; run it with the bpy module to regenerate public/present.glb)
// and drawn here with pen-hatching shaders. Ported from the approved preview.
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'

/**
 * Mounts the intro on two canvases (3D + 2D effects layer).
 * onMark: time to show the wordmark. onDone: the intro has finished (or failed).
 * holdUntil: seconds after which onDone fires. Returns a cleanup function.
 */
export function mountIntro({ canvas, fx, modelUrl = '/present.glb', onMark, onDone, holdUntil = 3.6 }) {
let renderer, raf
// Colours go to the shaders exactly as written: this is a flat drawing, not a lit render.
THREE.ColorManagement.enabled = false
const dark = document.documentElement.dataset.theme === 'dark' ||
  (document.documentElement.dataset.theme !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches)
const PAPER = new THREE.Color(dark ? '#262422' : '#F5F0E8')
const INK = new THREE.Color('#2B2B2B')
const INK_ON_PAGE = new THREE.Color(dark ? '#F5F0E8' : '#2B2B2B') // strokes drawn straight on the page
const COLORS = { Wine: '#7A2E3A', Gold: '#B8975A', Spruce: '#2F4A42', Ivory: '#F5F0E8', Charcoal: '#2B2B2B', Trunk: '#5A4636', Star: '#E2C27A' }

renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true })
renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
const scene = new THREE.Scene()
const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100)
const LOOK = new THREE.Vector3(0, 0.75, 0)

// ---------------- Pen-sketch shading ----------------
// No outlines and no 3D lighting look: each surface is a flat fill, and shade is
// drawn as pen hatching in screen space. Lines wobble and break like a real pen,
// and the whole drawing "boils" (re-drawn slightly differently) 8 times a second.
const NOISE = /* glsl */`
float h21(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float n2(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
  return mix(mix(h21(i),h21(i+vec2(1,0)),f.x),mix(h21(i+vec2(0,1)),h21(i+vec2(1,1)),f.x),f.y);}
float n3(vec3 p){return n2(p.xy+p.z*7.13);}
`
const BOIL_VERT = /* glsl */`
uniform float uSeed; uniform float uBoil;
varying vec3 vN; varying vec3 vV;
${NOISE}
void main(){
  vec4 wp = modelMatrix*vec4(position,1.);
  vec4 mv = viewMatrix*wp;
  // Same world point -> same offset, so hard edges never crack open.
  vec2 j = vec2(n3(wp.xyz*2.3+uSeed*3.7), n3(wp.xyz*2.3+uSeed*3.7+11.)) - .5;
  mv.xy += j*uBoil;
  vN = normalize(normalMatrix*normal);
  vV = -mv.xyz;
  gl_Position = projectionMatrix*mv;
}`
const SKETCH_FRAG = /* glsl */`
uniform vec3 uColor; uniform vec3 uInk; uniform vec3 uPaper; uniform vec3 uLight;
uniform float uOpacity; uniform float uSeed; uniform float uPx; uniform float uHatch;
varying vec3 vN; varying vec3 vV;
${NOISE}
float pen(vec2 fc, float ang, float sp, float w, float seed){
  vec2 d = vec2(cos(ang), sin(ang));
  float u = dot(fc, d), v = dot(fc, vec2(-d.y, d.x));
  float row = floor(u/sp);
  // each stroke row drifts and breaks on its own, like separate pen strokes
  u += (n2(vec2(row*1.7, v*.018+seed))-.5)*sp*.9;
  float dist = abs(fract(u/sp)-.5)*sp;
  float on = step(.28, n2(vec2(row*3.1+seed, v*.012)));
  return on*smoothstep(w+.7, w-.5, dist);
}
void main(){
  vec3 n = normalize(vN);
  if(!gl_FrontFacing) n = -n;
  float l = clamp(dot(n, normalize(uLight))*.5+.5, 0., 1.);
  vec2 fc = gl_FragCoord.xy/uPx;
  fc += (vec2(n2(fc*.025+uSeed), n2(fc*.025+uSeed+7.))-.5)*5.;
  float d = 1.-l;
  // flat gouache-like fill, lifted a touch toward the paper
  vec3 fill = mix(uColor, uPaper, .08);
  float ink = 0.;
  ink = max(ink, pen(fc, .78, 7., clamp((d-.5)*4.,0.,1.)*1.1*uHatch, uSeed));
  ink = max(ink, pen(fc, -.62, 7., clamp((d-.7)*4.,0.,1.)*1.*uHatch, uSeed+3.));
  ink = max(ink, pen(fc, 1.9, 5.5, clamp((d-.86)*6.,0.,1.)*.9*uHatch, uSeed+9.));
  vec3 col = mix(fill, uInk, ink*.7);
  col *= 1.-.05*n2(gl_FragCoord.xy*.6);  // paper tooth
  gl_FragColor = vec4(col, uOpacity);
}`
// Glass: no fill at all, just a few curved pen strokes on the rim and a highlight.
const GLASS_FRAG = /* glsl */`
uniform vec3 uInk; uniform float uOpacity; uniform float uSeed; uniform float uPx;
varying vec3 vN; varying vec3 vV;
${NOISE}
void main(){
  vec3 n = normalize(vN), v = normalize(vV);
  float rim = 1.-abs(dot(n, v));
  vec2 fc = gl_FragCoord.xy/uPx;
  float wob = (n2(fc*.03+uSeed)-.5)*.06;
  // two loose contour strokes hugging the silhouette
  float a = smoothstep(.06,.0,abs(rim-.93+wob)) * step(.22, n2(vec2(atan(n.y,n.x)*6.+uSeed, uSeed)));
  float b = smoothstep(.035,.0,abs(rim-.8-wob*1.5)) * step(.55, n2(vec2(atan(n.y,n.x)*4.+uSeed*2., 3.)));
  // highlight: two short arcs upper-left
  vec2 hl = n.xy - vec2(-.5,.52);
  float r = length(hl);
  float arc = smoothstep(.028,.0,abs(r-.2+wob)) * step(0., -hl.x*.6-hl.y+.02) * step(.15, n2(vec2(r*40., uSeed)));
  float arc2 = smoothstep(.022,.0,abs(r-.29-wob)) * step(.1, -hl.x-hl.y*.4) * step(.4, n2(vec2(r*30.+5., uSeed)));
  float ink = max(max(a, b*.7), max(arc, arc2*.8));
  gl_FragColor = vec4(uInk, ink*.85*uOpacity);
}`
// Hatched shadow on the page under the object.
const SHADOW_FRAG = /* glsl */`
uniform vec3 uInk; uniform float uOpacity; uniform float uSeed; uniform float uPx;
varying vec2 vUv;
${NOISE}
void main(){
  vec2 p = vUv*2.-1.;
  float e = length(p) + (n2(vUv*9.+uSeed)-.5)*.18;
  float inside = smoothstep(1., .7, e);
  vec2 fc = gl_FragCoord.xy/uPx;
  fc += (n2(fc*.03+uSeed)-.5)*4.;
  float line = smoothstep(1.2, .2, abs(fract(dot(fc, vec2(.7,.7))/5.)-.5)*5.);
  float on = step(.3, n2(vec2(floor(dot(fc, vec2(.7,.7))/5.)*2.3+uSeed, dot(fc, vec2(-.7,.7))*.02)));
  gl_FragColor = vec4(uInk, line*on*inside*.55*uOpacity);
}`

const shared = { uSeed: { value: 0 }, uPx: { value: renderer.getPixelRatio() } }
const boil = { value: 0.012 }
function sketchMat(name) {
  const col = new THREE.Color(COLORS[name] ?? '#999')
  const darkFill = col.getHSL({}).l < 0.25
  return new THREE.ShaderMaterial({
    vertexShader: BOIL_VERT, fragmentShader: SKETCH_FRAG, transparent: true,
    uniforms: {
      ...shared, uBoil: boil, uColor: { value: col }, uPaper: { value: PAPER },
      // on very dark fills the hatching is drawn in paper colour so it shows
      uInk: { value: darkFill ? new THREE.Color('#F5F0E8') : INK },
      uLight: { value: new THREE.Vector3(-0.45, 0.75, 0.5) },
      uOpacity: { value: 1 }, uHatch: { value: name === 'Star' ? 0.35 : name === 'Gold' ? 0.7 : 1 },
    },
  })
}
const glassMat = () => new THREE.ShaderMaterial({
  vertexShader: BOIL_VERT, fragmentShader: GLASS_FRAG, transparent: true, depthWrite: false,
  uniforms: { ...shared, uBoil: boil, uInk: { value: INK_ON_PAGE }, uOpacity: { value: 1 } },
})

// ---------------- Snow: little pen asterisks ----------------
const flake = document.createElement('canvas'); flake.width = flake.height = 64
{
  const g = flake.getContext('2d')
  g.strokeStyle = '#fff'; g.lineWidth = 5; g.lineCap = 'round'
  for (let i = 0; i < 3; i++) {
    const a = (i * Math.PI) / 3 + 0.3
    g.beginPath(); g.moveTo(32 - Math.cos(a) * 22, 32 - Math.sin(a) * 22); g.lineTo(32 + Math.cos(a) * 22, 32 + Math.sin(a) * 22); g.stroke()
  }
}
const FLAKES = 160
const flakePos = new Float32Array(FLAKES * 3), flakeVel = new Float32Array(FLAKES)
const inDome = () => { for (;;) { const x = Math.random() * 1.7 - 0.85, y = Math.random() * 1.15 - 0.28, z = Math.random() * 1.7 - 0.85; if (x * x + y * y + z * z < 0.78) return [x, y, z] } }
for (let i = 0; i < FLAKES; i++) { flakePos.set(inDome(), i * 3); flakeVel[i] = 0.06 + Math.random() * 0.08 }
const flakeGeo = new THREE.BufferGeometry()
flakeGeo.setAttribute('position', new THREE.BufferAttribute(flakePos, 3))
const flakes = new THREE.Points(flakeGeo, new THREE.PointsMaterial({ size: 0.075, map: new THREE.CanvasTexture(flake), color: INK_ON_PAGE, transparent: true, opacity: 0.75, depthWrite: false }))

const shadow = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShaderMaterial({
  vertexShader: 'varying vec2 vUv;void main(){vUv=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
  fragmentShader: SHADOW_FRAG, transparent: true, depthWrite: false,
  uniforms: { ...shared, uInk: { value: INK_ON_PAGE }, uOpacity: { value: 1 } },
}))
shadow.rotation.x = -Math.PI / 2
shadow.position.y = 0.002
shadow.renderOrder = -1
scene.add(shadow)

// ---------------- Sparkles: twinkling pen glints on the trees ----------------
const SPARK_VERT = /* glsl */`
attribute float aPhase; uniform float uTime; uniform float uSize; uniform float uPx;
varying float vTw;
void main(){
  vec4 mv = modelViewMatrix*vec4(position,1.);
  float tw = pow(max(0., sin(uTime*2.4 + aPhase)), 5.);
  vTw = tw;
  gl_PointSize = uSize*uPx*(.25+.95*tw)*(4./-mv.z);
  gl_Position = projectionMatrix*mv;
}`
const SPARK_FRAG = /* glsl */`
uniform vec3 uColor; varying float vTw;
void main(){
  vec2 p = gl_PointCoord*2.-1.;
  float a = smoothstep(.16,0.,abs(p.x))*(1.-abs(p.y));
  float b = smoothstep(.16,0.,abs(p.y))*(1.-abs(p.x));
  float c = smoothstep(.3,.0,length(p));
  float k = max(max(a,b),c);
  if(k < .02) discard;
  gl_FragColor = vec4(uColor, k*(.35+.65*vTw));
}`
const sparkUniforms = { uTime: { value: 0 }, uSize: { value: 26 }, uPx: shared.uPx, uColor: { value: new THREE.Color('#FFF3CF') } }
function addSparkles(spinner) {
  const pts = [], phase = []
  const v = new THREE.Vector3()
  spinner.updateMatrixWorld(true)
  spinner.traverse((o) => {
    if (!/Bauble|Tier2/.test(o.name)) return
    o.getWorldPosition(v); spinner.worldToLocal(v)
    if (/Tier2/.test(o.name)) v.y += 0.05
    pts.push(v.x, v.y + 0.01, v.z + 0.02); phase.push(Math.random() * 6.28)
  })
  // a few extra glints scattered over the branches
  for (let i = 0; i < 14; i++) {
    const a = Math.random() * 6.28, r = 0.08 + Math.random() * 0.14
    pts.push(Math.cos(a) * r, -0.1 + Math.random() * 0.55, Math.sin(a) * r + 0.05); phase.push(Math.random() * 6.28)
  }
  const g = new THREE.BufferGeometry()
  g.setAttribute('position', new THREE.Float32BufferAttribute(pts, 3))
  g.setAttribute('aPhase', new THREE.Float32BufferAttribute(phase, 1))
  const m = new THREE.ShaderMaterial({ vertexShader: SPARK_VERT, fragmentShader: SPARK_FRAG, uniforms: sparkUniforms, transparent: true, depthWrite: false, blending: THREE.NormalBlending })
  const points = new THREE.Points(g, m)
  points.renderOrder = 3
  spinner.add(points)
}

// ---------------- Load the Blender model ----------------
const node = {}
new GLTFLoader().load(modelUrl, (gltf) => {
  scene.add(gltf.scene)
  gltf.scene.traverse((o) => {
    node[o.name] = o
    if (o.isMesh) {
      const name = o.material?.name
      o.material = name === 'Glass' ? glassMat() : sketchMat(name)
      if (name === 'Glass') o.renderOrder = 2
    }
  })
  node.Spinner.add(flakes)
  addSparkles(node.Spinner)
  for (const s of ['Front', 'Back', 'Right', 'Left']) node['Hinge_' + s].userData.base = node['Hinge_' + s].quaternion.clone()
  resize()
  raf = requestAnimationFrame((n) => { last = n; frame(n) })
}, undefined, (err) => { console.error(err); onDone?.() })

// ---------------- Timeline ----------------
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x))
const seg = (t, a, b) => clamp((t - a) / (b - a))
const lerp = (a, b, x) => a + (b - a) * x
const easeIn = (x) => x * x * x
const easeOut = (x) => 1 - (1 - x) ** 3
const easeInOut = (x) => (x < 0.5 ? 4 * x * x * x : 1 - (-2 * x + 2) ** 3 / 2)
// Damped wobble that settles to 0: used for squash recoveries and floppy sides.
const wobble = (u, f = 14, k = 7) => (u <= 0 ? 1 : Math.exp(-k * u) * Math.cos(f * u))
// Under-damped growth from 0 to 1 with a small overshoot.
const grow = (u, a = 7, w = 9) => (u <= 0 ? 0 : 1 - Math.exp(-a * u) * (Math.cos(w * u) + (a / w) * Math.sin(w * u)))

const S = 1.2
const POP = 1.15        // the moment the box bursts open
const GLOBE_FINAL = 1.0 // landed scale
const GLOBE_Y = 1.05    // landed height
const FPS = 12          // drawn "on twos"

const axisFor = { Front: [1, 0, 0, 1], Back: [1, 0, 0, -1], Right: [0, 0, 1, -1], Left: [0, 0, 1, 1] }
const q = new THREE.Quaternion(), ax = new THREE.Vector3()

function squash(obj, sy, base = 1) {
  const sx = 1 / Math.sqrt(Math.max(0.2, sy))
  obj.scale.set(sx * base, sy * base, sx * base)
}

function pose(t) {
  const P = node.Present, L = node.Lid, G = node.Globe

  // 1. Drop in (0–0.3 s), stretched while falling, squash on landing.
  const fall = easeIn(seg(t, 0, 0.3))
  let y = lerp(2.4, 0, fall), sy = t < 0.3 ? lerp(1, 1.22, fall) : 1 - 0.24 * wobble(t - 0.3, 16, 8)
  // 2. Spin half a turn with a little hop (0.45–0.95 s).
  const sp = seg(t, 0.45, 0.95)
  P.rotation.y = -0.7 + easeInOut(sp) * Math.PI
  y += Math.sin(sp * Math.PI) * 0.18
  // 3. Anticipation: crouch and tremble before the pop (0.95–POP).
  const crouch = seg(t, 0.95, POP)
  if (t > 0.95 && t < POP) { sy = 1 - 0.2 * easeOut(crouch); P.rotation.z = Math.sin(t * 90) * 0.035 * crouch }
  else P.rotation.z = 0
  // 4. Pop: snaps tall, then settles.
  if (t >= POP) sy = 1 + 0.2 * wobble(t - POP, 18, 9)
  // 5. Fade the opened box away under the globe.
  const gone = easeInOut(seg(t, 1.75, 2.15))
  squash(P, sy, 1 - gone * 0.2)
  P.position.y = y
  P.visible = gone < 0.999

  // Lid flies up and off to the right, spinning, as the box pops.
  const lf = easeOut(seg(t, POP, POP + 0.55))
  L.position.set(lerp(0, 1.4, lf), S + 0.1 + lf * 2.4 - easeIn(seg(t, POP + 0.3, POP + 0.8)) * 0.6, 0)
  L.rotation.set(-lf * 0.6, 0, -lf * 2.6)
  const lidOpacity = 1 - seg(t, POP + 0.3, POP + 0.6)

  // The four sides flop outward with a floppy overshoot.
  const open = t < POP ? 0 : 1 - wobble(t - POP, 15, 6) * Math.max(0, 1 - (t - POP) * 4) - (1 - easeOut(seg(t, POP, POP + 0.18)))
  for (const [side, [x, , z, dir]] of Object.entries(axisFor)) {
    const h = node['Hinge_' + side]
    q.setFromAxisAngle(ax.set(x, 0, z), dir * clamp(open, 0, 1.15) * Math.PI / 2)
    h.quaternion.copy(h.userData.base).premultiply(q)
  }

  P.traverse((o) => { if (o.isMesh) o.material.uniforms.uOpacity.value = 1 - gone })
  L.traverse((o) => { if (o.isMesh) o.material.uniforms.uOpacity.value = Math.min(lidOpacity, 1 - gone) })

  // Globe: jumps out of the box on an arc, stretched going up, squashed landing.
  const u = t - (POP + 0.03)
  G.visible = u > 0
  const jump = seg(u, 0, 0.55)
  const arc = lerp(0.35, GLOBE_Y, easeOut(jump)) + Math.sin(jump * Math.PI) * 0.55
  const land = u - 0.55
  const gsy = u < 0.55 ? lerp(1.3, 1, jump) : 1 - 0.16 * wobble(land, 15, 7)
  squash(G, gsy, lerp(0.28, GLOBE_FINAL, clamp(grow(u))))
  G.position.y = arc
  // Idle life once it has landed: a slow breath and sway.
  const idle = Math.max(0, t - 2.4)
  G.position.y += Math.sin(idle * 1.6) * 0.025 * clamp(idle)
  G.rotation.z = Math.sin(idle * 1.1) * 0.025 * clamp(idle)

  // Shadow follows whichever object is on the ground.
  const sh = lerp(2.0, 2.9, gone) * (1 - 0.25 * Math.sin(jump * Math.PI))
  shadow.scale.set(sh, sh * 0.62, 1)
}

// Spin of the globe's insides: a burst at the pop, then idle 0.35 rad/s, plus drag.
const spin = { target: 0, cur: 0, v: 0, tilt: 0, tiltT: 0, tv: 0, glide: 0 }
const spinAt = (t) => { const u = Math.max(0, t - POP); return 0.35 * u + 2.2 * (1 - Math.exp(-u * 3)) - 0.4 }

// ---------------- Hand-drawn effects layer (2D) ----------------
const fxg = fx.getContext('2d')
const v3 = new THREE.Vector3()
const toScreen = (x, y, z) => { v3.set(x, y, z).project(camera); return [(v3.x * 0.5 + 0.5) * innerWidth, (-v3.y * 0.5 + 0.5) * innerHeight] }
function rnd(i) { const s = Math.sin(i * 127.1) * 43758.5453; return s - Math.floor(s) }
function drawFx(t, seed) {
  fxg.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0)
  fxg.clearRect(0, 0, innerWidth, innerHeight)
  fxg.strokeStyle = '#' + INK_ON_PAGE.getHexString(); fxg.lineCap = 'round'
  // Pop burst: radial pen strokes flying out from the box top.
  const u = t - POP
  if (u > 0 && u < 0.4) {
    const [cx, cy] = toScreen(0, S * 0.9, 0)
    const scale = innerHeight / 700
    for (let i = 0; i < 11; i++) {
      const a = -Math.PI / 2 + (i / 10 - 0.5) * 2.6 + (rnd(i + seed) - 0.5) * 0.15
      const r0 = (60 + u * 420) * scale, len = (34 - u * 60) * scale * (0.6 + rnd(i * 3))
      if (len < 2) continue
      fxg.lineWidth = 2.2 * (1 - u * 1.6) + 0.6
      fxg.beginPath()
      fxg.moveTo(cx + Math.cos(a) * r0, cy + Math.sin(a) * r0)
      fxg.lineTo(cx + Math.cos(a) * (r0 + len) + (rnd(i + seed * 2) - 0.5) * 3, cy + Math.sin(a) * (r0 + len))
      fxg.stroke()
    }
  }
  // The star: pen rays that slowly turn and breathe once the globe has landed.
  const sl = t - (POP + 0.6)
  if (sl > 0 && node.Star && node.Globe.visible) {
    node.Star.getWorldPosition(v3)
    const [sx, sy] = toScreen(v3.x, v3.y, v3.z)
    const k = innerHeight / 700 * clamp(sl * 3)
    const rot = t * 0.4
    fxg.strokeStyle = '#B8975A'
    for (let i = 0; i < 12; i++) {
      const a = rot + (i * Math.PI) / 6
      const long = i % 2 === 0
      const breathe = 0.75 + 0.25 * Math.sin(t * 3 + i * 1.7)
      const r0 = 20 * k, r1 = r0 + (long ? 22 : 11) * k * breathe
      fxg.lineWidth = long ? 1.8 : 1.2
      fxg.beginPath()
      fxg.moveTo(sx + Math.cos(a) * r0, sy + Math.sin(a) * r0)
      fxg.lineTo(sx + Math.cos(a) * r1 + (rnd(i + seed) - 0.5) * 1.5, sy + Math.sin(a) * r1)
      fxg.stroke()
    }
    fxg.strokeStyle = '#' + INK_ON_PAGE.getHexString()
  }
  // Landing puffs: little scribbled arcs beside the box when it lands.
  const l = t - 0.3
  if (l > 0 && l < 0.3) {
    for (const s of [-1, 1]) {
      const [x, y] = toScreen(s * S * 0.75, 0.05, 0.6)
      fxg.lineWidth = 1.6
      for (let k = 0; k < 3; k++) {
        fxg.beginPath()
        fxg.arc(x + s * (k * 14 + l * 90), y - k * 6, 6 + k * 3, Math.PI, Math.PI * 1.9)
        fxg.stroke()
      }
    }
  }
}

// ---------------- Loop ----------------
let speed = 1, clock = 0, last = 0, live = false, marked = false, done = false
const stepped = true, frozen = false
// The intro is timed by the wall clock from mount. The animation clock used to advance
// at most 50 ms per frame, so on slow frames (or while present.glb loaded) it ran far
// behind real time and onDone came 18+ s late.
const mountedAt = performance.now()
function frame(now) {
  const dt = last ? Math.min(0.25, (now - last) / 1000) : 0
  last = now
  if (!frozen) clock += dt * speed
  // Intro poses are sampled at 12 fps for a drawn, on-twos feel.
  const tq = stepped && clock < 3 ? Math.floor(clock * FPS) / FPS : clock
  const seed = Math.floor(clock * 8)
  shared.uSeed.value = seed % 97
  sparkUniforms.uTime.value = Math.floor(clock * FPS) / FPS
  pose(tq)

  // Drag spring and glide.
  if (!dragging && Math.abs(spin.glide) > 1e-4) { spin.target += spin.glide * dt; spin.glide *= Math.exp(-dt / 0.31) }
  const r = 0.29, k = 120 / (r * r), c = 52 / r
  spin.v += (k * (spin.target - spin.cur) - c * spin.v) * dt; spin.cur += spin.v * dt
  spin.tv += (k * (spin.tiltT - spin.tilt) - c * spin.tv) * dt; spin.tilt += spin.tv * dt
  node.Spinner.rotation.y = spinAt(tq) + spin.cur
  node.Globe.rotation.x = spin.tilt

  // Snow: thrown upward at the pop, then drifting down.
  const u = tq - POP
  const lift = u > 0 ? 3.2 * Math.exp(-u * 2.6) : 0
  const p = flakeGeo.attributes.position.array
  for (let i = 0; i < FLAKES; i++) {
    let y = p[i * 3 + 1] + (lift - 1) * flakeVel[i] * dt * speed * (frozen ? 0 : 1)
    if (y < -0.28 || y > 0.8) { const [x, , z] = inDome(); p[i * 3] = x; p[i * 3 + 2] = z; y = y < 0 ? 0.75 : -0.25 }
    p[i * 3 + 1] = y
  }
  flakeGeo.attributes.position.needsUpdate = true

  drawFx(tq, seed)
  if (tq > 2.1 && !marked) { marked = true; onMark?.() }
  if (clock > 2.6 && !live) { live = true; canvas.classList.add('live') }
  if ((clock > holdUntil || (now - mountedAt) / 1000 > holdUntil + 1) && !done) { done = true; onDone?.() }
  renderer.render(scene, camera)
  raf = requestAnimationFrame(frame)
}

// ---------------- Drag ----------------
let dragging = false, lastX = 0, lastY = 0, lastMove = 0, vx = 0
canvas.addEventListener('pointerdown', (e) => {
  if (!live) return
  dragging = true; lastX = e.clientX; lastY = e.clientY; lastMove = performance.now(); vx = 0
  canvas.setPointerCapture(e.pointerId)
})
canvas.addEventListener('pointermove', (e) => {
  if (!dragging) return
  const now = performance.now(), dx = e.clientX - lastX, dy = e.clientY - lastY
  spin.target += dx * 0.006
  spin.tiltT = clamp(spin.tiltT + dy * 0.005, -0.5, 0.6)
  vx = (dx * 0.006) / Math.max(0.008, (now - lastMove) / 1000)
  lastX = e.clientX; lastY = e.clientY; lastMove = now
})
const release = () => { if (!dragging) return; dragging = false; spin.glide = performance.now() - lastMove < 80 ? vx : 0; spin.tiltT *= 0.4 }
canvas.addEventListener('pointerup', release)
canvas.addEventListener('pointercancel', release)

// ---------------- Layout & controls ----------------
function resize() {
  const w = innerWidth, h = innerHeight
  renderer.setSize(w, h, false)
  fx.width = w * devicePixelRatio; fx.height = h * devicePixelRatio
  camera.aspect = w / h
  camera.position.set(0, 1.9, w / h < 0.8 ? 7.2 * (0.8 / (w / h)) ** 0.8 : 7.2)
  camera.updateProjectionMatrix()
  camera.lookAt(LOOK)
}
addEventListener('resize', resize)

if (matchMedia('(prefers-reduced-motion: reduce)').matches) clock = 10

const dispose = () => {
  cancelAnimationFrame(raf)
  removeEventListener('resize', resize)
  renderer.dispose()
}
// Where the globe sits on screen, so the page can fly it into the header logo.
dispose.globeOnScreen = () => {
  if (!node.Globe?.visible) return null
  node.Globe.getWorldPosition(v3)
  const sc = node.Globe.scale.y
  const [, top] = toScreen(v3.x, v3.y + 1.0 * sc, v3.z)
  const [x, bottom] = toScreen(v3.x, v3.y - 0.91 * sc, v3.z)
  return { x, y: (top + bottom) / 2, h: bottom - top }
}
return dispose}
