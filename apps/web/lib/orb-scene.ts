/**
 * THEA's face, drawn with WebGL: a sphere of a few thousand points of light with two orbits around it.
 * Her voice pushes the surface outward, thinking shears it into turning bands, listening draws it in.
 * Plain WebGL 1, no library: one program, one buffer, one draw call.
 */

const SPHERE_POINTS = 3400
const CORE_POINTS = 900 // a second, smaller sphere inside, turning the other way
const CORE_RADIUS = 0.5
const ORBIT_POINTS = 260
const ORBITS = 2

const VERTEX = `
attribute vec3 a_pos;    // sphere: a unit vector; orbit: (angle, radius, which one)
attribute float a_orbit; // 0 sphere, 1 orbit
uniform float u_spin, u_flow, u_voice, u_think, u_listen, u_alert, u_tired, u_size;
varying float v_light, v_alpha;

mat3 rotX(float a) { float c = cos(a), s = sin(a); return mat3(1., 0., 0., 0., c, s, 0., -s, c); }
mat3 rotY(float a) { float c = cos(a), s = sin(a); return mat3(c, 0., -s, 0., 1., 0., s, 0., c); }
mat3 rotZ(float a) { float c = cos(a), s = sin(a); return mat3(c, s, 0., -s, c, 0., 0., 0., 1.); }

// Overlapping waves: smooth and never quite repeating.
float swell(vec3 p, float t) {
  return (sin(p.x * 2.1 + t) + sin(p.y * 2.7 - t * 1.3 + p.x) + sin(p.z * 2.4 + t * .8 + p.y * 1.4)) / 3.;
}

void main() {
  vec3 p;
  float size, light, alpha;
  if (a_orbit < .5) {
    float shear = u_think * 1.1 * sin(a_pos.y * 6. + u_flow * .9);
    bool core = length(a_pos) < .9;
    vec3 q = rotY(core ? -u_spin * 1.8 : u_spin + shear) * a_pos;
    float slow = swell(q * 1.5, u_flow);
    float fine = swell(q * 4.6, u_flow * 2.2 + 3.);
    float r = 1. + .07 * slow + .05 * u_think * fine - .07 * u_listen
            + u_voice * (.16 * slow + .34 * max(fine, 0.))
            + u_alert * (.05 * sin(u_flow * 5.) + .1 * smoothstep(.45, 1., fine))
            - u_tired * .06;
    p = rotX(.38) * (q * r);
    // Bands of light travel over the surface, so it looks alive even when she's quiet.
    float band = smoothstep(.15, .75, slow);
    light = band * .75 + smoothstep(.1, .9, fine) * (.25 + u_voice) + .3 * u_listen + .35 * u_alert;
    alpha = (.75 + .6 * band) * (1. - .45 * u_tired);
    size = .85 + .75 * band + .9 * smoothstep(.2, 1., fine) * (.3 + u_voice);
    if (core) { light = .55 + .45 * band; alpha = 1.1; size *= .85; }
  } else {
    float way = a_pos.z < .5 ? 1. : -1.;
    float angle = a_pos.x + u_spin * 1.7 * way;
    p = vec3(cos(angle), 0., sin(angle)) * (a_pos.y + .05 * u_voice - .05 * u_listen);
    // Alert, the orbits stand upright; tired, they sink almost flat.
    p = rotZ(way * (.42 + .06 * sin(u_flow * .3) + .5 * u_alert - .3 * u_tired)) * rotX(.3 * way) * p;
    // One bright head chasing round each orbit, fading behind it.
    float behind = fract((a_pos.x * way) / 6.28318 + u_flow * (.05 + .12 * u_think));
    light = pow(behind, 6.);
    alpha = (.16 + .84 * pow(behind, 3.)) * (1. - .5 * u_tired);
    size = .75 + 1.1 * pow(behind, 10.);
  }
  float depth = clamp((p.z + 1.3) / 2.6, 0., 1.);
  float near = 3.4 / (4.4 - p.z);
  v_light = clamp(light, 0., 1.);
  v_alpha = alpha * mix(.1, 1., depth * depth);
  gl_Position = vec4(p.xy * near * .8, 0., 1.);
  gl_PointSize = u_size * size * near;
}`

const FRAGMENT = `
precision mediump float;
uniform vec3 u_arc, u_glint;
varying float v_light, v_alpha;
void main() {
  float a = smoothstep(.5, .08, length(gl_PointCoord - .5)) * v_alpha;
  vec3 color = mix(u_arc, u_glint, v_light);
  gl_FragColor = vec4(color * a, a * .7); // light adds up: overlapping points glow
}`

/** 0 to 1, but thinking hard goes on to almost 2. */
export type OrbMood = { voice: number; think: number; listen: number; alert: number; tired: number }

/** Evenly spread points on a sphere, as (x, y, z, 0). */
function sphere(count: number, radius: number): number[] {
  const golden = Math.PI * (3 - Math.sqrt(5))
  return Array.from({ length: count }, (_, i) => {
    const y = 1 - (2 * (i + 0.5)) / count
    const r = Math.sqrt(1 - y * y)
    return [Math.cos(golden * i) * r * radius, y * radius, Math.sin(golden * i) * r * radius, 0]
  }).flat()
}

function points(): Float32Array {
  const data = [...sphere(SPHERE_POINTS, 1), ...sphere(CORE_POINTS, CORE_RADIUS)]
  for (let ring = 0; ring < ORBITS; ring++)
    for (let i = 0; i < ORBIT_POINTS; i++)
      data.push((i / ORBIT_POINTS) * Math.PI * 2, 1.34 + ring * 0.16, ring, 1)
  return new Float32Array(data)
}

/** '#4fb3ff' -> [0.31, 0.7, 1]. The colours come from the design tokens. */
function rgb(token: string): [number, number, number] {
  const hex = getComputedStyle(document.documentElement).getPropertyValue(token).trim().slice(1)
  const value = parseInt(hex.length === 3 ? hex.replace(/./g, '$&$&') : hex, 16)
  return [(value >> 16) / 255, ((value >> 8) & 255) / 255, (value & 255) / 255]
}

export class OrbScene {
  private spin = 0
  private flow = 0
  private mood: OrbMood = { voice: 0, think: 0, listen: 0, alert: 0, tired: 0 }
  private uniforms: Record<string, WebGLUniformLocation | null> = {}

  private constructor(
    private gl: WebGLRenderingContext,
    program: WebGLProgram,
  ) {
    for (const name of [
      'spin',
      'flow',
      'voice',
      'think',
      'listen',
      'alert',
      'tired',
      'size',
      'arc',
      'glint',
    ])
      this.uniforms[name] = gl.getUniformLocation(program, `u_${name}`)
    gl.useProgram(program)
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ARRAY_BUFFER, points(), gl.STATIC_DRAW)
    const pos = gl.getAttribLocation(program, 'a_pos')
    const orbit = gl.getAttribLocation(program, 'a_orbit')
    gl.enableVertexAttribArray(pos)
    gl.vertexAttribPointer(pos, 3, gl.FLOAT, false, 16, 0)
    gl.enableVertexAttribArray(orbit)
    gl.vertexAttribPointer(orbit, 1, gl.FLOAT, false, 16, 12)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE)
    gl.uniform3fv(this.uniforms.arc, rgb('--color-arc'))
    gl.uniform3fv(this.uniforms.glint, rgb('--color-glint'))
  }

  /** Null when the device has no WebGL; the page keeps its plain glow then. */
  static create(canvas: HTMLCanvasElement): OrbScene | null {
    const gl = canvas.getContext('webgl', { alpha: true, antialias: false, depth: false })
    if (!gl) return null
    const program = gl.createProgram()
    for (const [type, source] of [
      [gl.VERTEX_SHADER, VERTEX],
      [gl.FRAGMENT_SHADER, FRAGMENT],
    ] as const) {
      const shader = gl.createShader(type)
      if (!shader) return null
      gl.shaderSource(shader, source)
      gl.compileShader(shader)
      gl.attachShader(program, shader)
    }
    gl.linkProgram(program)
    return gl.getProgramParameter(program, gl.LINK_STATUS) ? new OrbScene(gl, program) : null
  }

  /** Moves everything on by `seconds` towards `target`, and draws. */
  frame(target: OrbMood, seconds: number): void {
    const { gl, mood, uniforms } = this
    const ease = (from: number, to: number, speed: number) =>
      from + (to - from) * (1 - Math.exp(-speed * seconds))
    // Her voice rises fast and falls a little slower, like a level meter.
    mood.voice = ease(mood.voice, target.voice, target.voice > mood.voice ? 22 : 9)
    mood.think = ease(mood.think, target.think, 3)
    mood.listen = ease(mood.listen, target.listen, 6)
    mood.alert = ease(mood.alert, target.alert, 5)
    mood.tired = ease(mood.tired, target.tired, 0.8)
    const pace = 1 - 0.55 * mood.tired
    this.spin += seconds * pace * (0.16 + 0.5 * mood.think + 0.35 * mood.voice + 0.3 * mood.alert)
    this.flow += seconds * pace * (0.55 + 1.5 * mood.think + 1.2 * mood.voice + 0.8 * mood.alert)

    const { width, height } = gl.canvas
    gl.viewport(0, 0, width, height)
    gl.clearColor(0, 0, 0, 0)
    gl.clear(gl.COLOR_BUFFER_BIT)
    gl.uniform1f(uniforms.spin, this.spin)
    gl.uniform1f(uniforms.flow, this.flow)
    gl.uniform1f(uniforms.voice, mood.voice)
    gl.uniform1f(uniforms.think, mood.think)
    gl.uniform1f(uniforms.listen, mood.listen)
    gl.uniform1f(uniforms.alert, mood.alert)
    gl.uniform1f(uniforms.tired, mood.tired)
    gl.uniform1f(uniforms.size, Math.max(2, width / 140))
    gl.drawArrays(gl.POINTS, 0, SPHERE_POINTS + CORE_POINTS + ORBITS * ORBIT_POINTS)
  }

  dispose(): void {
    this.gl.getExtension('WEBGL_lose_context')?.loseContext()
  }
}
