const FORMAT_NAMES = {
  SAME: 'اصلی',
  PNG: 'PNG',
  WEBP: 'WebP',
  TIFF: 'TIFF',
  BMP: 'BMP',
  JPEG: 'JPEG',
};

const formatBytes = (bytes) => {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1048576).toFixed(2)} MB`;
};

export function createSidePanel({
  mountEl,
  side,
  roleLabel,
  title,
  defaultCollapsed = false,
  defaultQuality = 100,
  announce,
  onChange,
  onCopyToOther,
  onExpand,
}) {
  const tpl = document.getElementById('side-card-tpl');
  const form = tpl.content.firstElementChild.cloneNode(true);
  const q = (role) => form.querySelector(`[data-role="${role}"]`);
  const qAll = (role) => [...form.querySelectorAll(`[data-role="${role}"]`)];

  // Assign unique IDs & radio group names per side instance
  const prefix = `side-${side}`;
  q('head-role').textContent = roleLabel;
  q('footer-role').textContent = roleLabel;
  q('title').textContent = title;
  qAll('resize-kind').forEach((r) => { r.name = `${prefix}-resizeKind`; });
  qAll('fit-mode').forEach((r) => { r.name = `${prefix}-fitMode`; });
  qAll('resample-method').forEach((r) => { r.name = `${prefix}-resample`; });
  qAll('format').forEach((r) => { r.name = `${prefix}-format`; });

  const resizeEnable = q('resize-enable');
  const resizePanel = q('resize-panel');
  const scaleControls = q('scale-controls');
  const dimsControls = q('dims-controls');
  const scaleInput = q('scale-pct');
  const widthInput = q('target-width');
  const heightInput = q('target-height');
  const aspectLockBtn = q('aspect-lock');
  const noUpscaleInput = q('no-upscale');
  const qualitySlider = q('quality-slider');
  const qualityLabel = q('quality-label');
  const qualityVal = q('quality-val');
  const qualityBadge = q('quality-badge');
  const qualityNote = q('quality-note');
  const collapseBtn = q('collapse-btn');
  const footerToggle = q('footer-toggle');
  const copyBtn = q('copy-btn');
  const sizeText = q('size-text');
  const deltaBadge = q('delta-badge');
  const specsText = q('specs-text');
  const baseName = q('base-name');
  const baseSpecs = q('base-specs');
  const downloadBtn = q('download-btn');
  const downloadLabel = q('download-label');

  // Wire accessible labels/errors cleanly per cloned instance
  const bindPair = (labelRole, inputEl, errRole) => {
    const id = `${prefix}-${inputEl.dataset.role}`;
    inputEl.id = id;
    q(labelRole).setAttribute('for', id);
    if (errRole) {
      const errId = `${prefix}-${errRole}`;
      q(errRole).id = errId;
      inputEl.dataset.error = errId;
    }
  };
  bindPair('scale-label', scaleInput, 'scale-error');
  bindPair('width-label', widthInput, 'width-error');
  bindPair('height-label', heightInput, 'height-error');
  bindPair('quality-label', qualitySlider);

  let refW = 0;
  let refH = 0;
  let collapsed = defaultCollapsed;

  const setCollapsed = (next, notify = false) => {
    collapsed = next;
    form.classList.toggle('is-collapsed', collapsed);
    collapseBtn.setAttribute('aria-expanded', String(!collapsed));
    footerToggle.setAttribute('aria-expanded', String(!collapsed));
    if (!collapsed && notify && onExpand) onExpand(side);
  };

  const getResizeMode = () => {
    if (!resizeEnable.checked) return 'keep';
    return form.querySelector(`input[name="${prefix}-resizeKind"]:checked`)?.value || 'scale';
  };

  const getFormat = () =>
    form.querySelector(`input[name="${prefix}-format"]:checked`)?.value || 'SAME';

  const getFitMode = () =>
    form.querySelector(`input[name="${prefix}-fitMode"]:checked`)?.value || 'contain';

  const getResample = () =>
    form.querySelector(`input[name="${prefix}-resample"]:checked`)?.value || 'lanczos';

  const syncSliderCss = () => {
    qualitySlider.style.setProperty('--attr-min', qualitySlider.min || '1');
    qualitySlider.style.setProperty('--attr-max', qualitySlider.max || '100');
    qualitySlider.style.setProperty('--control-value', qualitySlider.value);
    qualitySlider.setAttribute('aria-valuetext', `${qualitySlider.value} از 100`);
    qualityVal.textContent = qualitySlider.value;
  };

  // Accessible validation after interaction (modern-web-guidance)
  const linkError = (el, shown) => {
    const errorId = el.dataset.error;
    if (!errorId) return;
    const ids = (el.getAttribute('aria-describedby') || '')
      .split(/\s+/)
      .filter((id) => id && id !== errorId);
    if (shown) ids.push(errorId);
    if (ids.length) el.setAttribute('aria-describedby', ids.join(' '));
    else el.removeAttribute('aria-describedby');
  };

  let announceTimer;
  const syncValidation = (el, shouldAnnounce = false) => {
    const supportsUserInvalid = CSS.supports('selector(:user-invalid)');
    const invalid = supportsUserInvalid
      ? el.matches(':user-invalid')
      : el.classList.contains('user-invalid-fallback');
    el.setAttribute('aria-invalid', invalid ? 'true' : 'false');
    linkError(el, invalid);
    if (invalid && shouldAnnounce && el.dataset.error) {
      const errEl = document.getElementById(el.dataset.error);
      if (errEl) {
        clearTimeout(announceTimer);
        announceTimer = setTimeout(() => announce(errEl.textContent.trim()), 400);
      }
    }
  };

  [scaleInput, widthInput, heightInput].forEach((input) => {
    input.setAttribute('aria-invalid', 'false');
    input.addEventListener('blur', () => {
      if (!CSS.supports('selector(:user-invalid)')) {
        input.classList.toggle('user-invalid-fallback', !input.validity.valid);
      }
      syncValidation(input, true);
    });
    input.addEventListener('input', () => {
      input.setCustomValidity('');
      if (input === heightInput) widthInput.setCustomValidity('');
      if (!CSS.supports('selector(:user-invalid)')) {
        input.classList.toggle('user-invalid-fallback', !input.validity.valid);
      }
      syncValidation(input, false);
    });
  });

  const syncUI = () => {
    const mode = getResizeMode();
    resizePanel.hidden = !resizeEnable.checked;
    scaleControls.hidden = mode !== 'scale';
    dimsControls.hidden = mode !== 'dimensions';

    const fmt = getFormat();
    const qVal = Number(qualitySlider.value);

    if (fmt === 'JPEG') {
      qualityLabel.textContent = qVal >= 90 ? 'کیفیت JPEG (۴:۴:۴)' : 'کیفیت JPEG';
      qualityBadge.className = 'status-meta mono-num warn';
      qualityBadge.textContent = `JPEG · ${qVal}`;
      qualityNote.textContent =
        qVal === 100
          ? 'حداکثر کیفیت ۱۰۰ با نمونه‌برداری ۴:۴:۴'
          : `فشرده‌سازی JPEG با کیفیت ${qVal}`;
    } else if (qVal === 100) {
      qualityLabel.textContent = 'کیفیت خروجی (۱۰۰ = بدون افت)';
      qualityBadge.className = 'status-meta mono-num';
      qualityBadge.textContent = 'بدون افت';
      qualityNote.textContent =
        fmt === 'SAME' && mode === 'keep'
          ? 'کیفیت ۱۰۰ و ابعاد ثابت: بدون بازفشرده‌سازی'
          : `فرمت ${FORMAT_NAMES[fmt] || fmt} بدون افت با حفظ ICC و EXIF`;
    } else if (fmt === 'WEBP') {
      qualityLabel.textContent = 'کیفیت WebP';
      qualityBadge.className = 'status-meta mono-num warn';
      qualityBadge.textContent = `WebP · ${qVal}`;
      qualityNote.textContent = `کیفیت ${qVal} (مقدار ۱۰۰ کاملاً بدون افت است)`;
    } else {
      const colors = Math.max(2, Math.min(256, Math.round(2 + (qVal / 99) * 254)));
      qualityLabel.textContent = 'کیفیت خروجی (تنظیم حجم)';
      qualityBadge.className = 'status-meta mono-num warn';
      qualityBadge.textContent = `${FORMAT_NAMES[fmt] || fmt} · ${qVal}`;
      qualityNote.textContent = `کاهش پالت به ~${colors} رنگ (۱۰۰ = بدون افت)`;
    }
  };

  const autoRatio = (changed) => {
    if (aspectLockBtn.getAttribute('aria-pressed') !== 'true' || !refW || !refH) return;
    const ratio = refW / refH;
    if (changed === 'w' && widthInput.value) {
      const w = Number(widthInput.value);
      if (w > 0) heightInput.value = String(Math.max(1, Math.round(w / ratio)));
    } else if (changed === 'h' && heightInput.value) {
      const h = Number(heightInput.value);
      if (h > 0) widthInput.value = String(Math.max(1, Math.round(h * ratio)));
    }
  };

  const isValid = () => {
    const mode = getResizeMode();
    if (mode === 'scale') {
      return Boolean(scaleInput.value) && scaleInput.validity.valid;
    }
    if (mode === 'dimensions') {
      if (!widthInput.value && !heightInput.value) return false;
      if (widthInput.value && !widthInput.validity.valid) return false;
      if (heightInput.value && !heightInput.validity.valid) return false;
    }
    return true;
  };

  const emitChange = () => {
    syncUI();
    if (isValid()) onChange(side);
  };

  collapseBtn.addEventListener('click', () => setCollapsed(!collapsed, true));
  footerToggle.addEventListener('click', () => setCollapsed(!collapsed, true));
  copyBtn.addEventListener('click', () => onCopyToOther(side));

  form.addEventListener('change', (e) => {
    if (e.target === qualitySlider) syncSliderCss();
    emitChange();
  });

  form.addEventListener('input', (e) => {
    if (e.target === widthInput) autoRatio('w');
    if (e.target === heightInput) autoRatio('h');
    if (e.target === qualitySlider) {
      syncSliderCss();
      syncUI();
      return;
    }
    if (e.target.matches('input[type="number"]')) emitChange();
  });

  qualitySlider.addEventListener('input', () => {
    if (isValid()) onChange(side);
  });

  form.querySelectorAll('[data-scale]').forEach((btn) => {
    btn.addEventListener('click', () => {
      scaleInput.value = btn.dataset.scale;
      scaleInput.dispatchEvent(new Event('input', { bubbles: true }));
    });
  });

  aspectLockBtn.addEventListener('click', () => {
    const locked = aspectLockBtn.getAttribute('aria-pressed') === 'true';
    aspectLockBtn.setAttribute('aria-pressed', String(!locked));
    if (!locked) autoRatio('w');
    emitChange();
  });

  form.addEventListener('submit', (e) => e.preventDefault());

  if (side === 'right') {
    downloadBtn.setAttribute('aria-keyshortcuts', 's Control+s Meta+s');
    collapseBtn.setAttribute('aria-keyshortcuts', 'r');
    footerToggle.setAttribute('aria-keyshortcuts', 'r');
  } else {
    collapseBtn.setAttribute('aria-keyshortcuts', 'l');
    footerToggle.setAttribute('aria-keyshortcuts', 'l');
  }

  qualitySlider.value = String(defaultQuality);
  setCollapsed(defaultCollapsed);
  syncSliderCss();
  syncUI();
  mountEl.append(form);

  return {
    getQueryParams() {
      const params = new URLSearchParams({
        format: getFormat(),
        resizeMode: getResizeMode(),
        scalePct: scaleInput.value || '100',
        fitMode: getFitMode(),
        noUpscale: String(noUpscaleInput.checked),
        resample: getResample(),
        quality: qualitySlider.value || '100',
      });
      if (widthInput.value) params.set('width', widthInput.value);
      if (heightInput.value) params.set('height', heightInput.value);
      return params;
    },
    getState() {
      return {
        resizeEnabled: resizeEnable.checked,
        resizeKind: form.querySelector(`input[name="${prefix}-resizeKind"]:checked`)?.value || 'scale',
        scalePct: scaleInput.value,
        width: widthInput.value,
        height: heightInput.value,
        aspectLocked: aspectLockBtn.getAttribute('aria-pressed') === 'true',
        fitMode: getFitMode(),
        resample: getResample(),
        noUpscale: noUpscaleInput.checked,
        format: getFormat(),
        quality: qualitySlider.value,
      };
    },
    applyState(st) {
      resizeEnable.checked = st.resizeEnabled;
      const kindRadio = form.querySelector(`input[name="${prefix}-resizeKind"][value="${st.resizeKind}"]`);
      if (kindRadio) kindRadio.checked = true;
      scaleInput.value = st.scalePct;
      widthInput.value = st.width;
      heightInput.value = st.height;
      aspectLockBtn.setAttribute('aria-pressed', String(st.aspectLocked));
      const fitRadio = form.querySelector(`input[name="${prefix}-fitMode"][value="${st.fitMode}"]`);
      if (fitRadio) fitRadio.checked = true;
      const resampleRadio = form.querySelector(`input[name="${prefix}-resample"][value="${st.resample}"]`);
      if (resampleRadio) resampleRadio.checked = true;
      noUpscaleInput.checked = st.noUpscale;
      const fmtRadio = form.querySelector(`input[name="${prefix}-format"][value="${st.format}"]`);
      if (fmtRadio) fmtRadio.checked = true;
      qualitySlider.value = st.quality;
      syncSliderCss();
      setCollapsed(false);
      emitChange();
    },
    isValid,
    setCollapsed,
    isCollapsed: () => collapsed,
    toggleCollapsed: () => setCollapsed(!collapsed, true),
    triggerDownload: () => {
      if (downloadBtn.getAttribute('aria-disabled') === 'false' && downloadBtn.href) {
        downloadBtn.click();
        return true;
      }
      return false;
    },
    setReferenceDimensions(w, h) {
      refW = w;
      refH = h;
    },
    renderResult(item, sideResult) {
      if (!item) return;
      const origFmt = sideResult.meta?.origFormat || item.file.type.replace('image/', '').toUpperCase() || '';
      const origDims = item.origW ? `${item.origW}×${item.origH}` : '—';
      baseName.textContent = item.file.name;
      baseName.title = item.file.name;
      baseSpecs.textContent = `${origDims}${origFmt ? ` · ${origFmt}` : ''} · ${formatBytes(item.file.size)}`;

      if (sideResult.processing) {
        sizeText.textContent = '...';
        deltaBadge.className = 'delta-meta mono-num is-neutral';
        deltaBadge.textContent = 'در حال پردازش';
        specsText.textContent = '—';
        downloadBtn.setAttribute('aria-disabled', 'true');
        downloadBtn.removeAttribute('href');
        downloadLabel.textContent = 'صبر کنید';
        return;
      }
      if (sideResult.error) {
        sizeText.textContent = 'خطا';
        deltaBadge.className = 'delta-meta mono-num is-larger';
        deltaBadge.textContent = sideResult.error;
        specsText.textContent = '—';
        downloadBtn.setAttribute('aria-disabled', 'true');
        downloadBtn.removeAttribute('href');
        downloadLabel.textContent = 'دانلود';
        return;
      }
      if (sideResult.meta && sideResult.outBlob && sideResult.outUrl) {
        const diffBytes = sideResult.outBlob.size - item.file.size;
        const rounded = Math.round((diffBytes / item.file.size) * 100);
        sizeText.textContent = formatBytes(sideResult.outBlob.size);
        deltaBadge.className = `delta-meta mono-num${rounded > 0 ? ' is-larger' : rounded === 0 ? ' is-neutral' : ''}`;
        deltaBadge.textContent = rounded === 0 ? '0%' : `${rounded > 0 ? '+' : ''}${rounded}%`;
        specsText.textContent = `${sideResult.meta.width}×${sideResult.meta.height} · ${sideResult.meta.format}`;
        downloadBtn.href = sideResult.outUrl;
        downloadBtn.download = sideResult.meta.filename;
        downloadBtn.setAttribute('aria-disabled', 'false');
        downloadLabel.textContent = `دانلود ${sideResult.meta.format}`;
        return;
      }
      sizeText.textContent = formatBytes(item.file.size);
      deltaBadge.className = 'delta-meta mono-num is-neutral';
      deltaBadge.textContent = '0%';
      specsText.textContent = item.origW ? `${item.origW}×${item.origH}` : '—';
      downloadBtn.setAttribute('aria-disabled', 'true');
      downloadBtn.removeAttribute('href');
      downloadLabel.textContent = 'دانلود';
    },
  };
}
