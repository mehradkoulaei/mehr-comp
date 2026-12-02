export function createTwoUp({
  stageArea,
  twoUpEl,
  panLayer,
  stageFrame,
  imgBefore,
  imgAfter,
  splitDivider,
  splitRange,
  sideGrid,
  gridBefore,
  gridAfter,
  viewModeBtn,
  zoomInBtn,
  zoomOutBtn,
  zoomFitBtn,
  zoom100Btn,
}) {
  let zoom = 1;
  let tx = 0;
  let ty = 0;
  let splitPct = 50;
  let isSideBySide = false;

  const mobileQuery = window.matchMedia('(max-width: 768px)');
  let isVertical = mobileQuery.matches;

  const syncOrientation = () => {
    isVertical = mobileQuery.matches;
    twoUpEl.dataset.orientation = isVertical ? 'vertical' : 'horizontal';
  };
  mobileQuery.addEventListener('change', syncOrientation);
  syncOrientation();

  const applyTransform = () => {
    panLayer.style.transform = `translate3d(${tx}px, ${ty}px, 0) scale(${zoom})`;
  };

  const setSplit = (pct) => {
    splitPct = Math.max(0, Math.min(100, pct));
    twoUpEl.style.setProperty('--split', `${splitPct}%`);
    splitRange.value = String(Math.round(splitPct));
  };

  const resetView = () => {
    zoom = 1;
    tx = 0;
    ty = 0;
    applyTransform();
  };

  const zoomBy = (factor) => {
    zoom = Math.max(0.25, Math.min(12, zoom * factor));
    applyTransform();
  };

  const zoomTo100 = () => {
    const renderedW = stageFrame.clientWidth;
    const natW = imgBefore.naturalWidth;
    if (!renderedW || !natW) return;
    zoom = Math.max(0.25, Math.min(12, natW / renderedW));
    tx = 0;
    ty = 0;
    applyTransform();
  };

  // Drag split divider (horizontal on desktop, vertical on mobile)
  let draggingSplit = false;
  const updateSplitFromPointer = (clientX, clientY) => {
    const rect = twoUpEl.getBoundingClientRect();
    if (isVertical) {
      if (!rect.height) return;
      setSplit(((clientY - rect.top) / rect.height) * 100);
    } else {
      if (!rect.width) return;
      setSplit(((clientX - rect.left) / rect.width) * 100);
    }
  };

  splitDivider.addEventListener('pointerdown', (e) => {
    e.stopPropagation();
    draggingSplit = true;
    splitDivider.setPointerCapture(e.pointerId);
    updateSplitFromPointer(e.clientX, e.clientY);
  });
  splitDivider.addEventListener('pointermove', (e) => {
    if (draggingSplit) updateSplitFromPointer(e.clientX, e.clientY);
  });
  splitDivider.addEventListener('pointerup', () => { draggingSplit = false; });
  splitDivider.addEventListener('pointercancel', () => { draggingSplit = false; });

  splitRange.addEventListener('input', () => setSplit(Number(splitRange.value)));

  // Pan and 2-finger pinch-zoom on canvas
  const pointers = new Map();
  let startX = 0;
  let startY = 0;
  let originX = 0;
  let originY = 0;
  let pinchStartDist = 0;
  let pinchStartZoom = 1;

  const pairDistance = () => {
    const [a, b] = [...pointers.values()];
    return Math.hypot(b.x - a.x, b.y - a.y);
  };

  twoUpEl.addEventListener('pointerdown', (e) => {
    if (draggingSplit || e.button !== 0) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    twoUpEl.setPointerCapture(e.pointerId);
    if (pointers.size === 1) {
      startX = e.clientX;
      startY = e.clientY;
      originX = tx;
      originY = ty;
    } else if (pointers.size === 2) {
      pinchStartDist = pairDistance();
      pinchStartZoom = zoom;
    }
  });
  twoUpEl.addEventListener('pointermove', (e) => {
    if (!pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 1) {
      tx = originX + (e.clientX - startX);
      ty = originY + (e.clientY - startY);
      applyTransform();
    } else if (pointers.size === 2 && pinchStartDist > 0) {
      zoom = Math.max(0.25, Math.min(12, pinchStartZoom * (pairDistance() / pinchStartDist)));
      applyTransform();
    }
  });
  const endPointer = (e) => {
    pointers.delete(e.pointerId);
    if (pointers.size === 1) {
      const [rem] = [...pointers.values()];
      startX = rem.x;
      startY = rem.y;
      originX = tx;
      originY = ty;
    }
  };
  twoUpEl.addEventListener('pointerup', endPointer);
  twoUpEl.addEventListener('pointercancel', endPointer);

  twoUpEl.addEventListener('wheel', (e) => {
    e.preventDefault();
    zoomBy(e.deltaY < 0 ? 1.12 : 1 / 1.12);
  }, { passive: false });

  // Background toggle
  const bgButtons = [...document.querySelectorAll('[data-bg]')];
  let currentBg = 'checker';
  const setBackground = (mode) => {
    if (!['checker', 'dark', 'light'].includes(mode)) return currentBg;
    currentBg = mode;
    bgButtons.forEach((b) => b.classList.toggle('is-active', b.dataset.bg === mode));
    stageArea.classList.remove('bg-checker', 'bg-dark', 'bg-light');
    stageArea.classList.add(`bg-${mode}`);
    return currentBg;
  };
  bgButtons.forEach((btn) => {
    btn.addEventListener('click', () => setBackground(btn.dataset.bg));
  });

  // View mode toggle (slider vs side-by-side)
  const setViewMode = (sideBySide) => {
    isSideBySide = Boolean(sideBySide);
    viewModeBtn.setAttribute('aria-pressed', String(!isSideBySide));
    viewModeBtn.textContent = isSideBySide ? 'کنار هم' : 'لغزنده';
    twoUpEl.hidden = isSideBySide;
    sideGrid.hidden = !isSideBySide;
    return isSideBySide ? 'side-by-side' : 'slider';
  };
  viewModeBtn.addEventListener('click', () => setViewMode(!isSideBySide));

  zoomInBtn.addEventListener('click', () => zoomBy(1.25));
  zoomOutBtn.addEventListener('click', () => zoomBy(0.8));
  zoomFitBtn.addEventListener('click', resetView);
  zoom100Btn.addEventListener('click', zoomTo100);

  setSplit(50);

  return {
    setImages(beforeUrl, afterUrl) {
      imgBefore.src = beforeUrl;
      imgAfter.src = afterUrl || beforeUrl;
      gridBefore.src = beforeUrl;
      gridAfter.src = afterUrl || beforeUrl;
    },
    resetView,
    zoomIn: () => zoomBy(1.25),
    zoomOut: () => zoomBy(0.8),
    zoom100: zoomTo100,
    setBackground,
    cycleBackground: () => {
      const order = ['checker', 'dark', 'light'];
      return setBackground(order[(order.indexOf(currentBg) + 1) % order.length]);
    },
    setViewMode,
    toggleViewMode: () => setViewMode(!isSideBySide),
    nudgeSplit: (deltaPct) => setSplit(splitPct + deltaPct),
    getState: () => ({
      zoom: Number(zoom.toFixed(3)),
      splitPct: Math.round(splitPct),
      viewMode: isSideBySide ? 'side-by-side' : 'slider',
      background: currentBg,
    }),
  };
}
