const SECTION_PREFIX = 'gw.section.';
const STATE_PREFIX = 'gw.state.';
const SVG_NS = 'http://www.w3.org/2000/svg';

const deviceNodes = new Map();
const groupNodes = new Map();

function readSectionState(id, fallbackOpen) {
  try {
    const raw = localStorage.getItem(SECTION_PREFIX + id);
    if (raw === null) return fallbackOpen;
    return raw === 'true';
  } catch {
    return fallbackOpen;
  }
}

function writeSectionState(id, isOpen) {
  try {
    localStorage.setItem(SECTION_PREFIX + id, String(isOpen));
  } catch {
    // Ignore storage errors on restricted contexts.
  }
}

function readCachedState(key) {
  try {
    const raw = localStorage.getItem(STATE_PREFIX + key);
    if (!raw) return { color: null, brightness: 100, kelvin: 4000 };
    const parsed = JSON.parse(raw);
    return {
      color: typeof parsed.color === 'string' ? parsed.color : null,
      brightness: Number.isFinite(parsed.brightness) ? parsed.brightness : 100,
      kelvin: Number.isFinite(parsed.kelvin) ? parsed.kelvin : 4000,
    };
  } catch {
    return { color: null, brightness: 100, kelvin: 4000 };
  }
}

function writeCachedState(key, patch) {
  const next = { ...readCachedState(key), ...patch };
  try {
    localStorage.setItem(STATE_PREFIX + key, JSON.stringify(next));
  } catch {
    // Ignore storage errors on restricted contexts.
  }
  return next;
}

function formatNow() {
  return new Date().toLocaleTimeString([], { hour12: false });
}

function setTelemetry(level, summary, errors = []) {
  const badge = document.getElementById('telemetry-badge');
  const timeEl = document.getElementById('telemetry-time');
  const summaryEl = document.getElementById('telemetry-summary');
  const errList = document.getElementById('telemetry-errors');

  badge.className = 'telemetry-badge';
  if (level === 'ok') {
    badge.classList.add('telemetry-ok');
    badge.textContent = 'OK';
  } else if (level === 'warn') {
    badge.classList.add('telemetry-warn');
    badge.textContent = 'WARN';
  } else if (level === 'err') {
    badge.classList.add('telemetry-err');
    badge.textContent = 'ERR';
  } else {
    badge.classList.add('telemetry-idle');
    badge.textContent = 'IDLE';
  }

  timeEl.textContent = formatNow();
  summaryEl.textContent = summary;

  errList.textContent = '';
  if (errors.length > 0) {
    errList.hidden = false;
    for (const msg of errors) {
      const li = document.createElement('li');
      li.textContent = msg;
      errList.appendChild(li);
    }
  } else {
    errList.hidden = true;
  }
}

function createEditGlyph() {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', '0 0 16 16');
  svg.setAttribute('fill', 'currentColor');
  svg.setAttribute('class', 'swatch-glyph');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(SVG_NS, 'path');
  path.setAttribute(
    'd',
    'M12.1 1.9a1.5 1.5 0 0 1 2.1 2.1l-8.4 8.4-3.1.9.9-3.1 8.5-8.3zm-7.4 9-.4 1.4 1.4-.4 7.3-7.3-1-1-7.3 7.3z'
  );
  svg.appendChild(path);
  return svg;
}

function populatePopoverRows(grid, pairs) {
  grid.textContent = '';
  for (const [label, value] of pairs) {
    const k = document.createElement('span');
    k.className = 'meta-key';
    k.textContent = label;
    const v = document.createElement('span');
    v.className = 'meta-val';
    v.textContent = value;
    grid.appendChild(k);
    grid.appendChild(v);
  }
}

function clearSwatchColor(cacheKey, swatch) {
  writeCachedState(cacheKey, { color: null });
  if (!swatch) return;
  swatch.label.classList.add('swatch-unset');
  swatch.label.style.background = '';
  swatch.label.title = 'Pick RGB color';
}

function applySwatchColor(cacheKey, swatch, hex, brightness) {
  const norm = hex.toUpperCase();
  writeCachedState(cacheKey, { color: norm, brightness });
  if (!swatch) return;
  swatch.input.value = `#${norm}`;
  swatch.label.classList.remove('swatch-unset');
  swatch.label.style.background = `#${norm}`;
  swatch.label.title = `Cached RGB #${norm}`;
  if (Number.isFinite(brightness)) {
    swatch.bright.value = String(brightness);
    swatch.brightReadout.textContent = `${brightness}%`;
  }
}

function applyKelvinDisplay(cacheKey, kelvinCtrl, kelvin) {
  writeCachedState(cacheKey, { kelvin });
  if (!kelvinCtrl) return;
  kelvinCtrl.slider.value = String(kelvin);
  kelvinCtrl.readout.textContent = `${kelvin}K`;
}

function buildSwatchControl(cacheKey, onSendColor) {
  const cached = readCachedState(cacheKey);
  const label = document.createElement('label');
  label.className = 'swatch-label';
  label.title = cached.color ? `Cached RGB #${cached.color.toUpperCase()}` : 'Pick RGB color';

  const input = document.createElement('input');
  input.type = 'color';
  input.className = 'swatch-input';
  input.value = cached.color ? `#${cached.color}` : '#ff8000';

  if (cached.color) {
    label.style.background = `#${cached.color}`;
  } else {
    label.classList.add('swatch-unset');
  }

  label.appendChild(input);
  label.appendChild(createEditGlyph());

  const bright = document.createElement('input');
  bright.type = 'range';
  bright.className = 'brightness-slider';
  bright.min = '0';
  bright.max = '100';
  bright.value = String(cached.brightness);
  bright.title = 'Brightness percent';

  const brightReadout = document.createElement('span');
  brightReadout.className = 'readout';
  brightReadout.textContent = `${cached.brightness}%`;

  const swatchRefs = { label, input, bright, brightReadout };

  bright.addEventListener('input', () => {
    brightReadout.textContent = `${bright.value}%`;
  });

  input.addEventListener('change', async () => {
    const hex = input.value.slice(1).toUpperCase();
    const ok = await onSendColor(hex, Number(bright.value));
    if (ok) {
      applySwatchColor(cacheKey, swatchRefs, hex, Number(bright.value));
    }
  });

  bright.addEventListener('change', async () => {
    const current = readCachedState(cacheKey);
    const hex = current.color || input.value.slice(1).toUpperCase();
    const ok = await onSendColor(hex, Number(bright.value));
    if (ok) {
      applySwatchColor(cacheKey, swatchRefs, hex, Number(bright.value));
    }
  });

  const wrap = document.createElement('div');
  wrap.className = 'ctrl-group';
  wrap.appendChild(label);
  wrap.appendChild(bright);
  wrap.appendChild(brightReadout);
  return { wrap, swatchRefs };
}

function buildKelvinControl(cacheKey, onSendWhite) {
  const cached = readCachedState(cacheKey);
  const slider = document.createElement('input');
  slider.type = 'range';
  slider.className = 'kelvin-slider';
  slider.min = '2700';
  slider.max = '6500';
  slider.step = '100';
  slider.value = String(cached.kelvin);
  slider.title = 'White color temperature (2700K to 6500K)';

  const readout = document.createElement('span');
  readout.className = 'readout';
  readout.textContent = `${cached.kelvin}K`;

  slider.addEventListener('input', () => {
    readout.textContent = `${slider.value}K`;
  });

  slider.addEventListener('change', async () => {
    const kelvin = Number(slider.value);
    const ok = await onSendWhite(kelvin);
    if (ok) {
      writeCachedState(cacheKey, { kelvin });
    }
  });

  const wrap = document.createElement('div');
  wrap.className = 'ctrl-group';
  wrap.appendChild(slider);
  wrap.appendChild(readout);
  return { wrap, slider, readout };
}

async function postJson(url, payload) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  return { ok: res.ok, status: res.status, data };
}

function reportGroupResult(endpoint, payload, response) {
  if (!response.ok) {
    setTelemetry('err', `${endpoint} ${JSON.stringify(payload)} -> ${response.data.detail || 'Error'}`);
    return false;
  }
  const results = response.data.results || [];
  const okCount = results.filter((r) => r.ok).length;
  const failures = results
    .filter((r) => !r.ok)
    .map((r) => `${r.mac} (${r.name}): ${r.error || 'failed'} [attempts=${r.attempts}]`);
  const level = failures.length === 0 ? 'ok' : okCount > 0 ? 'warn' : 'err';
  setTelemetry(
    level,
    `${endpoint} ${JSON.stringify(payload)} -> ${okCount}/${results.length} ok`,
    failures
  );
  return okCount > 0;
}

function reportDeviceResult(endpoint, payload, response) {
  if (!response.ok) {
    setTelemetry('err', `${endpoint} ${JSON.stringify(payload)} -> ${response.data.detail || 'Error'}`);
    return false;
  }
  setTelemetry('ok', `${endpoint} -> ${response.data.detail}`);
  return true;
}

function syncMembersAfterGroupCommand(results, mode, value) {
  for (const item of results || []) {
    if (!item.ok) continue;
    const refs = deviceNodes.get(item.mac);
    const key = `device:${item.mac}`;
    if (mode === 'off') {
      clearSwatchColor(key, refs ? refs.swatch : null);
      if (refs) updateDevicePowerBadge(refs.powerBadge, false);
    } else if (mode === 'on') {
      if (refs) updateDevicePowerBadge(refs.powerBadge, true);
    } else if (mode === 'white') {
      clearSwatchColor(key, refs ? refs.swatch : null);
      applyKelvinDisplay(key, refs ? refs.kelvinCtrl : null, value);
    } else if (mode === 'color') {
      applySwatchColor(key, refs ? refs.swatch : null, value.color, value.brightness);
    }
  }
}

function buildGroupCard(group, index) {
  const cacheKey = `group:${group.name}`;
  const card = document.createElement('article');
  card.className = 'card';
  card.dataset.group = group.name;

  const header = document.createElement('div');
  header.className = 'card-header';

  const titleRow = document.createElement('div');
  titleRow.className = 'card-title-row';
  const title = document.createElement('span');
  title.className = 'card-title';
  title.textContent = group.label;
  const sub = document.createElement('span');
  sub.className = 'card-sub';
  sub.textContent = `${group.macs.length} devices`;
  titleRow.appendChild(title);
  titleRow.appendChild(sub);

  const popId = `pop-group-${index}`;
  const moreBtn = document.createElement('button');
  moreBtn.type = 'button';
  moreBtn.className = 'more-btn';
  moreBtn.textContent = '...';
  moreBtn.setAttribute('popovertarget', popId);
  moreBtn.setAttribute('aria-label', `Details for ${group.label}`);

  const popover = document.createElement('div');
  popover.id = popId;
  popover.className = 'meta-popover';
  popover.setAttribute('popover', 'auto');
  const popTitle = document.createElement('h3');
  popTitle.textContent = group.label;
  const popGrid = document.createElement('div');
  popGrid.className = 'meta-grid';
  populatePopoverRows(popGrid, [
    ['Group name', group.name],
    ['Members', String(group.macs.length)],
    ['MAC list', group.macs.join(', ')],
  ]);
  popover.appendChild(popTitle);
  popover.appendChild(popGrid);

  header.appendChild(titleRow);
  header.appendChild(moreBtn);
  header.appendChild(popover);
  card.appendChild(header);

  const controls = document.createElement('div');
  controls.className = 'controls';
  const encoded = encodeURIComponent(group.name);

  let swatch = null;
  const kelvinCtrl = buildKelvinControl(cacheKey, async (kelvin) => {
    const res = await postJson(`/group/${encoded}/white`, { temperature: kelvin });
    const anyOk = reportGroupResult(`/group/${group.name}/white`, { temperature: kelvin }, res);
    if (anyOk) {
      clearSwatchColor(cacheKey, swatch ? swatch.swatchRefs : null);
      syncMembersAfterGroupCommand(res.data.results, 'white', kelvin);
    }
    return anyOk;
  });

  swatch = buildSwatchControl(cacheKey, async (color, brightness) => {
    const res = await postJson(`/group/${encoded}/color`, { color, brightness });
    const anyOk = reportGroupResult(`/group/${group.name}/color`, { color, brightness }, res);
    if (anyOk) {
      syncMembersAfterGroupCommand(res.data.results, 'color', { color, brightness });
    }
    return anyOk;
  });

  const onBtn = document.createElement('button');
  onBtn.type = 'button';
  onBtn.textContent = 'ON';
  onBtn.addEventListener('click', async () => {
    const res = await postJson(`/group/${encoded}/power`, { on: true });
    if (reportGroupResult(`/group/${group.name}/power`, { on: true }, res)) {
      syncMembersAfterGroupCommand(res.data.results, 'on', true);
    }
  });

  const offBtn = document.createElement('button');
  offBtn.type = 'button';
  offBtn.textContent = 'OFF';
  offBtn.addEventListener('click', async () => {
    const res = await postJson(`/group/${encoded}/power`, { on: false });
    if (reportGroupResult(`/group/${group.name}/power`, { on: false }, res)) {
      clearSwatchColor(cacheKey, swatch.swatchRefs);
      syncMembersAfterGroupCommand(res.data.results, 'off', false);
    }
  });

  const warmBtn = document.createElement('button');
  warmBtn.type = 'button';
  warmBtn.textContent = 'Warm';
  warmBtn.addEventListener('click', async () => {
    const res = await postJson(`/group/${encoded}/white`, { temperature: 'warm' });
    if (reportGroupResult(`/group/${group.name}/white`, { temperature: 'warm' }, res)) {
      applyKelvinDisplay(cacheKey, kelvinCtrl, 2700);
      clearSwatchColor(cacheKey, swatch.swatchRefs);
      syncMembersAfterGroupCommand(res.data.results, 'white', 2700);
    }
  });

  const coolBtn = document.createElement('button');
  coolBtn.type = 'button';
  coolBtn.textContent = 'Cool';
  coolBtn.addEventListener('click', async () => {
    const res = await postJson(`/group/${encoded}/white`, { temperature: 'cool' });
    if (reportGroupResult(`/group/${group.name}/white`, { temperature: 'cool' }, res)) {
      applyKelvinDisplay(cacheKey, kelvinCtrl, 6500);
      clearSwatchColor(cacheKey, swatch.swatchRefs);
      syncMembersAfterGroupCommand(res.data.results, 'white', 6500);
    }
  });

  const powerGrp = document.createElement('div');
  powerGrp.className = 'ctrl-group';
  powerGrp.appendChild(onBtn);
  powerGrp.appendChild(offBtn);

  const whiteGrp = document.createElement('div');
  whiteGrp.className = 'ctrl-group';
  whiteGrp.appendChild(warmBtn);
  whiteGrp.appendChild(coolBtn);
  whiteGrp.appendChild(kelvinCtrl.wrap);

  controls.appendChild(powerGrp);
  controls.appendChild(whiteGrp);
  controls.appendChild(swatch.wrap);
  card.appendChild(controls);

  groupNodes.set(group.name, { card, swatch: swatch.swatchRefs, kelvinCtrl });
  return card;
}

function buildDeviceCard(device, index) {
  const cacheKey = `device:${device.mac}`;
  const card = document.createElement('article');
  card.className = 'card';
  card.dataset.mac = device.mac;

  const header = document.createElement('div');
  header.className = 'card-header';

  const titleRow = document.createElement('div');
  titleRow.className = 'card-title-row';
  const title = document.createElement('span');
  title.className = 'card-title';
  title.textContent = device.name;

  const presenceBadge = document.createElement('span');
  presenceBadge.className = 'badge';

  const powerBadge = document.createElement('span');
  powerBadge.className = 'badge';

  titleRow.appendChild(title);
  titleRow.appendChild(presenceBadge);
  titleRow.appendChild(powerBadge);

  const popId = `pop-device-${index}`;
  const moreBtn = document.createElement('button');
  moreBtn.type = 'button';
  moreBtn.className = 'more-btn';
  moreBtn.textContent = '...';
  moreBtn.setAttribute('popovertarget', popId);
  moreBtn.setAttribute('aria-label', `Details for ${device.name}`);

  const popover = document.createElement('div');
  popover.id = popId;
  popover.className = 'meta-popover';
  popover.setAttribute('popover', 'auto');
  const popTitle = document.createElement('h3');
  popTitle.textContent = device.name;
  const popGrid = document.createElement('div');
  popGrid.className = 'meta-grid';
  popover.appendChild(popTitle);
  popover.appendChild(popGrid);

  header.appendChild(titleRow);
  header.appendChild(moreBtn);
  header.appendChild(popover);
  card.appendChild(header);

  const controls = document.createElement('div');
  controls.className = 'controls';
  let swatch = null;
  let kelvinCtrl = null;

  if (device.controllable) {
    const encoded = encodeURIComponent(device.mac);
    kelvinCtrl = buildKelvinControl(cacheKey, async (kelvin) => {
      const res = await postJson(`/white/${encoded}`, { temperature: kelvin });
      const ok = reportDeviceResult(`/white/${device.name}`, { temperature: kelvin }, res);
      if (ok) {
        clearSwatchColor(cacheKey, swatch ? swatch.swatchRefs : null);
      }
      return ok;
    });

    swatch = buildSwatchControl(cacheKey, async (color, brightness) => {
      const res = await postJson('/color', { target: device.mac, color, brightness });
      return reportDeviceResult('/color', { target: device.name, color, brightness }, res);
    });

    const onBtn = document.createElement('button');
    onBtn.type = 'button';
    onBtn.textContent = 'ON';
    onBtn.addEventListener('click', async () => {
      const res = await postJson('/power', { target: device.mac, on: true });
      if (reportDeviceResult('/power', { target: device.name, on: true }, res)) {
        updateDevicePowerBadge(powerBadge, true);
      }
    });

    const offBtn = document.createElement('button');
    offBtn.type = 'button';
    offBtn.textContent = 'OFF';
    offBtn.addEventListener('click', async () => {
      const res = await postJson('/power', { target: device.mac, on: false });
      if (reportDeviceResult('/power', { target: device.name, on: false }, res)) {
        updateDevicePowerBadge(powerBadge, false);
        clearSwatchColor(cacheKey, swatch.swatchRefs);
      }
    });

    const warmBtn = document.createElement('button');
    warmBtn.type = 'button';
    warmBtn.textContent = 'Warm';
    warmBtn.addEventListener('click', async () => {
      const res = await postJson(`/white/${encoded}`, { temperature: 'warm' });
      if (reportDeviceResult(`/white/${device.name}`, { temperature: 'warm' }, res)) {
        applyKelvinDisplay(cacheKey, kelvinCtrl, 2700);
        clearSwatchColor(cacheKey, swatch.swatchRefs);
      }
    });

    const coolBtn = document.createElement('button');
    coolBtn.type = 'button';
    coolBtn.textContent = 'Cool';
    coolBtn.addEventListener('click', async () => {
      const res = await postJson(`/white/${encoded}`, { temperature: 'cool' });
      if (reportDeviceResult(`/white/${device.name}`, { temperature: 'cool' }, res)) {
        applyKelvinDisplay(cacheKey, kelvinCtrl, 6500);
        clearSwatchColor(cacheKey, swatch.swatchRefs);
      }
    });

    const powerGrp = document.createElement('div');
    powerGrp.className = 'ctrl-group';
    powerGrp.appendChild(onBtn);
    powerGrp.appendChild(offBtn);

    const whiteGrp = document.createElement('div');
    whiteGrp.className = 'ctrl-group';
    whiteGrp.appendChild(warmBtn);
    whiteGrp.appendChild(coolBtn);
    whiteGrp.appendChild(kelvinCtrl.wrap);

    controls.appendChild(powerGrp);
    controls.appendChild(whiteGrp);
    controls.appendChild(swatch.wrap);
  } else {
    const scanNote = document.createElement('span');
    scanNote.className = 'card-sub';
    scanNote.textContent = 'Scan-only device';
    controls.appendChild(scanNote);
  }

  card.appendChild(controls);

  const refs = {
    card,
    presenceBadge,
    powerBadge,
    popGrid,
    swatch: swatch ? swatch.swatchRefs : null,
    kelvinCtrl,
  };
  deviceNodes.set(device.mac, refs);
  patchDeviceCard(device);
  return card;
}

function updateDevicePowerBadge(powerBadge, powerState) {
  powerBadge.className = 'badge';
  if (powerState === true) {
    powerBadge.classList.add('badge-power-on');
    powerBadge.textContent = 'on';
    powerBadge.hidden = false;
  } else if (powerState === false) {
    powerBadge.classList.add('badge-power-off');
    powerBadge.textContent = 'off';
    powerBadge.hidden = false;
  } else {
    powerBadge.hidden = true;
  }
}

function patchDeviceCard(device) {
  const refs = deviceNodes.get(device.mac);
  if (!refs) return;

  refs.presenceBadge.className = device.is_present ? 'badge badge-present' : 'badge badge-away';
  refs.presenceBadge.textContent = device.is_present ? 'present' : 'away';

  updateDevicePowerBadge(refs.powerBadge, device.power_state);

  populatePopoverRows(refs.popGrid, [
    ['Canonical name', device.name],
    ['MAC address', device.mac],
    ['Model', device.model],
    ['Location', device.location || '-'],
    ['RSSI', device.last_rssi !== null ? `${device.last_rssi} dBm` : '-'],
    ['Last seen', device.last_seen || 'never'],
  ]);
}

function initSections() {
  for (const details of document.querySelectorAll('details[data-section]')) {
    const id = details.dataset.section;
    details.open = readSectionState(id, true);
    details.addEventListener('toggle', () => {
      writeSectionState(id, details.open);
    });
  }
}

async function pollStatus(manual = false) {
  try {
    const [devRes, healthRes] = await Promise.all([fetch('/devices'), fetch('/health')]);
    if (devRes.ok) {
      const devices = await devRes.json();
      document.getElementById('device-count').textContent = `${devices.length} devices`;
      document.getElementById('lights-count').textContent = String(devices.length);
      for (const dev of devices) {
        patchDeviceCard(dev);
      }
    }
    if (healthRes.ok) {
      const health = await healthRes.json();
      document.getElementById('radio-state').textContent = `Radio: ${health.radio_state}`;
    }
    if (manual) {
      setTelemetry('ok', 'Refreshed device status.');
    }
  } catch (err) {
    setTelemetry('err', `Poll failed: ${err.message}`);
  }
}

async function init() {
  initSections();
  const refreshBtn = document.getElementById('refresh-btn');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', () => {
      pollStatus(true);
    });
  }

  try {
    const [grpRes, devRes, healthRes] = await Promise.all([
      fetch('/groups'),
      fetch('/devices'),
      fetch('/health'),
    ]);
    const groups = grpRes.ok ? await grpRes.json() : [];
    const devices = devRes.ok ? await devRes.json() : [];

    const grpSection = document.getElementById('section-groups');
    const grpList = document.getElementById('groups-list');
    document.getElementById('groups-count').textContent = String(groups.length);
    if (groups.length > 0) {
      grpSection.hidden = false;
      groups.forEach((grp, idx) => grpList.appendChild(buildGroupCard(grp, idx)));
    }

    const lightsList = document.getElementById('lights-list');
    document.getElementById('lights-count').textContent = String(devices.length);
    document.getElementById('device-count').textContent = `${devices.length} devices`;
    devices.forEach((dev, idx) => lightsList.appendChild(buildDeviceCard(dev, idx)));

    if (healthRes.ok) {
      const health = await healthRes.json();
      document.getElementById('radio-state').textContent = `Radio: ${health.radio_state}`;
    }
  } catch (err) {
    setTelemetry('err', `Initial load failed: ${err.message}`);
  }

  setInterval(() => pollStatus(false), 10000);
}

init();
