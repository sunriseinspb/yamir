(() => {
  "use strict";

  const PALETTES = {
    pearl: { light: "125, 148, 178", dark: "148, 175, 212" },
    sensors: { light: "2, 132, 199", dark: "34, 211, 238" },
    notes: { light: "124, 58, 237", dark: "167, 139, 250" },
    context: { light: "5, 150, 105", dark: "52, 211, 153" },
    signals: { light: "217, 119, 6", dark: "251, 191, 36" },
  };

  function makeGlowSprite(rgb) {
    const c = document.createElement("canvas");
    c.width = 48;
    c.height = 48;
    const gctx = c.getContext("2d");
    const grad = gctx.createRadialGradient(24, 24, 1, 24, 24, 24);
    grad.addColorStop(0.0, `rgba(255, 255, 255, 0.92)`);
    grad.addColorStop(0.18, `rgba(${rgb}, 0.92)`);
    grad.addColorStop(0.48, `rgba(${rgb}, 0.36)`);
    grad.addColorStop(1.0, `rgba(${rgb}, 0.0)`);
    gctx.fillStyle = grad;
    gctx.fillRect(0, 0, 48, 48);
    return c;
  }

  function randomPointInSphere() {
    const u = Math.random();
    const v = Math.random();
    const theta = u * 2.0 * Math.PI;
    const phi = Math.acos(2.0 * v - 1.0);
    const r = Math.cbrt(Math.random()) * 0.86;
    const sinPhi = Math.sin(phi);
    return {
      x: r * sinPhi * Math.cos(theta),
      y: r * sinPhi * Math.sin(theta),
      z: r * Math.cos(phi),
    };
  }

  function createParticle(kind, index) {
    const p = randomPointInSphere();
    return {
      x: p.x,
      y: p.y,
      z: p.z,
      vx: 0,
      vy: 0,
      vz: 0,
      kind,
      size: 0.75 + Math.random() * 0.95,
      phase: (index * 0.6180339887) * Math.PI * 2 + Math.random() * 1.5,
      orbitSpeed: 0.55 + Math.random() * 0.7,
      alpha: 0.01,
    };
  }

  function mount(canvas) {
    if (!canvas) return null;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;

    const reduceMotion = Boolean(
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );

    let theme = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
    let sprites = {};
    const rebuildSprites = () => {
      sprites = {};
      Object.keys(PALETTES).forEach((k) => {
        sprites[k] = makeGlowSprite(PALETTES[k][theme]);
      });
    };
    rebuildSprites();

    const state = {
      counts: { sensors: 1, notes: 0, context: 0, signals: 0 },
      stateKind: "buffering",
      breathAmp: 0, // -0.1..+0.12 modulation during guided breath
      tiltX: 0,
      tiltY: 0,
      targetTiltX: 0,
      targetTiltY: 0,
      t: 0,
      lastTs: performance.now(),
      particles: [],
      rafId: null,
    };

    for (let i = 0; i < 96; i++) {
      state.particles.push(createParticle("pearl", i));
    }

    canvas.addEventListener("pointermove", (evt) => {
      const rect = canvas.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const nx = ((evt.clientX - rect.left) / rect.width) * 2 - 1;
      const ny = ((evt.clientY - rect.top) / rect.height) * 2 - 1;
      state.targetTiltY = nx * 0.35;
      state.targetTiltX = -ny * 0.35;
    });
    canvas.addEventListener("pointerleave", () => {
      state.targetTiltX = 0;
      state.targetTiltY = 0;
    });

    function rebalanceParticles() {
      const c = state.counts;
      const totalData =
        Math.max(0, c.sensors) +
        Math.max(0, c.notes) +
        Math.max(0, c.context) +
        Math.max(0, c.signals);

      const targetCount = Math.min(400, Math.max(96, Math.round(96 + Math.sqrt(totalData) * 24)));

      while (state.particles.length < targetCount) {
        state.particles.push(createParticle("pearl", state.particles.length));
      }
      if (state.particles.length > targetCount) {
        state.particles.length = targetCount;
      }

      if (totalData <= 0) {
        state.particles.forEach((p, idx) => {
          p.kind = idx % 5 === 0 ? "sensors" : "pearl";
        });
        return;
      }

      // Reserve ~16% atmospheric pearl base so the cloud always preserves soft glow
      const coloredBudget = Math.max(20, Math.round(targetCount * 0.84));
      const kinds = ["sensors", "notes", "context", "signals"];
      const quotas = {};
      let assigned = 0;
      kinds.forEach((k) => {
        const val = Math.max(0, c[k] || 0);
        const q = val > 0 ? Math.max(3, Math.round((val / totalData) * coloredBudget)) : 0;
        quotas[k] = q;
        assigned += q;
      });

      let idx = 0;
      kinds.forEach((k) => {
        const q = quotas[k];
        for (let j = 0; j < q && idx < state.particles.length; j++, idx++) {
          state.particles[idx].kind = k;
        }
      });
      while (idx < state.particles.length) {
        state.particles[idx].kind = "pearl";
        idx++;
      }
    }

    function stateDynamics(kind) {
      switch (kind) {
        case "overload":
          return { speed: 0.55, swirl: 0.72, jitter: 0.14 };
        case "focus":
          return { speed: 0.34, swirl: 0.52, jitter: 0.05 };
        case "dmn_rest":
          return { speed: 0.20, swirl: 0.34, jitter: 0.03 };
        case "fatigue":
          return { speed: 0.16, swirl: 0.26, jitter: 0.02 };
        default:
          return { speed: 0.26, swirl: 0.42, jitter: 0.04 };
      }
    }

    function step(dt) {
      const dyn = stateDynamics(state.stateKind);
      const speed = reduceMotion ? 0.06 : dyn.speed;
      state.t += dt * speed;
      state.tiltX += (state.targetTiltX - state.tiltX) * Math.min(1, dt * 6);
      state.tiltY += (state.targetTiltY - state.tiltY) * Math.min(1, dt * 6);

      const t = state.t;
      const breathScale = 1.0 + state.breathAmp;

      for (let i = 0; i < state.particles.length; i++) {
        const p = state.particles[i];
        p.alpha = Math.min(1.0, p.alpha + dt * 1.4);

        // Smooth organic 3D curl-like flow field keeping particles weaving together inside contour
        const ph = p.phase;
        const ax = Math.sin(p.y * 3.1 + t * 0.9 * p.orbitSpeed + ph) * dyn.swirl;
        const ay = Math.cos(p.z * 2.9 - t * 0.8 * p.orbitSpeed + ph * 0.7) * dyn.swirl;
        const az = Math.sin(p.x * 3.0 + t * 0.85 * p.orbitSpeed - ph * 0.5) * dyn.swirl;

        // Global subtle orbital drift around Y/X axis
        const spinX = -p.z * 0.42 * dyn.swirl + ax * 0.28;
        const spinY = ay * 0.34 + Math.cos(t * 0.5 + ph) * dyn.jitter * 0.25;
        const spinZ = p.x * 0.42 * dyn.swirl + az * 0.28;

        const damp = Math.pow(0.88, dt * 60);
        p.vx = p.vx * damp + spinX * dt * 0.35;
        p.vy = p.vy * damp + spinY * dt * 0.35;
        p.vz = p.vz * damp + spinZ * dt * 0.35;

        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.z += p.vz * dt;

        // Soft spherical boundary confinement
        const maxR = 0.88 * breathScale;
        const dist = Math.hypot(p.x, p.y, p.z);
        if (dist > maxR && dist > 1e-6) {
          const pull = (dist - maxR) * 0.35;
          p.x -= (p.x / dist) * pull;
          p.y -= (p.y / dist) * pull;
          p.z -= (p.z / dist) * pull;
        } else if (dist < 0.14 && dist > 1e-6) {
          p.x += (p.x / dist) * 0.002;
          p.y += (p.y / dist) * 0.002;
        }
      }
    }

    function draw() {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const cssW = canvas.clientWidth || 220;
      const cssH = canvas.clientHeight || 220;
      const pxW = Math.round(cssW * dpr);
      const pxH = Math.round(cssH * dpr);
      if (canvas.width !== pxW || canvas.height !== pxH) {
        canvas.width = pxW;
        canvas.height = pxH;
      }

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, cssW, cssH);

      const cx = cssW / 2;
      const cy = cssH / 2;
      const R = Math.min(cssW, cssH) * 0.455 * (1.0 + state.breathAmp * 0.25);

      // Sphere atmospheric backdrop
      ctx.save();
      ctx.beginPath();
      ctx.arc(cx, cy, R, 0, Math.PI * 2);
      ctx.clip();

      const bgGrad = ctx.createRadialGradient(
        cx - R * 0.28,
        cy - R * 0.32,
        R * 0.08,
        cx,
        cy,
        R
      );
      if (theme === "dark") {
        bgGrad.addColorStop(0, "rgba(30, 48, 82, 0.72)");
        bgGrad.addColorStop(0.65, "rgba(13, 21, 38, 0.92)");
        bgGrad.addColorStop(1, "rgba(7, 12, 24, 0.98)");
      } else {
        bgGrad.addColorStop(0, "rgba(255, 255, 255, 0.96)");
        bgGrad.addColorStop(0.65, "rgba(232, 242, 250, 0.92)");
        bgGrad.addColorStop(1, "rgba(212, 228, 242, 0.96)");
      }
      ctx.fillStyle = bgGrad;
      ctx.fillRect(cx - R, cy - R, R * 2, R * 2);

      // Project & depth-sort particles
      const cosY = Math.cos(state.tiltY + state.t * 0.04);
      const sinY = Math.sin(state.tiltY + state.t * 0.04);
      const cosX = Math.cos(state.tiltX);
      const sinX = Math.sin(state.tiltX);

      const projected = new Array(state.particles.length);
      for (let i = 0; i < state.particles.length; i++) {
        const p = state.particles[i];
        const x1 = p.x * cosY - p.z * sinY;
        const z1 = p.x * sinY + p.z * cosY;
        const y2 = p.y * cosX - z1 * sinX;
        const z2 = p.y * sinX + z1 * cosX;
        const persp = 2.6 / (2.6 - z2 * 0.65);
        projected[i] = {
          sx: cx + x1 * R * persp * 0.88,
          sy: cy + y2 * R * persp * 0.88,
          z: z2,
          persp,
          p,
        };
      }
      projected.sort((a, b) => a.z - b.z);

      // Subtle cohesive filaments inside each color cloud (sampled stride for 60fps smoothness)
      ctx.lineWidth = 0.8;
      const maxDistSq = (R * 0.24) * (R * 0.24);
      const n = projected.length;
      for (let i = 0; i < n; i += 2) {
        const a = projected[i];
        if (a.z < -0.25) continue;
        for (let j = i + 2; j < Math.min(n, i + 28); j += 2) {
          const b = projected[j];
          if (a.p.kind !== b.p.kind) continue;
          const dx = a.sx - b.sx;
          const dy = a.sy - b.sy;
          const d2 = dx * dx + dy * dy;
          if (d2 < maxDistSq) {
            const fade = (1 - d2 / maxDistSq) * 0.16;
            const rgb = (PALETTES[a.p.kind] || PALETTES.pearl)[theme];
            ctx.strokeStyle = `rgba(${rgb}, ${fade.toFixed(3)})`;
            ctx.beginPath();
            ctx.moveTo(a.sx, a.sy);
            ctx.lineTo(b.sx, b.sy);
            ctx.stroke();
          }
        }
      }

      // Draw luminous particles
      if (theme === "dark") {
        ctx.globalCompositeOperation = "lighter";
      }
      for (let i = 0; i < n; i++) {
        const item = projected[i];
        const depthFade = Math.max(0.22, Math.min(1.0, (item.z + 1.15) * 0.55));
        const pulse = 0.88 + 0.12 * Math.sin(state.t * 2.1 + item.p.phase);
        const radius = (5.2 * item.p.size * item.persp * pulse) * (cssW / 220);
        const spr = sprites[item.p.kind] || sprites.pearl;
        ctx.globalAlpha = Math.min(0.95, item.p.alpha * depthFade * (theme === "dark" ? 0.85 : 0.78));
        ctx.drawImage(spr, item.sx - radius, item.sy - radius, radius * 2, radius * 2);
      }
      ctx.globalAlpha = 1.0;
      ctx.globalCompositeOperation = "source-over";

      // Soft inner pearl rim reflection
      const rim = ctx.createRadialGradient(
        cx - R * 0.35,
        cy - R * 0.38,
        R * 0.02,
        cx,
        cy,
        R
      );
      rim.addColorStop(0, theme === "dark" ? "rgba(255,255,255,0.12)" : "rgba(255,255,255,0.45)");
      rim.addColorStop(0.38, "rgba(255,255,255,0)");
      rim.addColorStop(0.86, "rgba(255,255,255,0)");
      rim.addColorStop(1, theme === "dark" ? "rgba(34,211,238,0.18)" : "rgba(2,132,199,0.14)");
      ctx.fillStyle = rim;
      ctx.fillRect(cx - R, cy - R, R * 2, R * 2);
      ctx.restore();

      // Clean outer sphere contour ring
      ctx.beginPath();
      ctx.arc(cx, cy, R, 0, Math.PI * 2);
      ctx.lineWidth = 1.25;
      ctx.strokeStyle =
        theme === "dark" ? "rgba(56, 189, 248, 0.32)" : "rgba(2, 132, 199, 0.24)";
      ctx.stroke();
    }

    function frame(now) {
      const dt = Math.min(0.05, Math.max(0.001, (now - state.lastTs) / 1000));
      state.lastTs = now;
      step(dt);
      draw();
      state.rafId = requestAnimationFrame(frame);
    }

    rebalanceParticles();
    state.rafId = requestAnimationFrame(frame);

    return {
      setCounts(counts) {
        state.counts = {
          sensors: Number(counts?.sensors || 0),
          notes: Number(counts?.notes || 0),
          context: Number(counts?.context || 0),
          signals: Number(counts?.signals || 0),
        };
        rebalanceParticles();
      },
      setState(kind) {
        state.stateKind = kind || "buffering";
      },
      setBreathAmp(val) {
        state.breathAmp = Math.max(-0.12, Math.min(0.14, Number(val || 0)));
      },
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

  window.YamirLivingSphere = { mount };
})();
