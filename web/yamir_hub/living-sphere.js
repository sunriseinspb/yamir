(() => {
  "use strict";

  /* YAMIR Hub — 3D Volumetric Territory Spectrum Living Sphere (v5)
   * Preserves authentic YAMIR organic double contour, Volumetric Liquid Silk depth,
   * and D-005R.3.1 Day Spectrum physics:
   * - Clean luminous pearl glass sphere when selected-day total == 0 (never paints fake data).
   * - Volumetric saturation (u_density) grows organically from light wisps to full silk as day events accrue.
   * - Each of the 4 channels holds a coherent 3D territory whose radius scales with its share of the day,
   *   with local soft-winner phase separation so dominant channels visibly capture space without muddying.
   * - Signals share drives subtle internal turbulence (u_frag) as an intuitive visual cue of day tension.
   * - Automatic graceful 2D Canvas fallback with identical empty-pearl and proportional rules.
   */

  const PALETTES_2D = {
    pearl: { light: "124, 152, 188", dark: "148, 175, 212" },
    sensors: { light: "2, 132, 199", dark: "34, 211, 238" },   // Cyan — датчики и замеры
    notes: { light: "124, 58, 237", dark: "167, 139, 250" },   // Violet — личные отметки
    context: { light: "5, 150, 105", dark: "52, 211, 153" },   // Emerald — среда и события
    signals: { light: "217, 119, 6", dark: "251, 191, 36" },   // Amber — сигналы внимания
  };

  function stateDynamics(kind) {
    switch (kind) {
      case "listening":
        return { speed: 1.50, wave: 0.032, breathRate: 1.95, swirl: 1.35 };
      case "thinking":
        return { speed: 1.80, wave: 0.025, breathRate: 2.35, swirl: 1.65 };
      case "speaking":
        return { speed: 1.35, wave: 0.030, breathRate: 1.80, swirl: 1.25 };
      case "overload":
      case "alert":
        return { speed: 1.48, wave: 0.026, breathRate: 1.48, swirl: 1.72 };
      case "focus":
      case "cyan":
      case "green":
      case "violet":
        return { speed: 1.08, wave: 0.020, breathRate: 1.14, swirl: 1.02 };
      case "dmn_rest":
      case "calm":
        return { speed: 0.82, wave: 0.017, breathRate: 0.90, swirl: 0.84 };
      default:
        return { speed: 0.72, wave: 0.015, breathRate: 0.84, swirl: 0.76 };
    }
  }

  function computeSpectrumParams(counts, meta) {
    const s = Math.max(0, Number(counts && counts.sensors ? counts.sensors : 0));
    const n = Math.max(0, Number(counts && counts.notes ? counts.notes : 0));
    const c = Math.max(0, Number(counts && counts.context ? counts.context : 0));
    const g = Math.max(0, Number(counts && counts.signals ? counts.signals : 0));
    const total = s + n + c + g;
    if (total <= 0) {
      return {
        total: 0,
        weights: [0.0, 0.0, 0.0, 0.0],
        density: 0.0,
        fragmentation: 0.0,
      };
    }
    const w0 = s / total;
    const w1 = n / total;
    const w2 = c / total;
    const w3 = g / total;
    const density =
      meta && typeof meta.density === "number" && Number.isFinite(meta.density)
        ? Math.max(0.0, Math.min(1.0, meta.density))
        : Math.min(1.0, 0.12 + 0.88 * Math.pow(Math.min(total, 28) / 28.0, 0.78));
    const fragmentation =
      meta && typeof meta.fragmentation === "number" && Number.isFinite(meta.fragmentation)
        ? Math.max(0.0, Math.min(0.9, meta.fragmentation))
        : Math.min(0.9, w3 * 1.45) * density;
    return {
      total,
      weights: [w0, w1, w2, w3],
      density,
      fragmentation,
    };
  }

  function compileShader(gl, type, src) {
    const sh = gl.createShader(type);
    if (!sh) return null;
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  }

  function createProgram(gl, vsSrc, fsSrc) {
    const vs = compileShader(gl, gl.VERTEX_SHADER, vsSrc);
    const fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return null;
    const prog = gl.createProgram();
    if (!prog) return null;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      gl.deleteProgram(prog);
      return null;
    }
    return prog;
  }

  const SILK_VS = `
    attribute vec2 a_pos;
    varying vec2 v_uv;
    void main() {
      v_uv = a_pos;
      gl_Position = vec4(a_pos, 0.0, 1.0);
    }
  `;

  const SILK_FS = `
    precision highp float;
    varying vec2 v_uv;

    uniform float u_time;
    uniform float u_dark;
    uniform float u_voice;
    uniform float u_pulse;
    uniform float u_cutaway;
    uniform float u_waveAmp;
    uniform float u_breathRate;
    uniform float u_swirl;
    uniform float u_density;
    uniform float u_frag;
    uniform vec2  u_rot;
    uniform vec4  u_weights;

    mat2 rot2(float a) {
      float c = cos(a), s = sin(a);
      return mat2(c, -s, s, c);
    }

    mat3 rotY(float a) {
      float c = cos(a), s = sin(a);
      return mat3(c, 0.0, s, 0.0, 1.0, 0.0, -s, 0.0, c);
    }

    mat3 rotX(float a) {
      float c = cos(a), s = sin(a);
      return mat3(1.0, 0.0, 0.0, 0.0, c, -s, 0.0, s, c);
    }

    float organicRadius(float ang, float t, float amp, float pulse, float voice, float cut) {
      float breath = sin(t * u_breathRate) * 0.024 + voice * 0.048;
      float w1 = sin(ang * 3.0 + t * 1.30) * amp;
      float w2 = cos(ang * 5.0 - t * 1.02) * (amp * 0.50);
      float w3 = sin(ang * 2.0 - t * 0.74) * (amp * 0.44);
      float wv = sin(ang * 7.0 + t * 3.10) * (voice * 0.015);
      float baseR = mix(0.765, 0.820, cut);
      return baseR * (1.0 + breath + (w1 + w2 + w3 + wv + pulse * 0.036) * (1.0 - cut * 0.72));
    }

    float gyroid(vec3 p) {
      return dot(sin(p), cos(p.yzx));
    }

    vec3 advectLiquid(vec3 p, float t) {
      float r = length(p);
      vec3 q = p;
      float swirlEff = u_swirl + u_frag * 0.65;
      float twist = (0.68 * sin(t * 0.34) + 0.88 * r * swirlEff);
      q.xz = rot2(twist) * q.xz;
      q.yz = rot2(0.40 * cos(t * 0.29 + q.x * 1.4) * swirlEff) * q.yz;

      float fAmp = 0.24 + 0.06 * u_swirl + u_frag * 0.22 + u_voice * 0.11 + u_pulse * 0.10;
      float fFreq = 2.35 + u_frag * 0.85;
      vec3 d1 = vec3(
        sin(q.y * fFreq + t * 0.62) * cos(q.z * (fFreq - 0.2) - t * 0.48),
        sin(q.z * (fFreq - 0.05) - t * 0.54) * cos(q.x * (fFreq - 0.15) + t * 0.45),
        sin(q.x * (fFreq + 0.1) + t * 0.50) * cos(q.y * (fFreq - 0.05) - t * 0.58)
      );
      q += d1 * fAmp;
      return q;
    }

    float territory3D(vec3 p, vec3 anchor, float rad, float edgeBend) {
      float d = length(p - anchor) + edgeBend;
      return 1.0 - smoothstep(rad * 0.44, rad * 1.18, d);
    }

    vec4 sampleSpectrumVolume(vec3 p, float t, out vec4 outTerr) {
      vec3 q = advectLiquid(p, t);
      float radialEnv = 1.0 - smoothstep(0.32, 1.02, length(p));
      float cymatic = u_voice * 0.26 * sin(length(p) * 10.5 - t * 7.2) +
                      u_pulse * 0.32 * sin(length(p) * 9.0 - (1.0 - u_pulse) * 8.0);

      // Gentle 3D territory boundary warp so color domains undulate organically
      vec3 pWarp = p + 0.14 * vec3(
        sin(p.y * 2.6 + t * 0.34),
        cos(p.z * 2.5 - t * 0.31),
        sin(p.x * 2.7 + t * 0.28)
      ) * (1.0 + u_frag * 0.65);

      float edgeNoise = gyroid(p * 2.8 + vec3(t * 0.18, -t * 0.15, t * 0.12)) * (0.065 + u_frag * 0.045);

      // Four maximally separated tetrahedral anchors that slowly breathe inside the orb
      vec3 a0 = normalize(vec3(-0.62,  0.48,  0.46)) * 0.44 + vec3(sin(t * 0.22), cos(t * 0.19), sin(t * 0.17)) * 0.07;
      vec3 a1 = normalize(vec3( 0.60,  0.52, -0.44)) * 0.44 + vec3(cos(t * 0.20), sin(t * 0.23), -cos(t * 0.16)) * 0.07;
      vec3 a2 = normalize(vec3(-0.46, -0.60, -0.48)) * 0.44 + vec3(-sin(t * 0.18), cos(t * 0.21), sin(t * 0.19)) * 0.07;
      vec3 a3 = normalize(vec3( 0.56, -0.50,  0.52)) * 0.44 + vec3(cos(t * 0.24), -sin(t * 0.21), cos(t * 0.18)) * 0.07;

      // Territory radii grow directly with each channel's share of the day
      float rad0 = 0.22 + pow(max(0.0001, u_weights.x), 0.52) * 1.32;
      float rad1 = 0.22 + pow(max(0.0001, u_weights.y), 0.52) * 1.32;
      float rad2 = 0.22 + pow(max(0.0001, u_weights.z), 0.52) * 1.32;
      float rad3 = 0.22 + pow(max(0.0001, u_weights.w), 0.52) * 1.32;

      float t0 = territory3D(pWarp, a0, rad0, edgeNoise) * step(0.001, u_weights.x);
      float t1 = territory3D(pWarp, a1, rad1, -edgeNoise) * step(0.001, u_weights.y);
      float t2 = territory3D(pWarp, a2, rad2, edgeNoise * 0.9) * step(0.001, u_weights.z);
      float t3 = territory3D(pWarp, a3, rad3, -edgeNoise * 1.1) * step(0.001, u_weights.w);
      outTerr = vec4(t0, t1, t2, t3);

      // Internal liquid-silk gyroid folds inside each territory
      float g0 = gyroid(q * 2.10 + vec3( 0.0 + t * 0.26,  0.4 - t * 0.21,  0.2 + t * 0.17) + cymatic);
      float g1 = gyroid(q.yzx * 2.20 + vec3( 2.1 - t * 0.23,  1.4 + t * 0.24, -0.8 + t * 0.19) - cymatic * 0.8);
      float g2 = gyroid(q.zxy * 2.00 + vec3(-1.8 + t * 0.19, -2.2 - t * 0.23,  1.6 - t * 0.21) + cymatic * 0.6);
      float g3 = gyroid((q * (2.30 + u_frag * 0.45) + vec3(3.1, -1.2, 2.4)) + vec3(t * 0.32, t * 0.20, -t * 0.28));

      float ridgeSharp = mix(3.35, 2.15, u_density);
      float f0 = exp(-abs(g0 - 0.10) * ridgeSharp);
      float f1 = exp(-abs(g1 + 0.12) * ridgeSharp);
      float f2 = exp(-abs(g2 - 0.14) * ridgeSharp);
      float f3 = exp(-abs(g3 + 0.08) * (ridgeSharp + 0.15));

      float s0 = (0.18 + 0.82 * f0) * (0.06 + 0.94 * t0) * radialEnv * pow(max(0.0001, u_weights.x), 0.36) * step(0.001, u_weights.x);
      float s1 = (0.18 + 0.82 * f1) * (0.06 + 0.94 * t1) * radialEnv * pow(max(0.0001, u_weights.y), 0.36) * step(0.001, u_weights.y);
      float s2 = (0.18 + 0.82 * f2) * (0.06 + 0.94 * t2) * radialEnv * pow(max(0.0001, u_weights.z), 0.36) * step(0.001, u_weights.z);
      float s3 = (0.18 + 0.82 * f3) * (0.06 + 0.94 * t3) * radialEnv * pow(max(0.0001, u_weights.w), 0.36) * step(0.001, u_weights.w);

      if (u_cutaway > 0.005) {
        float rXZ = length(p.xz);
        float w0 = 0.048 * sin(p.x * 3.6 + t * 1.15) * cos(p.z * 3.2 - t * 0.85);
        float w1 = 0.048 * cos(p.z * 3.8 - t * 1.05) * sin(p.x * 3.0 + t * 0.92);
        float w2 = 0.048 * sin(p.x * 3.2 - t * 0.95) * cos(p.z * 3.5 + t * 1.08);
        float w3 = 0.048 * cos(p.x * 4.0 + t * 1.25) * sin(p.z * 3.4 - t * 0.90);

        float discR2 = 0.20 + pow(max(0.0001, u_weights.z), 0.48) * 0.64;
        float discR0 = 0.20 + pow(max(0.0001, u_weights.x), 0.48) * 0.64;
        float discR1 = 0.20 + pow(max(0.0001, u_weights.y), 0.48) * 0.64;
        float discR3 = 0.20 + pow(max(0.0001, u_weights.w), 0.48) * 0.64;

        float c2 = exp(-abs(p.y - 0.54 - w2) * 13.5) * (1.0 - smoothstep(discR2 * 0.55, discR2, rXZ)) * smoothstep(0.06, 0.18, rXZ) * step(0.001, u_weights.z) * (0.45 + 0.95 * u_weights.z);
        float c0 = exp(-abs(p.y - 0.18 - w0) * 13.5) * (1.0 - smoothstep(discR0 * 0.55, discR0, rXZ)) * smoothstep(0.06, 0.18, rXZ) * step(0.001, u_weights.x) * (0.45 + 0.95 * u_weights.x);
        float c1 = exp(-abs(p.y + 0.18 - w1) * 13.5) * (1.0 - smoothstep(discR1 * 0.55, discR1, rXZ)) * smoothstep(0.06, 0.18, rXZ) * step(0.001, u_weights.y) * (0.45 + 0.95 * u_weights.y);
        float c3 = exp(-abs(p.y + 0.54 - w3) * 13.5) * (1.0 - smoothstep(discR3 * 0.55, discR3, rXZ)) * smoothstep(0.06, 0.18, rXZ) * step(0.001, u_weights.w) * (0.45 + 0.95 * u_weights.w);

        s0 = mix(s0, c0, u_cutaway);
        s1 = mix(s1, c1, u_cutaway);
        s2 = mix(s2, c2, u_cutaway);
        s3 = mix(s3, c3, u_cutaway);
        outTerr = mix(outTerr, vec4(c0, c1, c2, c3), u_cutaway);
      }

      return vec4(s0, s1, s2, s3);
    }

    void main() {
      vec2 p = v_uv;
      float r = length(p);
      float ang = atan(p.y, p.x);
      float t = u_time;

      vec3 cCyan    = mix(vec3(2.0/255.0, 132.0/255.0, 199.0/255.0), vec3(34.0/255.0, 211.0/255.0, 238.0/255.0), u_dark);
      vec3 cViolet  = mix(vec3(124.0/255.0, 58.0/255.0, 237.0/255.0), vec3(167.0/255.0, 139.0/255.0, 250.0/255.0), u_dark);
      vec3 cEmerald = mix(vec3(5.0/255.0, 150.0/255.0, 105.0/255.0), vec3(52.0/255.0, 211.0/255.0, 153.0/255.0), u_dark);
      vec3 cAmber   = mix(vec3(217.0/255.0, 119.0/255.0, 6.0/255.0), vec3(251.0/255.0, 191.0/255.0, 36.0/255.0), u_dark);
      vec3 cPearl   = mix(vec3(148.0/255.0, 174.0/255.0, 196.0/255.0), vec3(124.0/255.0, 154.0/255.0, 188.0/255.0), u_dark);

      float wTotal = u_weights.x + u_weights.y + u_weights.z + u_weights.w;
      float densityVis = smoothstep(0.0, 0.06, u_density) * step(0.001, wTotal);
      vec3 domTint = (cCyan * u_weights.x + cViolet * u_weights.y + cEmerald * u_weights.z + cAmber * u_weights.w) / max(0.0001, wTotal);

      // Subtle angular accent from present channels only (never paints absent channels)
      vec3 secondaryTint = mix(
        domTint,
        (cCyan * u_weights.x * (0.6 + 0.4 * sin(ang + t * 0.35)) +
         cViolet * u_weights.y * (0.6 + 0.4 * cos(ang - t * 0.28)) +
         cEmerald * u_weights.z * (0.6 + 0.4 * sin(ang * 1.4 - t * 0.24)) +
         cAmber * u_weights.w * (0.6 + 0.4 * cos(ang * 1.3 + t * 0.31))) / max(0.0001, wTotal),
        0.55
      );

      float R = organicRadius(ang, t, u_waveAmp, u_pulse, u_voice, u_cutaway);

      // 1. Soft breathing outer atmospheric aura (neutral pearl when empty; follows dominant channel when populated)
      float auraDist = max(0.0, r - R * 0.78);
      float auraEnv = exp(-auraDist * 5.6) * (1.0 - smoothstep(0.86, 1.0, r));
      vec3 auraHue = mix(cPearl, secondaryTint, densityVis * 0.90);
      float auraPower = mix(0.11, 0.16, u_dark) + densityVis * mix(0.06, 0.09, u_dark);
      auraPower *= (1.0 - u_cutaway * 0.55);
      vec3 col = auraHue * auraEnv * auraPower;
      float alpha = clamp(auraEnv * auraPower * 1.2, 0.0, 0.9);

      // Tap refraction ripple wave
      float waveR = (1.0 - u_pulse) * 0.96;
      float rippleRing = exp(-abs(r - waveR) * 42.0) * u_pulse * 0.48;
      col += mix(cPearl, domTint, densityVis) * rippleRing;
      alpha = max(alpha, rippleRing * 0.72);

      // 2. Inside YAMIR's organic living membrane
      float insideAA = 1.0 - smoothstep(R - 0.011, R + 0.007, r);
      if (insideAA > 0.001) {
        vec2 pn = p / max(0.001, R);
        float r2 = dot(pn, pn);
        float zSurf = sqrt(max(0.0, 1.0 - min(1.0, r2)));
        vec3 N_glass = normalize(vec3(pn.x, pn.y, zSurf));

        float tiltX = u_rot.x + mix(sin(t * 0.32) * 0.15, 0.36, u_cutaway);
        float tiltY = u_rot.y + t * 0.20;
        mat3 M = rotX(tiltX) * rotY(tiltY);

        vec2 refrXY = pn * mix(1.0 - 0.14 * (1.0 - zSurf), 1.0, u_cutaway);

        vec3 accum = vec3(0.0);
        float T = 1.0;

        if (densityVis > 0.001) {
          const int STEPS = 22;
          float span = max(0.16, 2.0 * zSurf);
          float dt = span / float(STEPS);
          vec3 keyLight = normalize(vec3(-0.46, 0.58, 0.72));
          vec4 activeMask = step(vec4(0.001), u_weights);
          float volGain = (0.28 + 0.72 * u_density) * densityVis;

          for (int i = 0; i < STEPS; i++) {
            float u = (float(i) + 0.5) / float(STEPS);
            float z = mix(zSurf, -zSurf, u);
            vec3 posView = vec3(refrXY * mix(0.96, 1.04, u), z);
            vec3 posOrb = M * posView;

            vec4 terr = vec4(0.0);
            vec4 raw = sampleSpectrumVolume(posOrb, t, terr);
            float mVal = max(max(raw.x, raw.y), max(raw.z, raw.w));

            if (mVal > 0.03) {
              // Local soft-winner with territorial priority so dominant colors visibly claim space
              vec4 normRaw = raw / max(0.0001, mVal);
              vec4 logits = (normRaw - 0.50) * 4.6 + terr * 6.0 + log(max(u_weights, vec4(0.004))) * 1.15;
              vec4 sharp = exp(clamp(logits, -12.0, 12.0)) * activeMask;
              float wSum = max(0.0001, sharp.x + sharp.y + sharp.z + sharp.w);
              vec4 w = sharp / wSum;

              vec3 pureHue = cCyan * w.x + cViolet * w.y + cEmerald * w.z + cAmber * w.w;

              float depthShade = mix(1.08, 0.58, u);
              float directional = 0.78 + 0.28 * dot(normalize(posView + vec3(0.001)), keyLight);
              float silkRidge = pow(clamp(mVal, 0.0, 1.0), 2.2);

              vec3 ribbonCol;
              if (u_dark > 0.5) {
                ribbonCol = pureHue * (0.88 * depthShade * directional) +
                            mix(pureHue, vec3(0.96, 0.99, 1.0), 0.32) * silkRidge * 0.28;
              } else {
                ribbonCol = pureHue * (0.95 * depthShade * directional) +
                            vec3(1.0) * silkRidge * 0.22;
              }

              float density = smoothstep(0.03, 0.85, mVal) * mix(2.45, 2.25, u_dark) * volGain;
              float stepAlpha = 1.0 - exp(-density * dt * 2.35);

              accum += T * ribbonCol * stepAlpha;
              T *= (1.0 - stepAlpha);
              if (T < 0.03) break;
            }
          }
        }

        float coreGrad = clamp(dot(N_glass, normalize(vec3(-0.34, 0.42, 0.84))), 0.0, 1.0);
        vec3 coreBackdrop;
        if (u_dark > 0.5) {
          coreBackdrop = mix(vec3(10.0/255.0, 18.0/255.0, 34.0/255.0), vec3(28.0/255.0, 50.0/255.0, 82.0/255.0), coreGrad * 0.85);
        } else {
          coreBackdrop = mix(vec3(222.0/255.0, 236.0/255.0, 246.0/255.0), vec3(0.99, 0.995, 1.0), 0.34 + coreGrad * 0.66);
        }

        vec3 orbCol = accum + T * coreBackdrop;

        // Subtle iridescent Fresnel glass edge & small, restrained studio catchlight
        float fresnel = pow(max(0.0001, 1.0 - zSurf), 3.1);
        vec3 Lspec = normalize(vec3(-0.46, 0.54, 0.70));
        float specHighlight = pow(max(0.0001, dot(N_glass, normalize(Lspec + vec3(0.0, 0.0, 1.0)))), 110.0);
        float microGlint = smoothstep(0.955, 0.996, dot(N_glass, Lspec));

        vec3 iridEdge = mix(cPearl, secondaryTint, densityVis * 0.88);

        float glassVis = 1.0 - u_cutaway * 0.78;
        if (u_dark > 0.5) {
          orbCol = mix(orbCol, iridEdge * 0.85, fresnel * 0.34 * glassVis);
          orbCol += vec3(0.92, 0.97, 1.0) * (specHighlight * 0.15 + microGlint * 0.04) * glassVis;
        } else {
          orbCol = mix(orbCol, iridEdge * 0.88, fresnel * 0.28 * glassVis);
          orbCol += vec3(1.0) * (specHighlight * 0.22 + microGlint * 0.07) * glassVis;
        }

        float orbAlpha = mix(0.97, clamp(1.0 - T * 0.84, 0.14, 0.98), u_cutaway);
        col = mix(col, clamp(orbCol, 0.0, 1.0), insideAA * orbAlpha);
        alpha = max(alpha, insideAA * orbAlpha);
      }

      // 3. Signature organic double contour ring (neutral pearl when empty; tinted by present channels otherwise)
      vec3 ringGrad = mix(cPearl, secondaryTint, densityVis * 0.90);

      float primaryRing = exp(-abs(r - R) * 145.0) * mix(0.66, 0.30, u_cutaway);
      col = mix(col, ringGrad, clamp(primaryRing * mix(0.62, 0.82, u_dark), 0.0, 0.95));
      alpha = max(alpha, primaryRing * mix(0.64, 0.82, u_dark));

      float Recho = organicRadius(ang, -t * 0.72, u_waveAmp * 1.35, u_pulse * 0.6, u_voice * 0.8, u_cutaway) * 1.062;
      float echoRing = exp(-abs(r - Recho) * 180.0) * mix(0.28, 0.10, u_cutaway);
      col = mix(col, mix(cPearl, domTint, densityVis * 0.85), clamp(echoRing * 0.72, 0.0, 0.6));
      alpha = max(alpha, echoRing * 0.60);

      gl_FragColor = vec4(clamp(col, 0.0, 1.0), clamp(alpha, 0.0, 1.0));
    }
  `;

  function mountWebGLSilk(canvas) {
    let gl = null;
    try {
      gl = canvas.getContext("webgl", { alpha: true, antialias: true, premultipliedAlpha: false });
    } catch (_) {
      return null;
    }
    if (!gl) return null;

    let prog = null;
    let quad = null;
    let locs = null;

    function initResources() {
      prog = createProgram(gl, SILK_VS, SILK_FS);
      if (!prog) return false;
      quad = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, quad);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      locs = {
        pos: gl.getAttribLocation(prog, "a_pos"),
        time: gl.getUniformLocation(prog, "u_time"),
        dark: gl.getUniformLocation(prog, "u_dark"),
        voice: gl.getUniformLocation(prog, "u_voice"),
        pulse: gl.getUniformLocation(prog, "u_pulse"),
        cutaway: gl.getUniformLocation(prog, "u_cutaway"),
        waveAmp: gl.getUniformLocation(prog, "u_waveAmp"),
        breathRate: gl.getUniformLocation(prog, "u_breathRate"),
        swirl: gl.getUniformLocation(prog, "u_swirl"),
        density: gl.getUniformLocation(prog, "u_density"),
        frag: gl.getUniformLocation(prog, "u_frag"),
        rot: gl.getUniformLocation(prog, "u_rot"),
        weights: gl.getUniformLocation(prog, "u_weights"),
      };
      return true;
    }

    if (!initResources()) return null;

    const reduceMotion = Boolean(
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );

    const state = {
      theme: document.documentElement.dataset.theme === "dark" ? "dark" : "light",
      counts: { sensors: 0, notes: 0, context: 0, signals: 0 },
      weights: [0.0, 0.0, 0.0, 0.0],
      targetWeights: [0.0, 0.0, 0.0, 0.0],
      density: 0.0,
      targetDensity: 0.0,
      frag: 0.0,
      targetFrag: 0.0,
      stateKind: "buffering",
      voiceLevel: 0,
      targetVoiceLevel: 0,
      cutaway: 0,
      targetCutaway: 0,
      tapPulse: 0,
      rotX: 0.12,
      rotY: 0.18,
      hoverX: 0,
      hoverY: 0,
      targetHoverX: 0,
      targetHoverY: 0,
      velX: 0,
      velY: 0,
      dragging: false,
      dragDist: 0,
      lastPtrX: 0,
      lastPtrY: 0,
      suppressClickUntil: 0,
      contextLost: false,
      pausedHidden: Boolean(document.hidden),
      t: 0,
      lastTs: performance.now(),
      rafId: null,
    };

    const parentBtn = canvas.parentElement;

    const onPointerDown = (evt) => {
      if (evt.button !== undefined && evt.button !== 0) return;
      state.dragging = true;
      state.dragDist = 0;
      state.lastPtrX = evt.clientX;
      state.lastPtrY = evt.clientY;
    };

    const onPointerMove = (evt) => {
      if (state.dragging) {
        const dx = evt.clientX - state.lastPtrX;
        const dy = evt.clientY - state.lastPtrY;
        state.dragDist += Math.hypot(dx, dy);
        state.lastPtrX = evt.clientX;
        state.lastPtrY = evt.clientY;
        if (state.dragDist >= 5) {
          state.rotY += dx * 0.012;
          state.rotX = Math.max(-1.15, Math.min(1.15, state.rotX + dy * 0.012));
          state.velY = dx * 0.008;
          state.velX = dy * 0.008;
        }
        return;
      }
      const rect = canvas.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const nx = ((evt.clientX - rect.left) / rect.width) * 2 - 1;
      const ny = ((evt.clientY - rect.top) / rect.height) * 2 - 1;
      state.targetHoverY = nx * 0.34;
      state.targetHoverX = -ny * 0.34;
    };

    const endPointer = () => {
      if (!state.dragging) return;
      if (state.dragDist >= 6) {
        // Intentional 360° orbit drag: suppress synthetic click so voice dialog does not fire
        state.suppressClickUntil = performance.now() + 340;
      } else {
        state.tapPulse = 1.0;
      }
      state.dragging = false;
    };

    const onPointerLeave = () => {
      state.targetHoverX = 0;
      state.targetHoverY = 0;
      endPointer();
    };

    const onParentClickCapture = (evt) => {
      if (performance.now() < state.suppressClickUntil) {
        evt.stopImmediatePropagation();
        evt.preventDefault();
        state.suppressClickUntil = 0;
      }
    };

    const onContextLost = (evt) => {
      evt.preventDefault();
      state.contextLost = true;
    };

    const onContextRestored = () => {
      state.contextLost = false;
      initResources();
      state.lastTs = performance.now();
    };

    const onVisibilityChange = () => {
      state.pausedHidden = Boolean(document.hidden);
      if (!state.pausedHidden) {
        state.lastTs = performance.now();
        if (state.rafId === null) {
          state.rafId = requestAnimationFrame(frame);
        }
      }
    };

    canvas.addEventListener("pointerdown", onPointerDown);
    canvas.addEventListener("pointermove", onPointerMove);
    canvas.addEventListener("pointerup", endPointer);
    canvas.addEventListener("pointercancel", endPointer);
    canvas.addEventListener("pointerleave", onPointerLeave);
    canvas.addEventListener("webglcontextlost", onContextLost);
    canvas.addEventListener("webglcontextrestored", onContextRestored);
    document.addEventListener("visibilitychange", onVisibilityChange);
    if (parentBtn) {
      parentBtn.addEventListener("click", onParentClickCapture, true);
    }

    function draw() {
      if (state.contextLost || !prog || !locs) return;
      const dpr = Math.min(1.75, window.devicePixelRatio || 1);
      const cssW = canvas.clientWidth || 240;
      const cssH = canvas.clientHeight || 240;
      const pxW = Math.round(cssW * dpr);
      const pxH = Math.round(cssH * dpr);
      if (canvas.width !== pxW || canvas.height !== pxH) {
        canvas.width = pxW;
        canvas.height = pxH;
      }

      gl.viewport(0, 0, pxW, pxH);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.enable(gl.BLEND);
      gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

      const dyn = stateDynamics(state.stateKind);
      gl.useProgram(prog);
      gl.bindBuffer(gl.ARRAY_BUFFER, quad);
      gl.enableVertexAttribArray(locs.pos);
      gl.vertexAttribPointer(locs.pos, 2, gl.FLOAT, false, 0, 0);

      gl.uniform1f(locs.time, state.t);
      gl.uniform1f(locs.dark, state.theme === "dark" ? 1.0 : 0.0);
      gl.uniform1f(locs.voice, reduceMotion ? 0.0 : state.voiceLevel);
      gl.uniform1f(locs.pulse, reduceMotion ? 0.0 : state.tapPulse);
      gl.uniform1f(locs.cutaway, state.cutaway);
      gl.uniform1f(locs.waveAmp, reduceMotion ? 0.008 : dyn.wave);
      gl.uniform1f(locs.breathRate, dyn.breathRate);
      gl.uniform1f(locs.swirl, dyn.swirl);
      gl.uniform1f(locs.density, state.density);
      gl.uniform1f(locs.frag, reduceMotion ? 0.0 : state.frag);
      gl.uniform2f(locs.rot, state.rotX + state.hoverX, state.rotY + state.hoverY);
      gl.uniform4f(locs.weights, state.weights[0], state.weights[1], state.weights[2], state.weights[3]);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }

    function step(dt) {
      const dyn = stateDynamics(state.stateKind);
      const mul = reduceMotion ? 0.22 : dyn.speed;
      state.t += dt * mul;
      state.voiceLevel += (state.targetVoiceLevel - state.voiceLevel) * Math.min(1, dt * 9.0);
      state.cutaway += (state.targetCutaway - state.cutaway) * Math.min(1, dt * 4.8);
      state.hoverX += (state.targetHoverX - state.hoverX) * Math.min(1, dt * 6.0);
      state.hoverY += (state.targetHoverY - state.hoverY) * Math.min(1, dt * 6.0);
      state.tapPulse *= Math.pow(0.08, dt);

      // Clear rapidly toward empty pearl on empty days (DS-01.1: never leave lingering pigments on 0-data day)
      const densityRate = state.targetDensity <= 0.001 ? 10.0 : 4.5;
      state.density += (state.targetDensity - state.density) * Math.min(1, dt * densityRate);
      if (state.targetDensity <= 0.001 && state.density < 0.003) {
        state.density = 0.0;
      }
      state.frag += (state.targetFrag - state.frag) * Math.min(1, dt * 4.5);

      for (let i = 0; i < 4; i++) {
        state.weights[i] += (state.targetWeights[i] - state.weights[i]) * Math.min(1, dt * 5.0);
        if (state.targetWeights[i] <= 0.0001 && state.weights[i] < 0.001) {
          state.weights[i] = 0.0;
        }
      }

      if (!state.dragging) {
        state.rotY += state.velY;
        state.rotX = Math.max(-1.15, Math.min(1.15, state.rotX + state.velX));
        state.velX *= Math.pow(0.04, dt);
        state.velY *= Math.pow(0.04, dt);
      }
    }

    function frame(now) {
      if (state.pausedHidden) {
        state.rafId = null;
        return;
      }
      const dt = Math.min(0.05, Math.max(0.001, (now - state.lastTs) / 1000));
      state.lastTs = now;
      step(dt);
      draw();
      state.rafId = requestAnimationFrame(frame);
    }

    if (!state.pausedHidden) {
      state.rafId = requestAnimationFrame(frame);
    } else {
      draw();
    }

    return {
      engine: "webgl-silk-v5-territory",
      setCounts(counts, meta) {
        state.counts = {
          sensors: Math.max(0, Number(counts && counts.sensors ? counts.sensors : 0)),
          notes: Math.max(0, Number(counts && counts.notes ? counts.notes : 0)),
          context: Math.max(0, Number(counts && counts.context ? counts.context : 0)),
          signals: Math.max(0, Number(counts && counts.signals ? counts.signals : 0)),
        };
        const spec = computeSpectrumParams(state.counts, meta);
        state.targetWeights = spec.weights;
        state.targetDensity = spec.density;
        state.targetFrag = spec.fragmentation;
        if (reduceMotion) {
          state.weights = spec.weights.slice();
          state.density = spec.density;
          state.frag = spec.fragmentation;
          draw();
        }
      },
      getSpectrumState() {
        return {
          counts: { ...state.counts },
          weights: state.targetWeights.slice(),
          density: state.targetDensity,
          fragmentation: state.targetFrag,
        };
      },
      setState(kind) {
        state.stateKind = kind || "buffering";
      },
      setVoiceLevel(level) {
        const num = Number(level || 0);
        state.targetVoiceLevel = Math.max(0, Math.min(1, Number.isFinite(num) ? num : 0));
      },
      setCutaway(enabled) {
        state.targetCutaway = enabled ? 1.0 : 0.0;
        state.tapPulse = Math.max(state.tapPulse, 0.55);
      },
      toggleCutaway() {
        const next = state.targetCutaway < 0.5;
        state.targetCutaway = next ? 1.0 : 0.0;
        state.tapPulse = Math.max(state.tapPulse, 0.55);
        return next;
      },
      isCutaway() {
        return state.targetCutaway >= 0.5;
      },
      pulse() {
        state.tapPulse = 1.0;
      },
      setTheme(nextTheme) {
        state.theme = nextTheme === "dark" ? "dark" : "light";
      },
      destroy() {
        if (state.rafId !== null) cancelAnimationFrame(state.rafId);
        state.rafId = null;
        canvas.removeEventListener("pointerdown", onPointerDown);
        canvas.removeEventListener("pointermove", onPointerMove);
        canvas.removeEventListener("pointerup", endPointer);
        canvas.removeEventListener("pointercancel", endPointer);
        canvas.removeEventListener("pointerleave", onPointerLeave);
        canvas.removeEventListener("webglcontextlost", onContextLost);
        canvas.removeEventListener("webglcontextrestored", onContextRestored);
        document.removeEventListener("visibilitychange", onVisibilityChange);
        if (parentBtn) {
          parentBtn.removeEventListener("click", onParentClickCapture, true);
        }
      },
    };
  }

  /* ==================== GRACEFUL 2D CANVAS FALLBACK ==================== */

  function makeSoftSprite(rgb) {
    const size = 96;
    const half = size / 2;
    const c = document.createElement("canvas");
    c.width = size;
    c.height = size;
    const gctx = c.getContext("2d");
    const grad = gctx.createRadialGradient(half, half, 1, half, half, half);
    grad.addColorStop(0.0, `rgba(${rgb}, 0.62)`);
    grad.addColorStop(0.42, `rgba(${rgb}, 0.30)`);
    grad.addColorStop(0.75, `rgba(${rgb}, 0.08)`);
    grad.addColorStop(1.0, `rgba(${rgb}, 0.0)`);
    gctx.fillStyle = grad;
    gctx.fillRect(0, 0, size, size);
    return c;
  }

  function traceOrganicContour2D(ctx, cx, cy, baseR, t, waveAmp, pulseBoost) {
    const steps = 72;
    ctx.beginPath();
    for (let i = 0; i <= steps; i++) {
      const a = (i / steps) * Math.PI * 2;
      const w1 = Math.sin(a * 3 + t * 1.35) * waveAmp;
      const w2 = Math.cos(a * 5 - t * 1.05) * (waveAmp * 0.52);
      const w3 = Math.sin(a * 2 - t * 0.75) * (waveAmp * 0.45);
      const r = baseR * (1 + w1 + w2 + w3 + pulseBoost * 0.045);
      const x = cx + Math.cos(a) * r;
      const y = cy + Math.sin(a) * r;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.closePath();
  }

  function mountFallback2D(canvas) {
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;

    const reduceMotion = Boolean(
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
    let theme = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
    let softSprites = {};
    const rebuildSprites = () => {
      softSprites = {};
      Object.keys(PALETTES_2D).forEach((k) => {
        softSprites[k] = makeSoftSprite(PALETTES_2D[k][theme]);
      });
    };
    rebuildSprites();

    const state = {
      counts: { sensors: 0, notes: 0, context: 0, signals: 0 },
      weights: [0, 0, 0, 0],
      density: 0,
      fragmentation: 0,
      stateKind: "buffering",
      voiceLevel: 0,
      targetVoiceLevel: 0,
      cutaway: false,
      tapPulse: 0,
      t: 0,
      lastTs: performance.now(),
      rafId: null,
    };

    const kinds = ["sensors", "notes", "context", "signals"];
    const anchors2D = [
      [-0.28, -0.22],
      [0.28, -0.22],
      [-0.22, 0.28],
      [0.26, 0.24],
    ];

    function draw() {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const cssW = canvas.clientWidth || 240;
      const cssH = canvas.clientHeight || 240;
      const pxW = Math.round(cssW * dpr);
      const pxH = Math.round(cssH * dpr);
      if (canvas.width !== pxW || canvas.height !== pxH) {
        canvas.width = pxW;
        canvas.height = pxH;
      }

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, cssW, cssH);

      const dyn = stateDynamics(state.stateKind);
      const t = state.t;
      const cx = cssW / 2;
      const cy = cssH / 2;
      const breath = Math.sin(t * dyn.breathRate) * 0.03 + (reduceMotion ? 0 : state.voiceLevel * 0.07);
      const R = Math.min(cssW, cssH) * 0.405 * (1 + breath);

      ctx.save();
      traceOrganicContour2D(ctx, cx, cy, R, t, dyn.wave, state.tapPulse);
      ctx.clip();

      const bgGrad = ctx.createRadialGradient(cx - R * 0.28, cy - R * 0.34, R * 0.06, cx, cy, R * 1.08);
      if (theme === "dark") {
        bgGrad.addColorStop(0.0, "rgba(28, 50, 82, 0.92)");
        bgGrad.addColorStop(1.0, "rgba(10, 18, 34, 1.0)");
      } else {
        bgGrad.addColorStop(0.0, "rgba(253, 254, 255, 0.99)");
        bgGrad.addColorStop(1.0, "rgba(218, 234, 246, 0.96)");
      }
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, cssW, cssH);

      if (state.density > 0.01) {
        for (let kIdx = 0; kIdx < 4; kIdx++) {
          const w = state.weights[kIdx];
          if (w <= 0.001) continue;
          const k = kinds[kIdx];
          const [ax, ay] = anchors2D[kIdx];
          const rad = R * (0.30 + Math.pow(w, 0.5) * 0.95);
          const alpha = (theme === "dark" ? 0.84 : 0.68) * (0.28 + 0.72 * state.density) * Math.min(1.0, 0.45 + w * 1.2);
          ctx.globalAlpha = Math.max(0.08, Math.min(0.92, alpha));
          for (let j = 0; j < 2; j++) {
            const a1 = t * (0.40 + j * 0.14) + kIdx * 1.5 + j * 2.1;
            const a2 = t * (0.32 + j * 0.12) - kIdx * 1.1 + j * 1.7;
            const lx = cx + ax * R * (1.0 - w * 0.45) + Math.cos(a1) * R * 0.14;
            const ly = state.cutaway
              ? cy + (kIdx - 1.5) * R * 0.40
              : cy + ay * R * (1.0 - w * 0.45) + Math.sin(a2) * R * 0.14;
            ctx.drawImage(softSprites[k], lx - rad, ly - rad, rad * 2, rad * 2);
          }
        }
      }
      ctx.globalAlpha = 1.0;
      ctx.restore();

      traceOrganicContour2D(ctx, cx, cy, R, t, dyn.wave, state.tapPulse);
      if (state.density <= 0.01) {
        ctx.strokeStyle = theme === "dark" ? "rgba(148, 175, 212, 0.46)" : "rgba(124, 152, 188, 0.42)";
      } else {
        let domIdx = 0;
        for (let i = 1; i < 4; i++) {
          if (state.weights[i] > state.weights[domIdx]) domIdx = i;
        }
        const domRgb = PALETTES_2D[kinds[domIdx]][theme];
        ctx.strokeStyle = `rgba(${domRgb}, ${theme === "dark" ? 0.72 : 0.54})`;
      }
      ctx.lineWidth = 1.6;
      ctx.stroke();
    }

    function frame(now) {
      const dt = Math.min(0.05, Math.max(0.001, (now - state.lastTs) / 1000));
      state.lastTs = now;
      const dyn = stateDynamics(state.stateKind);
      state.t += dt * (reduceMotion ? 0.22 : dyn.speed);
      state.voiceLevel += (state.targetVoiceLevel - state.voiceLevel) * Math.min(1, dt * 9);
      state.tapPulse *= Math.pow(0.08, dt);
      draw();
      state.rafId = requestAnimationFrame(frame);
    }

    state.rafId = requestAnimationFrame(frame);

    return {
      engine: "canvas2d-fallback-v5",
      setCounts(counts, meta) {
        state.counts = {
          sensors: Math.max(0, Number(counts && counts.sensors ? counts.sensors : 0)),
          notes: Math.max(0, Number(counts && counts.notes ? counts.notes : 0)),
          context: Math.max(0, Number(counts && counts.context ? counts.context : 0)),
          signals: Math.max(0, Number(counts && counts.signals ? counts.signals : 0)),
        };
        const spec = computeSpectrumParams(state.counts, meta);
        state.weights = spec.weights;
        state.density = spec.density;
        state.fragmentation = spec.fragmentation;
      },
      getSpectrumState() {
        return {
          counts: { ...state.counts },
          weights: state.weights.slice(),
          density: state.density,
          fragmentation: state.fragmentation,
        };
      },
      setState(kind) { state.stateKind = kind || "buffering"; },
      setVoiceLevel(level) {
        const num = Number(level || 0);
        state.targetVoiceLevel = Math.max(0, Math.min(1, Number.isFinite(num) ? num : 0));
      },
      setCutaway(enabled) { state.cutaway = Boolean(enabled); },
      toggleCutaway() {
        state.cutaway = !state.cutaway;
        return state.cutaway;
      },
      isCutaway() { return state.cutaway; },
      pulse() { state.tapPulse = 1.0; },
      setTheme(nextTheme) {
        const normalized = nextTheme === "dark" ? "dark" : "light";
        if (normalized !== theme) {
          theme = normalized;
          rebuildSprites();
        }
      },
      destroy() {
        if (state.rafId !== null) cancelAnimationFrame(state.rafId);
      },
    };
  }

  function mount(canvas) {
    if (!canvas) return null;
    return mountWebGLSilk(canvas) || mountFallback2D(canvas);
  }

  window.YamirLivingSphere = { mount, computeSpectrumParams };
})();
