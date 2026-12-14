// The landing page's grid. At rest it is the straight 32px grid; moving the pointer over it
// sends ripples through the lines and briefly shows 0s and 1s in their wake.
// Owns one canvas and its pointer and motion handling. It knows nothing about Arena data.
const timeStep = 1000 / 120;
const waveSpeed = 248;
const wakeDuration = 2700;

function smoothstep(start, end, value) {
  const t = Math.max(0, Math.min(1, (value - start) / (end - start)));
  return t * t * (3 - 2 * t);
}

class WaveField {
  constructor(width, height, time) {
    this.spacing = Math.max(5, width / 330, height / 170);
    this.pad = 12;
    this.cols = Math.ceil(width / this.spacing) + 2 * this.pad + 1;
    this.rows = Math.ceil(height / this.spacing) + 2 * this.pad + 1;
    const size = this.cols * this.rows;
    this.front = new Float32Array(size);
    this.back = new Float32Array(size);
    this.next = new Float32Array(size);
    this.reveal = new Float32Array(size);
    this.damping = new Float32Array(size);
    this.now = time - timeStep;
    this.impulses = [];
    this.courantSquared = (waveSpeed * timeStep / 1000 / this.spacing) ** 2;

    // Damping increases beyond the visible grid to absorb outgoing waves.
    for (let y = 1; y < this.rows - 1; y++) {
      for (let x = 1; x < this.cols - 1; x++) {
        const edge = Math.min(x, y, this.cols - 1 - x, this.rows - 1 - y);
        this.damping[y * this.cols + x] = .005 + .061 * (1 - smoothstep(0, this.pad, edge));
      }
    }
  }

  excite({ x, y, strength }) {
    const centerX = x / this.spacing + this.pad;
    const centerY = y / this.spacing + this.pad;
    const radius = 10;
    for (let iy = Math.max(1, Math.floor(centerY - radius)); iy < Math.min(this.rows - 1, centerY + radius); iy++) {
      for (let ix = Math.max(1, Math.floor(centerX - radius)); ix < Math.min(this.cols - 1, centerX + radius); ix++) {
        const r2 = ((ix - centerX) ** 2 + (iy - centerY) ** 2) / 10;
        if (r2 < 10) this.back[iy * this.cols + ix] -= strength * (1 - r2 * .5) * Math.exp(-r2 * .5);
      }
    }
  }

  advance(time) {
    this.now = Math.max(this.now, time - 100);
    let consumed = 0;
    // Centered damped wave equation. The Courant number is below 1/sqrt(2).
    while (this.now + timeStep <= time + .001) {
      const nextTime = this.now + timeStep;
      while (consumed < this.impulses.length && this.impulses[consumed].time <= nextTime) {
        this.excite(this.impulses[consumed++]);
      }
      const { cols, rows, front, back, next, damping, reveal, courantSquared } = this;
      for (let y = 1; y < rows - 1; y++) {
        const end = (y + 1) * cols - 1;
        for (let i = y * cols + 1; i < end; i++) {
          const height = front[i];
          const laplacian = front[i - 1] + front[i + 1] + front[i - cols] + front[i + cols] - 4 * height;
          const decay = damping[i];
          next[i] = (2 * height - (1 - decay) * back[i] + courantSquared * laplacian) / (1 + decay);
          reveal[i] = Math.max(reveal[i] * .978, Math.abs(next[i]) * .67);
        }
      }
      this.back = front;
      this.front = next;
      this.next = back;
      this.now = nextTime;
    }
    if (consumed) this.impulses.splice(0, consumed);
  }

  sample(buffer, x, y) {
    const sx = Math.max(1, Math.min(this.cols - 2, x / this.spacing + this.pad));
    const sy = Math.max(1, Math.min(this.rows - 2, y / this.spacing + this.pad));
    const ix = Math.floor(sx);
    const iy = Math.floor(sy);
    const i = iy * this.cols + ix;
    const tx = sx - ix;
    const ty = sy - iy;
    return (1 - ty) * ((1 - tx) * buffer[i] + tx * buffer[i + 1]) +
      ty * ((1 - tx) * buffer[i + this.cols] + tx * buffer[i + this.cols + 1]);
  }
}

const gridStep = 32;

// Straight lines every 32px, cut into short segments so that a ripple can bend them.
function createGrid(width, height) {
  const lines = [];
  function addLine(x1, y1, x2, y2) {
    const segments = Math.max(1, Math.ceil(Math.hypot(x2 - x1, y2 - y1) / 5));
    const vertices = new Float64Array((segments + 1) * 4);
    const points = new Float64Array((segments + 1) * 2);
    for (let segment = 0; segment <= segments; segment++) {
      const p = segment / segments;
      const u = x1 + (x2 - x1) * p;
      const v = y1 + (y2 - y1) * p;
      // How far a ripple may move this point: more to the right, and never out of the frame.
      // Kept well under one cell (32px): against straight lines a small bend already reads clearly.
      const amount = 20 * (.39 + .61 * smoothstep(width * .25, width * .57, u));
      const i = segment * 4;
      vertices[i] = u;
      vertices[i + 1] = v;
      vertices[i + 2] = Math.max(0, Math.min(amount, Math.min(u, width - u) - 2));
      vertices[i + 3] = Math.max(0, Math.min(amount, Math.min(v, height - v) - 2));
    }
    lines.push({ vertices, points });
  }
  for (let x = .5; x < width; x += gridStep) addLine(x, 0, x, height);
  for (let y = .5; y < height; y += gridStep) addLine(0, y, width, y);
  return lines;
}

export function initLandingRipple(canvas) {
  const hero = canvas?.closest(".landing-hero");
  const splash = hero?.closest("[data-view]");
  const ctx = splash && canvas.getContext("2d");
  if (!ctx) return;

  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const listeners = new AbortController();
  let surface;
  let field;
  let lastImpulse;
  let activeUntil = 0;
  let frame = 0;
  let themeChanged = true;

  function resetWake() {
    field = undefined;
    lastImpulse = undefined;
    activeUntil = 0;
  }

  function visible() {
    return !document.hidden && !splash.hidden && !canvas.hidden &&
      canvas.clientWidth > 0 && canvas.clientHeight > 0 && getComputedStyle(canvas).visibility === "visible";
  }

  function updateSurface() {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const scale = Math.min(2, window.devicePixelRatio || 1);
    if (!surface || width !== surface.width || height !== surface.height || scale !== surface.scale) {
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(height * scale);
      ctx.setTransform(canvas.width / width, 0, 0, canvas.height / height, 0, 0);
      surface = { width, height, scale, grid: createGrid(width, height) };
      resetWake();
      themeChanged = true;
    }
    if (themeChanged) {
      const styles = getComputedStyle(canvas);
      const accent = styles.color;
      const line = styles.getPropertyValue("--border").trim();
      // The still grid's fade: nothing on the left, the border colour at the right edge.
      const gradient = ctx.createLinearGradient(0, 0, width, 0);
      gradient.addColorStop(0, `color-mix(in srgb, ${line} 0%, transparent)`);
      gradient.addColorStop(.42, `color-mix(in srgb, ${line} 0%, transparent)`);
      gradient.addColorStop(1, line);
      surface.gradient = gradient;
      surface.accent = accent;
      surface.font = `12px ${styles.getPropertyValue("--mono").trim() || "monospace"}`;
      themeChanged = false;
    }
  }

  function drawDigits(strength) {
    const { width, height, accent, font } = surface;
    ctx.font = font;
    ctx.textBaseline = "middle";
    ctx.fillStyle = accent;

    const minX = 8;
    const maxX = width - 8;
    const minY = 10;
    const maxY = height - 10;

    for (let x = 14; x < width; x += 19) {
      if (x < minX || x > maxX) continue;
      const emphasis = .24 + .76 * smoothstep(width * .25, width * .57, x);
      for (let y = 16; y < height; y += 21) {
        if (y < minY || y > maxY) continue;
        const wake = field.sample(field.reveal, x, y);
        const visibility = smoothstep(.012, .47, wake) * emphasis * strength;
        if (visibility < .018) continue;
        const hash = Math.imul(x + 97, 0x45d9f3b) ^ Math.imul(y + 41, 0x119de1f3);
        ctx.globalAlpha = .86 * visibility;
        ctx.fillText((hash >>> 15) & 1 ? "1" : "0", x, y);
      }
    }
    ctx.globalAlpha = 1;
  }

  function deformLines(lines, strength) {
    for (const { vertices, points } of lines) {
      for (let i = 0; i < vertices.length; i += 4) {
        const u = vertices[i];
        const v = vertices[i + 1];
        let x = u;
        let y = v;
        if (field) {
          const { front } = field;
          const dx = field.sample(front, u + 5, v) - field.sample(front, u - 5, v);
          const dy = field.sample(front, u, v + 5) - field.sample(front, u, v - 5);
          x += Math.tanh(dx) * vertices[i + 2] * strength;
          y += Math.tanh(dy) * vertices[i + 3] * strength;
        }
        points[i / 2] = x;
        points[i / 2 + 1] = y;
      }
    }
  }

  function drawLines(lines, lineWidth) {
    ctx.lineWidth = lineWidth;
    ctx.beginPath();
    for (const { points } of lines) {
      ctx.moveTo(points[0], points[1]);
      for (let i = 2; i < points.length; i += 2) ctx.lineTo(points[i], points[i + 1]);
    }
    ctx.stroke();
  }

  function paint(time) {
    frame = 0;
    if (!visible()) {
      resetWake();
      return;
    }
    updateSurface();
    if (reducedMotion.matches || time >= activeUntil) resetWake();
    const strength = smoothstep(0, 450, activeUntil - time);
    ctx.clearRect(0, 0, surface.width, surface.height);
    if (field) field.advance(time);
    deformLines(surface.grid, strength);
    if (field) drawDigits(strength);
    ctx.strokeStyle = surface.gradient;
    drawLines(surface.grid, 1);
    if (field) schedule();
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(paint);
  }

  function onPointerMove(event) {
    if (event.pointerType === "touch" || !event.isPrimary || reducedMotion.matches || !visible()) return;
    updateSurface();
    const bounds = canvas.getBoundingClientRect();
    const x = event.clientX - bounds.left;
    const y = event.clientY - bounds.top;
    if (x < 0 || y < 0 || x > bounds.width || y > bounds.height) return;
    const time = performance.now();
    field ??= new WaveField(surface.width, surface.height, time);

    if (!lastImpulse || event.pointerId !== lastImpulse.id || time - lastImpulse.time > 250) {
      field.impulses.push({ x, y, strength: .41, time });
    } else {
      const dx = x - lastImpulse.x;
      const dy = y - lastImpulse.y;
      const distance = Math.hypot(dx, dy);
      if (distance < 12) return;
      const speed = distance / Math.max(10, time - lastImpulse.time);
      const count = Math.min(12, Math.ceil(distance / 18));
      const strength = (.25 + .46 * smoothstep(.03, .5, speed)) / Math.sqrt(count);
      for (let i = 1; i <= count; i++) {
        const fraction = i / count;
        field.impulses.push({ x: lastImpulse.x + dx * fraction, y: lastImpulse.y + dy * fraction, strength, time });
      }
    }
    lastImpulse = { x, y, time, id: event.pointerId };
    activeUntil = time + wakeDuration;
    schedule();
  }

  const pointerOptions = { passive: true, signal: listeners.signal };
  const clearPointer = () => { lastImpulse = undefined; };
  hero.addEventListener("pointermove", onPointerMove, pointerOptions);
  hero.addEventListener("pointerleave", clearPointer, pointerOptions);
  hero.addEventListener("pointercancel", clearPointer, pointerOptions);
  window.addEventListener("resize", schedule, { signal: listeners.signal });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) resetWake();
    else schedule();
  }, { signal: listeners.signal });
  reducedMotion.addEventListener("change", schedule, { signal: listeners.signal });

  const resize = new ResizeObserver(schedule);
  resize.observe(canvas);
  const changes = new MutationObserver(() => {
    themeChanged = true;
    schedule();
  });
  changes.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  for (const element of [splash, hero, canvas]) {
    changes.observe(element, { attributes: true, attributeFilter: ["hidden", "class", "style"] });
  }
  schedule();

  return () => {
    listeners.abort();
    resize.disconnect();
    changes.disconnect();
    cancelAnimationFrame(frame);
  };
}
