import { createTwoUp } from './two-up.js';
import { createSidePanel } from './options.js';

const introView = document.getElementById('intro-view');
const workspaceView = document.getElementById('workspace-view');
const dropzone = document.getElementById('dropzone');
const fileInput = document.getElementById('file-input');
const backBtn = document.getElementById('back-btn');
const gridOrigMeta = document.getElementById('grid-orig-meta');
const gridOutMeta = document.getElementById('grid-out-meta');
const stageError = document.getElementById('stage-error');
const announcer = document.getElementById('live-announcer');

const announce = (msg) => {
  announcer.textContent = msg;
};

const formatBytes = (bytes) => {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1048576).toFixed(2)} MB`;
};

const twoUp = createTwoUp({
  stageArea: document.getElementById('stage-area'),
  twoUpEl: document.getElementById('two-up'),
  panLayer: document.getElementById('pan-layer'),
  stageFrame: document.getElementById('stage-frame'),
  imgBefore: document.getElementById('img-before'),
  imgAfter: document.getElementById('img-after'),
  splitDivider: document.getElementById('split-divider'),
  splitRange: document.getElementById('split-range'),
  sideGrid: document.getElementById('side-grid'),
  gridBefore: document.getElementById('grid-before'),
  gridAfter: document.getElementById('grid-after'),
  viewModeBtn: document.getElementById('view-mode-btn'),
  zoomInBtn: document.getElementById('zoom-in-btn'),
  zoomOutBtn: document.getElementById('zoom-out-btn'),
  zoomFitBtn: document.getElementById('zoom-fit-btn'),
  zoom100Btn: document.getElementById('zoom-100-btn'),
});

/** @type {{id:string, file:File, origUrl:string, origW:number, origH:number, sides:{left:object, right:object}}|null} */
let currentItem = null;
const aborts = { left: null, right: null };
const timers = { left: null, right: null };

const getActiveItem = () => currentItem;

const releaseItem = (item) => {
  if (!item) return;
  URL.revokeObjectURL(item.origUrl);
  if (item.sides.left.outUrl) URL.revokeObjectURL(item.sides.left.outUrl);
  if (item.sides.right.outUrl) URL.revokeObjectURL(item.sides.right.outUrl);
};

const panels = {};
const mobileQuery = window.matchMedia('(max-width: 768px)');

const scheduleSideProcess = (side) => {
  clearTimeout(timers[side]);
  timers[side] = setTimeout(() => processActiveSide(side), 160);
};

const handlePanelExpand = (expandedSide) => {
  if (!mobileQuery.matches) return;
  const other = expandedSide === 'left' ? 'right' : 'left';
  panels[other]?.setCollapsed(true);
};

panels.left = createSidePanel({
  mountEl: document.getElementById('panel-left-slot'),
  side: 'left',
  roleLabel: 'ورودی',
  title: 'سمت چپ',
  defaultCollapsed: true,
  defaultQuality: 100,
  announce,
  onChange: () => scheduleSideProcess('left'),
  onExpand: handlePanelExpand,
  onCopyToOther: () => {
    panels.right.applyState(panels.left.getState());
    announce('تنظیمات سمت چپ به سمت راست کپی شد.');
  },
});

panels.right = createSidePanel({
  mountEl: document.getElementById('panel-right-slot'),
  side: 'right',
  roleLabel: 'خروجی',
  title: 'سمت راست',
  defaultCollapsed: mobileQuery.matches,
  defaultQuality: 75,
  announce,
  onChange: () => scheduleSideProcess('right'),
  onExpand: handlePanelExpand,
  onCopyToOther: () => {
    panels.left.applyState(panels.right.getState());
    announce('تنظیمات سمت راست به سمت چپ کپی شد.');
  },
});

mobileQuery.addEventListener('change', (e) => {
  if (e.matches) {
    panels.left.setCollapsed(true);
    panels.right.setCollapsed(true);
  }
});

const loadImageDimensions = (url) =>
  new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve({ w: img.naturalWidth, h: img.naturalHeight });
    img.onerror = () => resolve({ w: 0, h: 0 });
    img.src = url;
  });

const processSideForItem = async (item, side, queryStr, signal) => {
  const slot = item.sides[side];
  slot.processing = true;
  slot.error = undefined;
  renderChrome();

  try {
    const resp = await fetch(`/api/process?${queryStr}`, {
      method: 'POST',
      headers: { 'X-Filename': encodeURIComponent(item.file.name) },
      body: item.file,
      signal,
    });
    if (!resp.ok) {
      const errJson = await resp.json().catch(() => ({ error: 'خطا در پردازش تصویر' }));
      throw new Error(errJson.error || `HTTP ${resp.status}`);
    }
    const blob = await resp.blob();
    if (slot.outUrl) URL.revokeObjectURL(slot.outUrl);
    slot.outBlob = blob;
    slot.outUrl = URL.createObjectURL(blob);
    slot.optsKey = queryStr;
    slot.meta = {
      origWidth: Number(resp.headers.get('X-Orig-Width')),
      origHeight: Number(resp.headers.get('X-Orig-Height')),
      origFormat: resp.headers.get('X-Orig-Format'),
      width: Number(resp.headers.get('X-Width')),
      height: Number(resp.headers.get('X-Height')),
      format: resp.headers.get('X-Format'),
      lossless: resp.headers.get('X-Lossless') === 'true',
      passthrough: resp.headers.get('X-Passthrough') === 'true',
      filename: decodeURIComponent(resp.headers.get('X-Filename') || item.file.name),
    };
  } catch (err) {
    if (err.name === 'AbortError') return;
    slot.error = err.message;
  } finally {
    slot.processing = false;
    renderChrome();
  }
};

const processActiveSide = (side) => {
  const item = getActiveItem();
  const panel = panels[side];
  if (!item || !panel.isValid()) return;
  const queryStr = panel.getQueryParams().toString();
  const slot = item.sides[side];
  if (slot.optsKey === queryStr && slot.outBlob && !slot.error) {
    renderChrome();
    return;
  }
  if (aborts[side]) aborts[side].abort();
  aborts[side] = new AbortController();
  processSideForItem(item, side, queryStr, aborts[side].signal);
};

const renderChrome = () => {
  const active = getActiveItem();
  const hasItem = Boolean(active);
  introView.hidden = hasItem;
  workspaceView.hidden = !hasItem;
  if (!hasItem) return;

  panels.left.setReferenceDimensions(active.origW, active.origH);
  panels.right.setReferenceDimensions(active.origW, active.origH);

  // Stage renders Left output vs Right output
  const leftUrl = active.sides.left.outUrl || active.origUrl;
  const rightUrl = active.sides.right.outUrl || active.origUrl;
  twoUp.setImages(leftUrl, rightUrl);

  const sideSummary = (slot) =>
    slot.meta && slot.outBlob
      ? `${slot.meta.width}×${slot.meta.height} · ${slot.meta.format} · ${formatBytes(slot.outBlob.size)}`
      : `${active.origW || '—'}×${active.origH || '—'} · ${formatBytes(active.file.size)}`;
  gridOrigMeta.textContent = sideSummary(active.sides.left);
  gridOutMeta.textContent = sideSummary(active.sides.right);

  const errMsg = active.sides.left.error || active.sides.right.error;
  stageError.hidden = !errMsg;
  if (errMsg) stageError.textContent = errMsg;

  panels.left.renderResult(active, active.sides.left);
  panels.right.renderResult(active, active.sides.right);
};

const addFiles = async (fileList) => {
  const validFiles = [...fileList].filter(
    (f) => f.type.startsWith('image/') || /\.(png|jpe?g|webp|tiff?|bmp|gif|ico)$/i.test(f.name)
  );
  if (!validFiles.length) return;

  if (aborts.left) aborts.left.abort();
  if (aborts.right) aborts.right.abort();
  releaseItem(currentItem);

  const file = validFiles[0];
  const origUrl = URL.createObjectURL(file);
  const dims = await loadImageDimensions(origUrl);
  currentItem = {
    id: crypto.randomUUID(),
    file,
    origUrl,
    origW: dims.w,
    origH: dims.h,
    sides: { left: {}, right: {} },
  };

  twoUp.resetView();
  renderChrome();
  processActiveSide('left');
  processActiveSide('right');
  announce(`تصویر ${file.name} بارگذاری شد.`);
};

const clearAll = () => {
  if (aborts.left) aborts.left.abort();
  if (aborts.right) aborts.right.abort();
  releaseItem(currentItem);
  currentItem = null;
  renderChrome();
  announce('استودیو به حالت شروع بازگشت.');
};

document.querySelectorAll('[data-pick-files]').forEach((btn) => {
  btn.addEventListener('click', () => fileInput.click());
});

fileInput.addEventListener('change', () => {
  addFiles(fileInput.files);
  fileInput.value = '';
});

backBtn.addEventListener('click', clearAll);

['dragenter', 'dragover'].forEach((ev) => {
  document.addEventListener(ev, (e) => {
    e.preventDefault();
    document.body.classList.add('is-dragging');
    dropzone.classList.add('is-dragover');
  });
});
['dragleave', 'drop'].forEach((ev) => {
  document.addEventListener(ev, (e) => {
    e.preventDefault();
    if (ev === 'drop' || !e.relatedTarget) {
      document.body.classList.remove('is-dragging');
      dropzone.classList.remove('is-dragover');
    }
  });
});
document.addEventListener('drop', (e) => {
  if (e.dataTransfer?.files?.length) addFiles(e.dataTransfer.files);
});

document.addEventListener('paste', (e) => {
  const pasted = [...(e.clipboardData?.files || [])];
  if (pasted.length) addFiles(pasted);
});

const pasteBtn = document.getElementById('paste-btn');
if (pasteBtn) {
  pasteBtn.addEventListener('click', async () => {
    if (!navigator.clipboard?.read) {
      announce('از کلید Ctrl+V برای چسباندن تصویر استفاده کنید');
      return;
    }
    try {
      const clipItems = await navigator.clipboard.read();
      for (const ci of clipItems) {
        const imgType = ci.types.find((t) => t.startsWith('image/'));
        if (imgType) {
          const blob = await ci.getType(imgType);
          const ext = imgType.split('/')[1] || 'png';
          addFiles([new File([blob], `clipboard.${ext}`, { type: imgType })]);
          return;
        }
      }
      announce('تصویری در کلیپ‌بورد پیدا نشد');
    } catch {
      announce('دسترسی به کلیپ‌بورد داده نشد؛ از Ctrl+V استفاده کنید');
    }
  });
}

/* Landing Mobile Drawer, Scroll Reveals & Tagline Word-by-Word Reveal */
const landingMenuBtn = document.getElementById('landing-menu-btn');
const landingMobileMenu = document.getElementById('landing-mobile-menu');
const introContentEl = document.getElementById('intro-content');
const landingFooterEl = document.querySelector('.landing-footer');
if (landingMenuBtn && landingMobileMenu) {
  const setLandingMenu = (open) => {
    landingMenuBtn.setAttribute('aria-expanded', String(open));
    landingMobileMenu.classList.toggle('is-open', open);
    landingMobileMenu.setAttribute('aria-hidden', String(!open));
    if (introContentEl) introContentEl.inert = open;
    if (landingFooterEl) landingFooterEl.inert = open;
  };
  landingMenuBtn.addEventListener('click', () => {
    setLandingMenu(landingMenuBtn.getAttribute('aria-expanded') !== 'true');
  });
  landingMobileMenu.querySelectorAll('a').forEach((a) => {
    a.addEventListener('click', () => setLandingMenu(false));
  });
  landingMobileMenu.addEventListener('click', (e) => {
    if (e.target === landingMobileMenu) setLandingMenu(false);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && landingMobileMenu.classList.contains('is-open')) {
      setLandingMenu(false);
      landingMenuBtn.focus();
    }
  });
}

const revealEls = document.querySelectorAll('.scroll-reveal');
if ('IntersectionObserver' in window) {
  const revealObserver = new IntersectionObserver((entries, obs) => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        entry.target.classList.add('is-visible');
        obs.unobserve(entry.target);
      }
    }
  }, { threshold: 0.02, rootMargin: '0px 0px -16px 0px' });
  revealEls.forEach((el) => revealObserver.observe(el));
} else {
  revealEls.forEach((el) => el.classList.add('is-visible'));
}

const taglineEl = document.getElementById('tagline-reveal');
if (taglineEl) {
  const lines = taglineEl.innerHTML.split(/<br\s*\/?>/i);
  const wordSpans = [];
  taglineEl.textContent = '';
  lines.forEach((line, lineIdx) => {
    const words = line.trim().split(/\s+/).filter(Boolean);
    words.forEach((word, wordIdx) => {
      const span = document.createElement('span');
      span.className = 'reveal-word';
      span.textContent = word;
      taglineEl.append(span);
      wordSpans.push(span);
      if (wordIdx < words.length - 1) taglineEl.append(' ');
    });
    if (lineIdx < lines.length - 1) taglineEl.append(document.createElement('br'));
  });

  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    wordSpans.forEach((w) => w.classList.add('is-lit'));
  } else {
    let taglineInView = false;
    let rafPending = false;
    const updateWordHighlights = () => {
      rafPending = false;
      if (!taglineInView) return;
      const triggerY = window.innerHeight * 0.78;
      for (const span of wordSpans) {
        if (span.getBoundingClientRect().top <= triggerY) span.classList.add('is-lit');
      }
    };
    const scheduleWordUpdate = () => {
      if (!rafPending && taglineInView) {
        rafPending = true;
        requestAnimationFrame(updateWordHighlights);
      }
    };
    if ('IntersectionObserver' in window) {
      const taglineObs = new IntersectionObserver((entries) => {
        taglineInView = entries[0]?.isIntersecting ?? false;
        if (taglineInView) scheduleWordUpdate();
      }, { rootMargin: '0px 0px -10% 0px' });
      taglineObs.observe(taglineEl);
    } else {
      taglineInView = true;
      updateWordHighlights();
    }
    window.addEventListener('scroll', scheduleWordUpdate, { passive: true });
    window.addEventListener('resize', scheduleWordUpdate, { passive: true });
  }
}

/* Liquid Glass Specular Light Reflection & Interactive Loupe */
if (
  window.matchMedia('(hover: hover) and (pointer: fine)').matches &&
  !window.matchMedia('(prefers-reduced-motion: reduce)').matches
) {
  document.querySelectorAll('[data-glass-light]').forEach((el) => {
    let rafId = 0;
    el.addEventListener('pointermove', (e) => {
      if (rafId) return;
      rafId = requestAnimationFrame(() => {
        rafId = 0;
        const rect = el.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const x = ((e.clientX - rect.left) / rect.width) * 100;
        const y = ((e.clientY - rect.top) / rect.height) * 100;
        el.style.setProperty('--mx', `${x.toFixed(1)}%`);
        el.style.setProperty('--my', `${y.toFixed(1)}%`);
      });
    }, { passive: true });
  });

  const landingLoupe = document.getElementById('landing-loupe');
  const loupeStage = landingLoupe?.querySelector('.loupe-stage');
  if (landingLoupe && loupeStage) {
    let loupeRaf = 0;
    loupeStage.addEventListener('pointermove', (e) => {
      if (mobileQuery.matches || loupeRaf) return;
      loupeRaf = requestAnimationFrame(() => {
        loupeRaf = 0;
        const rect = loupeStage.getBoundingClientRect();
        if (!rect.width) return;
        const pct = Math.min(72, Math.max(28, ((e.clientX - rect.left) / rect.width) * 100));
        landingLoupe.style.setProperty('--loupe-split', `${pct.toFixed(1)}%`);
      });
    }, { passive: true });
    loupeStage.addEventListener('pointerleave', () => {
      landingLoupe.style.setProperty('--loupe-split', '50%');
    });
  }
}

// Built-in 4 Squoosh-style sample canvas generators + thumbnail previews
const drawSampleToCanvas = (canvas, kind) => {
  const ctx = canvas.getContext('2d');
  const w = canvas.width;
  const h = canvas.height;
  if (kind === 'photo') {
    const sky = ctx.createLinearGradient(0, 0, w, h);
    sky.addColorStop(0, '#0f172a');
    sky.addColorStop(0.55, '#1e3a5f');
    sky.addColorStop(1, '#f59e0b');
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = 'rgba(255, 215, 130, 0.85)';
    ctx.beginPath();
    ctx.arc(w * 0.72, h * 0.32, Math.min(w, h) * 0.14, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#090d16';
    ctx.beginPath();
    ctx.moveTo(0, h);
    ctx.lineTo(0, h * 0.68);
    ctx.lineTo(w * 0.34, h * 0.48);
    ctx.lineTo(w * 0.64, h * 0.64);
    ctx.lineTo(w, h * 0.42);
    ctx.lineTo(w, h);
    ctx.closePath();
    ctx.fill();
    return { filename: 'sunset-landscape-1200x900.jpg', type: 'image/jpeg' };
  }
  if (kind === 'alpha') {
    ctx.clearRect(0, 0, w, h);
    const grad = ctx.createRadialGradient(w / 2, h / 2, w * 0.05, w / 2, h / 2, w * 0.4);
    grad.addColorStop(0, 'rgba(56, 189, 248, 0.95)');
    grad.addColorStop(0.65, 'rgba(16, 185, 129, 0.65)');
    grad.addColorStop(1, 'rgba(56, 189, 248, 0)');
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(w / 2, h / 2, w * 0.4, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = '#fafafa';
    ctx.lineWidth = Math.max(2, w * 0.012);
    ctx.beginPath();
    ctx.arc(w / 2, h / 2, w * 0.26, 0, Math.PI * 2);
    ctx.stroke();
    return { filename: 'alpha-badge-800x800.png', type: 'image/png' };
  }
  if (kind === 'pixel') {
    const palette = ['#0f172a', '#38bdf8', '#4cc38a', '#eab308', '#e5484d', '#fafafa'];
    const cols = 16;
    const cell = w / cols;
    for (let r = 0; r < cols; r += 1) {
      for (let c = 0; c < cols; c += 1) {
        ctx.fillStyle = palette[(r * 3 + c * 5) % palette.length];
        ctx.fillRect(c * cell, r * cell, Math.ceil(cell), Math.ceil(cell));
      }
    }
    return { filename: 'pixel-grid-640x640.png', type: 'image/png' };
  }
  const bg = ctx.createLinearGradient(0, 0, w, h);
  bg.addColorStop(0, '#111827');
  bg.addColorStop(1, '#1f2937');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);
  ['#fafafa', '#38bdf8', '#6ee7b7', '#fcd34d', '#fda4af', '#a1a1aa'].forEach((hex, idx) => {
    ctx.fillStyle = hex;
    ctx.fillRect(w * 0.08 + idx * (w * 0.14), h * 0.18, w * 0.11, h * 0.42);
  });
  if (w >= 640) {
    ctx.fillStyle = '#fafafa';
    ctx.font = '600 40px monospace';
    ctx.fillText('1280 x 800 STUDIO REFERENCE', 96, 560);
    ctx.fillStyle = '#a1a1aa';
    ctx.font = '400 24px monospace';
    ctx.fillText('Lanczos3 · Lossless Format Studio', 96, 610);
  }
  return { filename: 'studio-reference-1280x800.png', type: 'image/png' };
};

const SAMPLE_DIMS = {
  photo: [1200, 900],
  chart: [1280, 800],
  alpha: [800, 800],
  pixel: [640, 640],
};

document.querySelectorAll('[data-thumb]').forEach((img) => {
  const c = document.createElement('canvas');
  c.width = 160;
  c.height = 120;
  drawSampleToCanvas(c, img.dataset.thumb);
  img.src = c.toDataURL('image/png');
});

const buildSample = (kind) => {
  const [w, h] = SAMPLE_DIMS[kind] || [1280, 800];
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const spec = drawSampleToCanvas(canvas, kind);
  canvas.toBlob((blob) => {
    if (blob) addFiles([new File([blob], spec.filename, { type: spec.type })]);
  }, spec.type, 0.95);
};

document.querySelectorAll('[data-sample]').forEach((btn) => {
  btn.addEventListener('click', () => buildSample(btn.dataset.sample));
});

/* Keyboard Shortcuts Dialog (modern-web-guidance: native <dialog> + closedBy fallback) */
const shortcutsDialog = document.getElementById('shortcuts-dialog');
const openShortcuts = () => {
  if (!shortcutsDialog) return;
  if (shortcutsDialog.open) shortcutsDialog.close();
  else shortcutsDialog.showModal();
};

if (shortcutsDialog) {
  document.querySelectorAll('[data-open-shortcuts]').forEach((btn) => {
    btn.addEventListener('click', openShortcuts);
  });
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    const isOutside = (e) => {
      const r = shortcutsDialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    shortcutsDialog.addEventListener('pointerdown', (e) => { pressedOutside = isOutside(e); });
    shortcutsDialog.addEventListener('pointerup', (e) => {
      if (pressedOutside && isOutside(e)) shortcutsDialog.close();
    });
  }
}

/* Global & Workspace Keyboard Shortcuts (layout-safe via e.code for EN & FA keyboards) */
const isEditableTarget = (el) => {
  if (!el || el.isContentEditable) return true;
  if (el.tagName === 'TEXTAREA' || el.tagName === 'SELECT') return true;
  if (el.tagName === 'INPUT') {
    return !['button', 'checkbox', 'radio', 'range', 'submit', 'reset'].includes(el.type);
  }
  return false;
};

const DEMO_ORDER = ['photo', 'chart', 'alpha', 'pixel'];

document.addEventListener('keydown', (e) => {
  if (e.altKey) return;
  const isMod = e.ctrlKey || e.metaKey;
  const dialogOpen = Boolean(shortcutsDialog?.open);
  const menuOpen = Boolean(landingMobileMenu?.classList.contains('is-open'));

  if (e.key === '?' || e.key === '؟' || (e.shiftKey && e.code === 'Slash')) {
    if (!isMod && !isEditableTarget(e.target)) {
      e.preventDefault();
      openShortcuts();
    }
    return;
  }

  if (dialogOpen || menuOpen) return;

  if (isMod && e.code === 'KeyS') {
    if (currentItem) {
      e.preventDefault();
      if (panels.right.triggerDownload()) announce('دانلود خروجی سمت راست آغاز شد.');
    }
    return;
  }

  if (isMod || isEditableTarget(e.target)) return;

  if (e.code === 'KeyO') {
    e.preventDefault();
    fileInput.click();
    return;
  }

  if (!currentItem) {
    const demoIdx = { Digit1: 0, Digit2: 1, Digit3: 2, Digit4: 3 }[e.code];
    if (demoIdx !== undefined && !e.shiftKey) {
      e.preventDefault();
      buildSample(DEMO_ORDER[demoIdx]);
    }
    return;
  }

  if (e.key === 'Escape') {
    e.preventDefault();
    clearAll();
    return;
  }

  switch (e.code) {
    case 'KeyS':
      e.preventDefault();
      if (panels.right.triggerDownload()) announce('دانلود خروجی سمت راست آغاز شد.');
      break;
    case 'KeyV': {
      e.preventDefault();
      const mode = twoUp.toggleViewMode();
      announce(mode === 'side-by-side' ? 'نمای مقایسه کنار هم فعال شد.' : 'نمای مقایسه لغزنده فعال شد.');
      break;
    }
    case 'KeyB': {
      e.preventDefault();
      const bg = twoUp.cycleBackground();
      const bgLabels = { checker: 'شطرنجی', dark: 'تیره', light: 'روشن' };
      announce(`پس‌زمینه بوم به ${bgLabels[bg] || bg} تغییر کرد.`);
      break;
    }
    case 'Equal':
    case 'NumpadAdd':
      e.preventDefault();
      twoUp.zoomIn();
      break;
    case 'Minus':
    case 'NumpadSubtract':
      e.preventDefault();
      twoUp.zoomOut();
      break;
    case 'Digit0':
    case 'Numpad0':
      e.preventDefault();
      twoUp.resetView();
      announce('بزرگ‌نمایی روی حالت انطباق تنظیم شد.');
      break;
    case 'KeyZ':
      e.preventDefault();
      twoUp.zoom100();
      announce('بزرگ‌نمایی روی ۱۰۰٪ تنظیم شد.');
      break;
    case 'BracketLeft':
      e.preventDefault();
      twoUp.nudgeSplit(e.shiftKey ? -15 : -5);
      break;
    case 'BracketRight':
      e.preventDefault();
      twoUp.nudgeSplit(e.shiftKey ? 15 : 5);
      break;
    case 'KeyL':
      e.preventDefault();
      panels.left.toggleCollapsed();
      break;
    case 'KeyR':
      e.preventDefault();
      panels.right.toggleCollapsed();
      break;
    default:
      break;
  }
});

/* AI & Browser Automation Bridge (window.mehrComp + progressive WebMCP) */
const mehrCompApi = {
  getState() {
    const active = getActiveItem();
    const serializeSide = (side) => {
      const slot = active?.sides[side];
      return {
        options: panels[side].getState(),
        collapsed: panels[side].isCollapsed(),
        processing: Boolean(slot?.processing),
        error: slot?.error || null,
        outputBytes: slot?.outBlob?.size ?? null,
        meta: slot?.meta || null,
      };
    };
    return {
      ready: Boolean(active),
      file: active ? { name: active.file.name, bytes: active.file.size, width: active.origW, height: active.origH } : null,
      stage: twoUp.getState(),
      left: serializeSide('left'),
      right: serializeSide('right'),
    };
  },
  loadDemo(kind = 'photo') {
    if (!DEMO_ORDER.includes(kind)) throw new Error(`Unknown demo kind: ${kind}`);
    buildSample(kind);
    return { loaded: kind };
  },
  setOptions(side, patch = {}) {
    if (side !== 'left' && side !== 'right') throw new Error(`Invalid side: ${side}`);
    const next = { ...panels[side].getState(), ...patch };
    panels[side].applyState(next);
    return panels[side].getState();
  },
  setViewMode(mode) {
    return twoUp.setViewMode(mode === 'side-by-side');
  },
  setBackground(bg) {
    return twoUp.setBackground(bg);
  },
  zoom(action) {
    if (action === 'in') twoUp.zoomIn();
    else if (action === 'out') twoUp.zoomOut();
    else if (action === '100') twoUp.zoom100();
    else twoUp.resetView();
    return twoUp.getState();
  },
  openShortcuts,
  closeWorkspace: clearAll,
};

window.mehrComp = mehrCompApi;

if (typeof navigator !== 'undefined' && typeof navigator.modelContext?.provideContext === 'function') {
  try {
    navigator.modelContext.provideContext({
      tools: [
        {
          name: 'get_studio_state',
          description: 'Read the active image metadata, comparison stage settings, and left/right output metrics.',
          inputSchema: { type: 'object', properties: {} },
          execute: async () => mehrCompApi.getState(),
        },
        {
          name: 'load_demo_image',
          description: 'Load one of the built-in sample images (photo, chart, alpha, pixel) into the studio.',
          inputSchema: {
            type: 'object',
            properties: { kind: { type: 'string', enum: DEMO_ORDER } },
            required: ['kind'],
          },
          execute: async ({ kind }) => mehrCompApi.loadDemo(kind),
        },
        {
          name: 'configure_side_options',
          description: 'Update format, quality, or resize parameters for the left or right comparison panel.',
          inputSchema: {
            type: 'object',
            properties: {
              side: { type: 'string', enum: ['left', 'right'] },
              format: { type: 'string', enum: ['SAME', 'PNG', 'WEBP', 'JPEG', 'TIFF', 'BMP'] },
              quality: { type: 'string' },
              resizeEnabled: { type: 'boolean' },
              resizeKind: { type: 'string', enum: ['scale', 'dimensions'] },
              scalePct: { type: 'string' },
              width: { type: 'string' },
              height: { type: 'string' },
              fitMode: { type: 'string', enum: ['contain', 'cover', 'exact'] },
              resample: { type: 'string', enum: ['lanczos', 'bicubic', 'hamming', 'nearest'] },
            },
            required: ['side'],
          },
          execute: async ({ side, ...patch }) => mehrCompApi.setOptions(side, patch),
        },
        {
          name: 'set_workspace_view',
          description: 'Control comparison layout (slider or side-by-side) and canvas background (checker, dark, light).',
          inputSchema: {
            type: 'object',
            properties: {
              viewMode: { type: 'string', enum: ['slider', 'side-by-side'] },
              background: { type: 'string', enum: ['checker', 'dark', 'light'] },
            },
          },
          execute: async ({ viewMode, background }) => {
            if (viewMode) mehrCompApi.setViewMode(viewMode);
            if (background) mehrCompApi.setBackground(background);
            return mehrCompApi.getState().stage;
          },
        },
      ],
    });
  } catch {
    // Progressive enhancement: ignore unsupported experimental WebMCP signatures.
  }
}
