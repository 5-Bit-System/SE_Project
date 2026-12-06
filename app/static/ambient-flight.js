/* Decorative animation only. The scene reads no academic or account data. */
(() => {
  'use strict';
  const background = document.querySelector('.ambient-background');
  const canvas = background.querySelector('.ambient-constellation');
  const context = canvas.getContext('2d');
  const celebration = background.querySelector('.ambient-celebration');
  const milestoneNotice = document.getElementById('gpa-milestone-notice');
  const figures = [...background.querySelectorAll('.ambient-icon, .ambient-flyer')].map(node => ({node, x: 0, y: 0}));
  const root = document.documentElement;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const finePointer = matchMedia('(hover: hover) and (pointer: fine)');
  const svgNamespace = 'http://www.w3.org/2000/svg';
  const points = Array.from({length: 44}, (_, index) => ({
    x: (index * .61803398875 + .03) % 1,
    y: (index * .41421356237 + .11) % 1,
    phase: index * 2.39,
    radius: index % 4 === 0 ? 2 : 1.25,
  }));
  let width, height, pointer;
  let frame = 0, lastTime = 0, elapsed = 0;
  let burstTimer = 0, noticeTimer = 0, spedUp = [];

  function sizeCanvas() {
    width = background.clientWidth;
    height = background.clientHeight;
    if (!context) return;
    const ratio = Math.min(devicePixelRatio, 1.5);
    canvas.width = Math.ceil(width * ratio);
    canvas.height = Math.ceil(height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    if (reduced.matches) drawConstellation();
  }

  function drawConstellation() {
    if (!context) return;
    const ai = ['tab-recommend', 'tab-lookup'].includes(root.dataset.view);
    const compact = width <= 700;
    const count = compact ? (ai ? 24 : 15) : (ai ? 44 : 27);
    const reach = compact ? 78 : ai ? 150 : 121;
    const radius = compact ? 19 : 39;
    const ink = root.dataset.theme === 'dark' ? ['#aa9af4', '#74dfdc'] : ['#6659cc', '#258c91'];
    const positions = points.slice(0, count).map(point => ({
      x: point.x * width + Math.sin(elapsed / 3400 + point.phase) * radius,
      y: point.y * height + Math.cos(elapsed / 5100 + point.phase * 1.2) * radius,
    }));
    context.clearRect(0, 0, width, height);
    context.lineWidth = .7;
    positions.forEach((point, index) => {
      const color = ink[index % ink.length];
      context.strokeStyle = color;
      for (let next = index + 1; next < positions.length; next++) {
        const neighbor = positions[next];
        const distance = Math.hypot(point.x - neighbor.x, point.y - neighbor.y);
        if (distance >= reach) continue;
        context.globalAlpha = (1 - distance / reach) * (ai ? .31 : .21);
        context.beginPath();
        context.moveTo(point.x, point.y);
        context.lineTo(neighbor.x, neighbor.y);
        context.stroke();
      }
      context.globalAlpha = ai ? .29 : .20;
      context.fillStyle = color;
      context.beginPath();
      context.arc(point.x, point.y, points[index].radius, 0, 2 * Math.PI);
      context.fill();
    });
    context.globalAlpha = 1;
  }

  function moveFigures() {
    if (!pointer && figures.every(figure => !figure.x && !figure.y)) return;
    // Measure first so writing one figure's offset does not force layout for the next.
    const offsets = figures.map(figure => {
      if (!pointer) return [0, 0];
      const box = figure.node.getBoundingClientRect();
      if (!box.width || box.right < 0 || box.bottom < 0 || box.left > width || box.top > height) return [0, 0];
      const x = box.left + box.width / 2 - figure.x - pointer.x;
      const y = box.top + box.height / 2 - figure.y - pointer.y;
      const distance = Math.hypot(x, y);
      const strength = Math.max(0, 1 - distance / 150) * 23 / Math.max(1, distance);
      return [x * strength, y * strength];
    });
    figures.forEach((figure, index) => {
      const [x, y] = offsets[index];
      const smooth = (start, end) => Math.abs(end - start) < .2 ? end : start + (end - start) * .28;
      const nextX = smooth(figure.x, x), nextY = smooth(figure.y, y);
      if (nextX === figure.x && nextY === figure.y) return;
      figure.x = nextX;
      figure.y = nextY;
      figure.node.style.setProperty('--repel-x', `${nextX.toFixed(2)}px`);
      figure.node.style.setProperty('--repel-y', `${nextY.toFixed(2)}px`);
    });
  }

  function tick(now) {
    if (now - lastTime >= 31) {
      if (lastTime) elapsed += Math.min(64, now - lastTime) * (burstTimer ? 1.7 : 1);
      lastTime = now;
      drawConstellation();
      moveFigures();
    }
    frame = requestAnimationFrame(tick);
  }

  function resetPointer() {
    pointer = undefined;
    background.style.removeProperty('--dust-x');
    background.style.removeProperty('--dust-y');
  }
  function updateMotion() {
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    lastTime = 0;
    if (!reduced.matches && !document.hidden) {
      frame = requestAnimationFrame(tick);
      return;
    }
    resetPointer();
    for (const figure of figures) {
      figure.x = figure.y = 0;
      figure.node.style.removeProperty('--repel-x');
      figure.node.style.removeProperty('--repel-y');
    }
    finishBurst();
    if (document.hidden) clearNotice();
    if (!document.hidden) drawConstellation();
  }

  function finishBurst() {
    if (!burstTimer) return;
    clearTimeout(burstTimer);
    burstTimer = 0;
    celebration.replaceChildren();
    delete background.dataset.celebrating;
    for (const animation of spedUp) animation.updatePlaybackRate(1);
    spedUp = [];
  }
  function clearNotice() {
    clearTimeout(noticeTimer);
    milestoneNotice.hidden = true;
  }
  function stopCelebration() {
    finishBurst();
    clearNotice();
  }
  function celebrate({band, source}) {
    if (document.hidden || root.dataset.view !== 'tab-gpa') return;
    if (band !== 'good' && band !== 'excellent') return;
    finishBurst();
    clearNotice();
    const en = root.lang === 'en';
    const excellent = band === 'excellent';
    milestoneNotice.dataset.band = band;
    milestoneNotice.hidden = false;
    milestoneNotice.querySelector('strong').textContent = excellent
      ? (en ? 'Excellent milestone · 3.60' : 'Chạm mốc Xuất sắc · 3,60')
      : (en ? 'Very good milestone · 3.20' : 'Chạm mốc Giỏi · 3,20');
    milestoneNotice.querySelector('.gpa-milestone-copy span').textContent = source === 'pinned'
      ? (en ? 'Based on your pinned grades' : 'Theo điểm giả định đã ghim')
      : (en ? 'Based on the GPA you entered' : 'Theo GPA bạn vừa nhập');
    noticeTimer = setTimeout(clearNotice, 4400);
    if (reduced.matches) return;
    milestoneNotice.getAnimations({subtree: true}).forEach(animation => { animation.currentTime = 0; });
    background.dataset.celebrating = band;
    spedUp = figures.flatMap(({node}) => node.getAnimations()).filter(animation => animation.updatePlaybackRate);
    spedUp.forEach(animation => animation.updatePlaybackRate(1.7));
    const fragment = document.createDocumentFragment();
    const count = width <= 700 ? 10 : 20;
    for (let index = 0; index < count; index++) {
      const cap = index % 6 === 0;
      const angle = index * 2.39;
      const distance = 36 + (index % 7) * 17;
      const spark = document.createElementNS(svgNamespace, 'svg');
      spark.setAttribute('class', 'ambient-firework');
      spark.setAttribute('viewBox', '0 0 24 24');
      spark.setAttribute('focusable', 'false');
      const icon = document.createElementNS(svgNamespace, 'use');
      icon.setAttribute('href', cap ? '#ambient-cap' : '#ambient-spark');
      spark.append(icon);
      spark.style.left = index % 2 ? '91%' : '8%';
      spark.style.top = index % 2 ? '39%' : '73%';
      spark.style.setProperty('--spark-ink', index % 3 === 0 ? '#d39a24' : '#a467ed');
      spark.style.setProperty('--spark-size', cap ? '51px' : `${18 + (index % 4) * 7}px`);
      spark.style.setProperty('--spark-x', `${Math.cos(angle) * distance}px`);
      spark.style.setProperty('--spark-y', `${Math.sin(angle) * distance - 58}px`);
      spark.style.setProperty('--spark-turn', `${index % 2 ? 55 : -45}deg`);
      spark.style.setProperty('--spark-delay', `${index * 14}ms`);
      fragment.append(spark);
    }
    celebration.append(fragment);
    burstTimer = setTimeout(finishBurst, 1700);
  }

  document.addEventListener('pointermove', event => {
    if (reduced.matches || !finePointer.matches || event.pointerType !== 'mouse') return;
    pointer = {x: event.clientX, y: event.clientY};
    background.style.setProperty('--dust-x', `${(pointer.x / width - .5) * 10}px`);
    background.style.setProperty('--dust-y', `${(pointer.y / height - .5) * 10}px`);
  }, {passive: true});
  root.addEventListener('pointerleave', resetPointer);
  window.addEventListener('blur', resetPointer);
  finePointer.addEventListener('change', resetPointer);
  reduced.addEventListener('change', updateMotion);
  window.addEventListener('resize', sizeCanvas, {passive: true});
  window.addEventListener('pagehide', () => { cancelAnimationFrame(frame); stopCelebration(); });
  window.addEventListener('pageshow', updateMotion);
  document.addEventListener('visibilitychange', updateMotion);
  document.addEventListener('workspace:navigate', () => {
    if (root.dataset.view !== 'tab-gpa') stopCelebration();
    if (reduced.matches) drawConstellation();
  });
  document.addEventListener('workspace:account-change', stopCelebration);
  document.addEventListener('workspace:gpa-milestone', event => {
    if (event.detail) celebrate(event.detail);
    else stopCelebration();
  });
  sizeCanvas();
  updateMotion();
})();
