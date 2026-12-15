(function () {
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));

  const fmtTime = (t) => (t ? String(t).replace('T', ' ').slice(0, 16) : '');

  const BILL_PILL = {
    'Products Ready': 'ok',
    'Needs Agronomist Review': 'warn',
    'Rejected': 'bad',
  };

  const state = {
    role: 'admin',
    actor: '',
    rolesMeta: { roles: ['admin', 'agronomist', 'fpo'], agronomists: [], fpo_operators: [] },
    rolesMetaLoaded: false,
    notifications: { unread_count: 0, items: [] },
    allBills: [],
    allFarmers: [],
    overviewCache: null,
    overviewDirty: true,
    pendingScrollTarget: null,
    selectedImage: null, // { dataUrl, filename, contentType, idempotencyKey }
    fpoPhotoType: 'bill',
    fpoManualTotal: '',
    fpoFulfilMode: 'pickup',
    fpoDeliveryDate: '',
    notifOpen: false,
  };

  function invalidateOverview() {
    state.overviewDirty = true;
  }

  const isHosted = () => typeof location !== 'undefined' && String(location.pathname || '').startsWith('/mock-trust-ai');
  const sessionToken = () => { try { return sessionStorage.getItem('gate0_session_token') || ''; } catch { return ''; } };

  function getHeaders() {
    const h = {};
    if (state.role) h['X-Mock-Role'] = state.role;
    if (state.role !== 'admin' && state.actor) h['X-Mock-Actor'] = state.actor;
    return h;
  }

  async function roleApi(path, body) {
    const headers = getHeaders();
    if (isHosted() && sessionToken()) headers.Authorization = `Bearer ${sessionToken()}`;
    if (body) headers['Content-Type'] = 'application/json';
    const url = (isHosted() ? '/api/mock-trust-ai' : '') + path;
    const r = await fetch(url, body
      ? { method: 'POST', headers, body: JSON.stringify(body) }
      : { headers });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) {
      const err = new Error(j.error || `HTTP ${r.status}`);
      err.status = r.status;
      err.payload = j;
      throw err;
    }
    return j;
  }

  function ensureHeaderUi() {
    const header = document.querySelector('header');
    if (!header || document.getElementById('roleBar')) return;

    const bar = document.createElement('div');
    bar.id = 'roleBar';
    bar.className = 'rolebar';
    bar.innerHTML = `
      <div class="role-tabs" role="tablist" aria-label="Mock Role Panels">
        <button type="button" class="rtab on" data-role="admin">Admin Panel</button>
        <button type="button" class="rtab" data-role="agronomist">Agronomist Panel</button>
        <button type="button" class="rtab" data-role="fpo">FPO Panel</button>
      </div>
      <select id="actorSelect" class="actor-sel" style="display:none" aria-label="Select active user"></select>
      <div class="notif-wrap" id="notifWrap" style="display:none">
        <button type="button" class="bell-btn" id="notifBellBtn" title="Pending bill reviews and assigned escalations">
          <span aria-hidden="true">&#128276;</span>
          <span class="bell-badge" id="notifBadge" style="display:none">0</span>
        </button>
        <div class="notif-menu" id="notifMenu" style="display:none"></div>
      </div>`;

    const modeEl = document.getElementById('mode');
    header.insertBefore(bar, modeEl || null);
    const preBtn = document.getElementById('pretoggle');
    if (preBtn) bar.appendChild(preBtn);

    bar.querySelectorAll('.rtab').forEach((btn) => {
      btn.onclick = () => switchRole(btn.dataset.role);
    });
    const actorSel = document.getElementById('actorSelect');
    actorSel.onchange = () => {
      state.actor = actorSel.value;
      onContextChanged();
    };
    document.getElementById('notifBellBtn').onclick = (e) => {
      e.stopPropagation();
      state.notifOpen = !state.notifOpen;
      renderNotifMenu();
    };
    document.addEventListener('click', (e) => {
      const wrap = document.getElementById('notifWrap');
      if (state.notifOpen && wrap && !wrap.contains(e.target)) {
        state.notifOpen = false;
        renderNotifMenu();
      }
    });
  }

  function injectStyles() {
    if (document.getElementById('panelsCss')) return;
    const st = document.createElement('style');
    st.id = 'panelsCss';
    st.textContent = `
      .rolebar { display:flex; align-items:center; gap:8px; margin-left:8px; flex-wrap:wrap; }
      .role-tabs { display:flex; background:rgba(0,0,0,.22); padding:3px; border-radius:9px; gap:3px; }
      .rtab { background:transparent; color:rgba(255,255,255,.86); height:28px; padding:0 12px; font-size:12px; border-radius:6px; font-weight:600; border:0; }
      .rtab:hover { background:rgba(255,255,255,.14); }
      .rtab.on { background:#fff; color:var(--green); }
      #pretoggle { background:rgba(255,255,255,.16); color:#fff; border:1px solid rgba(255,255,255,.28); height:30px; padding:0 11px; font-size:12px; font-weight:600; border-radius:8px; }
      #pretoggle:hover:not(:disabled) { background:rgba(255,255,255,.25); }
      .actor-sel { background:#fff; color:var(--ink); font-size:12px; height:30px; padding:0 9px; border-radius:8px; border:0; max-width:190px; }
      .notif-wrap { position:relative; }
      .bell-btn { position:relative; background:rgba(255,255,255,.18); color:#fff; height:30px; padding:0 10px; border-radius:8px; font-size:14px; display:flex; align-items:center; gap:4px; border:0; }
      .bell-btn:hover { background:rgba(255,255,255,.28); }
      .bell-badge { background:#d92d20; color:#fff; font-size:11px; font-weight:700; min-width:18px; height:18px; line-height:18px; text-align:center; border-radius:99px; padding:0 5px; }
      .notif-menu { position:absolute; right:0; top:calc(100% + 6px); width:340px; max-height:400px; overflow-y:auto; background:#fff; color:var(--ink); border:1px solid var(--line); border-radius:10px; box-shadow:0 12px 30px rgba(0,0,0,.18); z-index:99; padding:8px; display:grid; gap:6px; }
      .notif-item { text-align:left; width:100%; height:auto; background:#fafcfb; color:var(--ink); border:1px solid var(--line); border-radius:8px; padding:9px 11px; display:grid; gap:3px; font-weight:400; justify-content:start; white-space:normal; }
      .notif-item:hover { background:#eef5f0; border-color:var(--green); }
      .bill-card.pending-rev { border-left:4px solid #d99a00; }
      .bill-card.ready { border-left:4px solid var(--green); }
      .bill-item { border:1px solid var(--line); border-radius:9px; padding:12px; margin-top:10px; background:#fcfdfb; }
      .bill-item.highlight, #fpoBillSlot.highlight .visit { outline:2px solid var(--blue); background:#f0f6fc; }
      .bill-grid { display:grid; grid-template-columns:220px 1fr; gap:14px; align-items:start; margin-top:10px; }
      @media (max-width:860px) { .bill-grid { grid-template-columns:1fr; } }
      .bill-img { width:100%; max-height:260px; object-fit:contain; border:1px solid var(--line); border-radius:8px; background:#f5f6f3; }
      .bill-preview { max-width:220px; max-height:160px; object-fit:contain; border:1px solid var(--line); border-radius:8px; margin-top:8px; display:block; }
      .wa-badge { display:inline-block; font-size:12px; padding:3px 9px; border-radius:99px; background:#eef5f0; color:#1f4e2a; border:1px solid #c3dec9; }
      .wa-badge.queued { background:#fff6e5; color:#7a4f00; border-color:#f2d18a; font-weight:600; }
      .call-transcript { background:#f6f8fa; border:1px solid var(--line); border-radius:8px; padding:10px 12px; margin-top:8px; font-size:12px; white-space:pre-wrap; line-height:1.45; }
      .drift-warn { background:#fff5f5; border:1px solid #f0b9b4; color:#8b1e28; border-radius:8px; padding:9px 11px; font-size:12px; margin-top:8px; }
      .overview-table { width:100%; border-collapse:collapse; font-size:12px; margin-top:8px; }
      .overview-table th, .overview-table td { padding:7px 8px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }
      .overview-row { cursor:pointer; }
      .overview-row:hover { background:#f5f8f5; }
      .seg-row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-top:8px; }
    `;
    document.head.appendChild(st);
  }

  function syncRoleControls() {
    document.querySelectorAll('#roleBar .rtab').forEach((b) => {
      b.classList.toggle('on', b.dataset.role === state.role);
    });
    const sel = document.getElementById('actorSelect');
    const bell = document.getElementById('notifWrap');
    const addBtn = document.getElementById('addtoggle');
    const addForm = document.getElementById('addform');
    const preBtn = document.getElementById('pretoggle');

    if (state.role === 'agronomist') {
      const list = state.rolesMeta.agronomists || [];
      if (!list.includes(state.actor)) state.actor = list[0] || '';
      sel.innerHTML = list.map((a) => `<option value="${esc(a)}" ${a === state.actor ? 'selected' : ''}>${esc(a)}</option>`).join('');
      sel.style.display = list.length ? 'inline-block' : 'none';
      bell.style.display = 'inline-block';
      if (preBtn) preBtn.style.display = 'none';
      if (addBtn) addBtn.style.display = 'none';
      if (addForm) addForm.classList.remove('open');
    } else if (state.role === 'fpo') {
      const list = state.rolesMeta.fpo_operators || [];
      if (!list.includes(state.actor)) state.actor = list[0] || '';
      sel.innerHTML = list.map((o) => `<option value="${esc(o)}" ${o === state.actor ? 'selected' : ''}>${esc(o)}</option>`).join('');
      sel.style.display = list.length ? 'inline-block' : 'none';
      bell.style.display = 'inline-block';
      if (preBtn) preBtn.style.display = 'none';
      if (addBtn) addBtn.style.display = 'none';
      if (addForm) addForm.classList.remove('open');
    } else {
      sel.style.display = 'none';
      bell.style.display = 'none';
      state.notifOpen = false;
      if (preBtn) preBtn.style.display = 'inline-block';
      if (addBtn) addBtn.style.display = 'inline-block';
    }
  }

  async function switchRole(nextRole) {
    state.role = nextRole || 'admin';
    state.selectedImage = null;
    state.overviewDirty = true;
    await loadRolesMeta();
    syncRoleControls();
    await onContextChanged();
  }

  async function onContextChanged() {
    if (typeof window.resetSelection === 'function') window.resetSelection();
    window._lastFarmer = null;
    const detail = document.getElementById('detail');
    if (detail) detail.innerHTML = '<div class="empty">Choose a farmer.</div>';
    await loadNotifications();
    if (typeof window.loadList === 'function') {
      await window.loadList();
    }
  }

  async function loadRolesMeta(force = false) {
    if (state.rolesMetaLoaded && !force) return state.rolesMeta;
    try {
      const meta = await roleApi('/api/roles');
      state.rolesMeta = meta;
      state.rolesMetaLoaded = true;
      const dlEl = document.getElementById('fpoOperatorsList');
      if (dlEl) {
        dlEl.innerHTML = (meta.fpo_operators || []).map((o) => `<option value="${esc(o)}">`).join('');
      }
      syncRoleControls();
    } catch (_) {
      // keep defaults if endpoint not ready
    }
    return state.rolesMeta;
  }

  async function loadNotifications() {
    if (state.role !== 'agronomist' && state.role !== 'fpo') {
      state.notifications = { unread_count: 0, items: [] };
      renderNotifBadge();
      return;
    }
    try {
      state.notifications = await roleApi('/api/notifications');
    } catch (_) {
      state.notifications = { unread_count: 0, items: [] };
    }
    renderNotifBadge();
    if (state.notifOpen) renderNotifMenu();
  }

  function renderNotifBadge() {
    const badge = document.getElementById('notifBadge');
    if (!badge) return;
    const n = Number(state.notifications.unread_count || 0);
    badge.textContent = String(n);
    badge.style.display = n > 0 ? 'inline-block' : 'none';
  }

  function renderNotifMenu() {
    const menu = document.getElementById('notifMenu');
    if (!menu) return;
    if (!state.notifOpen) {
      menu.style.display = 'none';
      return;
    }
    const items = state.notifications.items || [];
    menu.style.display = 'grid';
    menu.innerHTML = `<div class="row" style="justify-content:space-between;padding:2px 4px">
        <b style="font-size:12px">Notifications (${items.length})</b>
        <span class="muted" style="font-size:11px">${esc(state.actor || 'All')}</span>
      </div>` + (items.length ? items.map((n, idx) => {
        const pillClass = n.kind === 'bill_review'
          ? 'warn'
          : ((n.kind === 'fpo_advisory_approved' || n.kind === 'bill_call_placed') ? 'ok' : 'bad');
        const pillText = n.kind === 'bill_review'
          ? 'Bill Escalated'
          : (n.kind === 'fpo_advisory_approved' ? 'Approved Advisory'
            : (n.kind === 'fpo_bill_rejected' ? 'Bill Rejected'
              : (n.kind === 'bill_call_placed' ? 'Call Placed'
                : (n.kind === 'bill_call_unacknowledged' ? 'Not Acknowledged' : 'Escalation'))));
        return `<button type="button" class="notif-item" data-nidx="${idx}">
          <div class="row" style="justify-content:space-between">
            <span class="pill ${pillClass}">${pillText}</span>
            <span class="muted" style="font-size:11px">${esc(fmtTime(n.created_at))}</span>
          </div>
          <div style="font-size:13px;font-weight:600">${esc(n.farmer_name || n.farmer_id)}</div>
          <div class="muted" style="font-size:12px">${esc(n.title || '')}${n.message ? ' — ' + esc(n.message) : ''}</div>
          ${n.action_label ? `<div style="font-size:11px;font-weight:600;color:${(n.kind === 'fpo_bill_rejected' || n.kind === 'bill_call_unacknowledged') ? '#8b1e28' : '#0f766e'}">${esc(n.action_label)} for this farmer →</div>` : ''}
          ${n.whatsapp_reminder && n.whatsapp_reminder.status_note ? `<div style="font-size:11px;color:#7a4f00">${esc(n.whatsapp_reminder.status_note)}</div>` : ''}
        </button>`;
      }).join('') : '<div class="muted" style="padding:8px;font-size:12px">No pending notifications.</div>');

    menu.querySelectorAll('.notif-item').forEach((btn) => {
      btn.onclick = async () => {
        const item = items[Number(btn.dataset.nidx)];
        if (!item) return;
        state.notifOpen = false;
        renderNotifMenu();
        if ((item.kind === 'bill_call_placed' || item.kind === 'bill_call_unacknowledged') && item.id) {
          try { await roleApi(`/api/notifications/${encodeURIComponent(item.id)}/ack`, {}); } catch (_) {}
        }
        state.pendingScrollTarget = (item.kind === 'fpo_advisory_approved' || item.kind === 'fpo_bill_rejected')
          ? 'fpoBillSlot'
          : (item.bill_id ? `bill-${item.bill_id}` : (item.case_id ? `case-${item.case_id}` : null));
        if (typeof window.show === 'function') {
          await window.show(item.farmer_id);
        }
      };
    });
  }

  function renderWhatsAppBadge(rem) {
    if (!rem) return '';
    const isQueued = rem.status === 'queued';
    const note = rem.status_note || (isQueued
      ? 'WhatsApp reminder queued · awaiting sender setup'
      : `WhatsApp reminder: ${rem.status}`);
    return `<span class="wa-badge ${isQueued ? 'queued' : ''}">${esc(note)}</span>`;
  }

  function renderCallBox(call, b) {
    if (!call) return '';
    const informed = call.informed !== false;
    const ack = call.acknowledged !== false;
    const fup = b && b.delivery_followup;
    let fupHtml = '';
    if (fup) {
      const fupPill = fup.status === 'completed' ? 'ok' : (fup.status === 'rescheduled' ? 'warn' : 'info');
      const fupText = fup.status === 'completed'
        ? `Delivered · Advisory usage explained (${esc(fup.last_call_id || 'Done')})`
        : (fup.status === 'rescheduled'
          ? `Not delivered yet · Retry #${esc((fup.attempt_count || 0) + 1)} scheduled (+6h at ${esc(fmtTime(fup.due_at))})`
          : `Scheduled 12h check (${esc(fmtTime(fup.due_at))})`);
      const bid = esc(b.bill_id);
      const demoBtns = fup.status !== 'completed' ? `<div class="row" style="margin-top:6px">
        <button type="button" class="sm ghost bill-fup-btn" data-bid="${bid}" data-deliv="1">Simulate Call: Delivered → Explain Advisory</button>
        <button type="button" class="sm ghost bill-fup-btn" data-bid="${bid}" data-deliv="0">Simulate Call: Not Delivered (+6h)</button>
        <span id="bill-fup-msg-${bid}" class="msg"></span>
      </div>` : '';
      fupHtml = `<div style="margin-top:6px;padding-top:6px;border-top:1px dashed var(--line)">
        <b>12h Delivery &amp; Usage Check:</b> <span class="pill ${fupPill}">${esc(fupText)}</span>
        ${demoBtns}
      </div>`;
    }
    return `<div class="call-transcript">
      <div style="display:flex;justify-content:space-between;gap:8px;margin-bottom:4px">
        <b>Farmer Call (${esc(call.call_id)})</b>
        <span class="pill ${ack ? 'ok' : 'bad'}">${esc(call.outcome || (ack ? 'Completed' : 'Not Acknowledged'))}</span>
      </div>
      <div style="font-size:12px;line-height:1.6">
        <div><b>Product details informed to farmer:</b> ${informed ? 'Yes' : 'No (call not connected)'}</div>
        <div><b>Farmer acknowledged:</b> <span class="pill ${ack ? 'ok' : 'bad'}">${ack ? 'Yes' : 'No'}</span>${call.ack_note ? ` <span class="muted">· ${esc(call.ack_note)}</span>` : ''}</div>
        ${fupHtml}
      </div>
      <div class="muted" style="font-size:11px;margin-top:4px">Full transcript and call details are available in Call Logs.</div>
    </div>`;
  }

  function renderApprovedItemsSummary(items) {
    if (!items || !items.length) return '<span class="muted">None</span>';
    return `<ul style="margin:4px 0 0 18px;padding:0;font-size:12px">${items.map((it) =>
      `<li><b>${esc(it.product)}</b> — ${esc(it.quantity ?? '')} ${esc(it.unit || '')}</li>`
    ).join('')}</ul>`;
  }

  function renderReviewHistory(history) {
    if (!history || !history.length) return '';
    return `<details class="cmeta" style="margin-top:8px">
      <summary>Review &amp; Approval History (${history.length})</summary>
      <div class="audit-list">${history.map((h) => `<div class="audit-item">
        <div><b>${esc(h.status || h.action || '')}</b> <span class="muted">(${esc(h.actor || '')})</span>
          <div>${esc(h.reason || (Array.isArray(h.reasons) ? h.reasons.join('; ') : ''))}</div></div>
        <span class="muted" style="font-size:11px;white-space:nowrap">${esc(fmtTime(h.at))}</span>
      </div>`).join('')}</div>
    </details>`;
  }

  function renderReadOnlyBill(b, showApprovalOwnerNote, f, hideCallTranscript) {
    const ext = b.extracted || {};
    const rxVer = f && f.prescription ? f.prescription.version : '';
    const ful = b.fulfilment_mode === 'delivery'
      ? `Delivery${b.delivery_date ? ' by ' + esc(b.delivery_date) : ' (date not set)'}`
      : 'Pickup at FPO';
    return `<div class="bill-item" id="bill-${esc(b.bill_id)}">
      <div class="row" style="justify-content:space-between">
        <div class="row">
          <b>${esc(b.bill_id)}</b>
          <span class="pill ${BILL_PILL[b.status] || 'info'}">${esc(b.status)}</span>
          <span class="pill info">${b.photo_type === 'products' ? 'Products photo' : 'Bill photo'}</span>
          <span class="muted" style="font-size:12px">Advisory ${esc(b.advisory_id)} v${esc(b.advisory_version)} · ${ful}</span>
        </div>
        <span class="muted" style="font-size:11px">Saved ${esc(fmtTime(b.created_at))}</span>
      </div>
      ${b.version_changed ? `<div class="drift-warn">Advisory version changed after this bill was saved (captured at v${esc(b.advisory_version)}${rxVer !== '' ? ' → current v' + esc(rxVer) : ''}).</div>` : ''}
      <div style="margin-top:6px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        ${renderWhatsAppBadge(b.whatsapp_reminder) || (b.status === 'Needs Agronomist Review' ? '<span class="wa-badge">In-app notified · 6h WhatsApp timer active</span>' : '')}
        ${showApprovalOwnerNote && b.status === 'Needs Agronomist Review'
          ? `<span class="muted" style="font-size:12px">Bill approval belongs to assigned agronomist (<b>${esc(b.assigned_agronomist)}</b>).</span>`
          : ''}
      </div>
      <div class="bill-grid">
        <div>
          ${b.image_data_url ? `<img class="bill-img" src="${esc(b.image_data_url)}" alt="Original FPO bill ${esc(b.bill_id)}">` : '<div class="muted">No image</div>'}
          <div class="muted" style="font-size:11px;margin-top:4px">${esc(b.image_mime || '')}</div>
        </div>
        <div>
          ${(b.review_reasons || []).length ? `<div style="font-size:12px;color:#8b1e28;margin-bottom:6px"><b>Review reasons:</b> ${b.review_reasons.map(esc).join('; ')}</div>` : ''}
          <div style="font-size:12px"><b>${b.photo_type === 'products' ? 'Extracted from products photo:' : 'Extracted from OCR:'}</b> Total ${ext.total_cost != null ? 'Rs ' + esc(ext.total_cost) : (b.photo_type === 'products' ? 'optional' : 'missing')} · Items: ${renderApprovedItemsSummary(ext.items || [])}</div>
          ${b.status === 'Rejected'
            ? `<div class="drift-warn"><b>Rejected by ${esc(b.approved_by || b.assigned_agronomist)}</b> on ${esc(fmtTime(b.approved_at))}${b.approval_reason ? ' · Reason: ' + esc(b.approval_reason) : ''}</div>`
            : `<div style="font-size:12px;margin-top:6px"><b>Approved details:</b> Total ${b.total_cost != null ? 'Rs ' + esc(b.total_cost) : (b.photo_type === 'products' ? 'not set' : '-')} ${renderApprovedItemsSummary(b.approved_items || [])}</div>${b.approved_by ? `<div class="muted" style="font-size:12px;margin-top:6px">Approved by <b>${esc(b.approved_by)}</b> on ${esc(fmtTime(b.approved_at))}${b.approval_reason ? ' · Reason: ' + esc(b.approval_reason) : ''}</div>` : ''}`}
          ${hideCallTranscript ? '' : renderCallBox(b.simulated_call, b)}
          ${renderReviewHistory(b.review_history)}
        </div>
      </div>
    </div>`;
  }

  function renderAgronomistEditableBill(b, f) {
    const ext = b.extracted || {};
    const rxVer = f && f.prescription ? f.prescription.version : '';
    const rxItems = (f.prescription && f.prescription.items) ? f.prescription.items : [];
    const prefillItems = (ext.items && ext.items.length)
      ? ext.items
      : rxItems.map((it) => ({ product: it.product || '', quantity: it.purchase_quantity ?? '', unit: it.purchase_unit || '' }));
    if (!prefillItems.length) prefillItems.push({ product: '', quantity: '', unit: '' });
    const bid = esc(b.bill_id);

    return `<div class="bill-item" id="bill-${bid}">
      <div class="row" style="justify-content:space-between">
        <div class="row">
          <b>${bid}</b>
          <span class="pill warn">${esc(b.status)}</span>
          <span class="pill info">${b.photo_type === 'products' ? 'Products photo' : 'Bill photo'}</span>
          <span class="muted" style="font-size:12px">Saved against ${esc(b.advisory_id)} v${esc(b.advisory_version)} by ${esc(b.fpo_operator || 'FPO')}</span>
        </div>
        <span class="muted" style="font-size:11px">${esc(fmtTime(b.created_at))}</span>
      </div>
      <div style="margin-top:6px">${renderWhatsAppBadge(b.whatsapp_reminder) || '<span class="wa-badge">In-app notified · 6h WhatsApp timer active</span>'}</div>
      ${(b.review_reasons || []).length ? `<div class="drift-warn"><b>Needs review because:</b> ${b.review_reasons.map(esc).join('; ')}</div>` : ''}
      ${b.version_changed ? `<div class="drift-warn">
        <b>Advisory changed while bill was pending!</b> Captured at v${esc(b.advisory_version)}${rxVer !== '' ? `, current advisory is v${esc(rxVer)}` : ''}.
        <label style="display:flex;gap:6px;align-items:center;margin-top:6px">
          <input type="checkbox" id="ack-drift-${bid}"> Acknowledge advisory version change and proceed
        </label>
      </div>` : ''}
      <div class="bill-grid">
        <div>
          ${b.image_data_url ? `<img class="bill-img" src="${esc(b.image_data_url)}" alt="Original FPO bill ${bid}">` : '<div class="muted">No image</div>'}
        </div>
        <div>
          <div style="font-size:12px;font-weight:600;margin-bottom:4px">Escalated Bill — Rewrite / Correct Bill Contents &amp; Trigger Call</div>
          ${b.raw_ocr_text ? `<details class="cmeta" style="margin-bottom:6px"><summary>Raw OCR text</summary><pre style="margin:4px 0;white-space:pre-wrap;font-size:11px;background:#f8faf9;padding:6px;border-radius:6px;border:1px solid var(--line)">${esc(b.raw_ocr_text)}</pre></details>` : ''}
          <table><thead><tr><th>Product</th><th>Qty</th><th>Unit</th></tr></thead>
            <tbody id="bill-rows-${bid}">
              ${prefillItems.map((it) => `<tr class="bill-row-inp">
                <td><input data-bk="product" value="${esc(it.product || '')}" style="width:100%"></td>
                <td><input data-bk="quantity" value="${esc(it.quantity ?? '')}" style="width:90px"></td>
                <td><input data-bk="unit" value="${esc(it.unit || '')}" style="width:80px"></td>
              </tr>`).join('')}
            </tbody>
          </table>
          <div class="row" style="margin-top:8px">
            <button type="button" class="ghost sm bill-add-row" data-bid="${bid}">+ Item</button>
            <label style="font-size:12px">Total (Rs) <input id="bill-total-${bid}" value="${esc(ext.total_cost ?? b.total_cost ?? '')}" style="width:110px"></label>
            <label style="font-size:12px">Fulfilment
              <select id="bill-mode-${bid}" class="bill-mode-sel" data-bid="${bid}">
                <option value="pickup" ${b.fulfilment_mode !== 'delivery' ? 'selected' : ''}>Pickup</option>
                <option value="delivery" ${b.fulfilment_mode === 'delivery' ? 'selected' : ''}>Delivery</option>
              </select>
            </label>
            <input type="date" id="bill-ddate-${bid}" value="${esc(b.delivery_date || '')}" style="display:${b.fulfilment_mode === 'delivery' ? 'inline-block' : 'none'}">
          </div>
          <div class="row" style="margin-top:8px">
            <input id="bill-reason-${bid}" placeholder="Note / reason (required for mismatch approval or bill rejection)" style="flex:1;min-width:240px">
            <button type="button" class="bill-approve-btn" data-bid="${bid}">Approve &amp; Trigger Call</button>
            <button type="button" class="btn-danger bill-reject-btn" data-bid="${bid}">Reject Bill</button>
          </div>
          <div id="bill-msg-${bid}" class="msg"></div>
          ${renderReviewHistory(b.review_history)}
        </div>
      </div>
    </div>`;
  }

  async function renderAdminOverview(slot, force = false) {
    if (!slot || state.role !== 'admin') {
      if (slot) slot.innerHTML = '';
      return;
    }
    try {
      if (force || state.overviewDirty || !state.overviewCache) {
        state.overviewCache = await roleApi('/api/admin/overview');
        state.overviewDirty = false;
      }
      const { farmers = [], bills = [], cases_by_farmer: casesByFarmer = {} } = state.overviewCache || {};
      state.allFarmers = farmers;
      state.allBills = bills;
      const byFarmer = {};
      bills.forEach((b) => {
        byFarmer[b.farmer_id] = byFarmer[b.farmer_id] || [];
        byFarmer[b.farmer_id].push(b);
      });
      const pendingCount = bills.filter((b) => b.status === 'Needs Agronomist Review').length;
      slot.innerHTML = `<div class="card" style="margin-bottom:14px">
        <div class="cardhead">
          <h3>Admin Overview — All Farmers, Cases &amp; FPO Bills</h3>
          <div class="row">
            <span class="pill ${pendingCount ? 'warn' : 'ok'}">${pendingCount ? `${pendingCount} bill(s) awaiting agronomist review` : `${bills.length} bill(s) recorded`}</span>
            <button type="button" class="ghost sm" id="adminPreBtn">Pre-onboarding · Soil tests</button>
          </div>
        </div>
        <table class="overview-table">
          <thead><tr><th>Farmer</th><th>Agronomist</th><th>FPO</th><th>Cases</th><th>FPO Bills</th></tr></thead>
          <tbody>${farmers.map((f) => {
            const fb = byFarmer[f.farmer_id] || [];
            const fc = casesByFarmer[f.farmer_id];
            const openCnt = Array.isArray(fc) ? fc.filter((c) => !['S04', 'S14'].includes(c.call_state || '')).length : 0;
            const totalCnt = Array.isArray(fc) ? fc.length : 0;
            const caseSummary = fc === null
              ? '<span class="muted">Offline</span>'
              : (totalCnt ? `<span class="pill ${openCnt ? 'warn' : 'ok'}">${openCnt} open / ${totalCnt} total</span>` : '<span class="muted">None</span>');
            const billSummary = fb.length
              ? fb.map((b) => `<span class="pill ${BILL_PILL[b.status] || 'info'}">${esc(b.bill_id)}: ${esc(b.status)}</span>`).join(' ')
              : '<span class="muted">No bills</span>';
            return `<tr class="overview-row" data-fid="${esc(f.farmer_id)}">
              <td><b>${esc(f.name)}</b> <span class="muted">(${esc(f.farmer_id)})</span><br><span class="muted">${esc(f.village)} · ${esc(f.crop)}</span></td>
              <td>${esc(f.agronomist || 'Unassigned')}</td>
              <td>${esc(f.fpo_operator || 'No FPO')}</td>
              <td>${caseSummary}</td>
              <td>${billSummary}</td>
            </tr>`;
          }).join('')}</tbody>
        </table>
      </div>`;
      const adminPreBtn = document.getElementById('adminPreBtn');
      if (adminPreBtn) {
        adminPreBtn.onclick = () => {
          if (typeof window.showPre === 'function') window.showPre();
        };
      }
      slot.querySelectorAll('.overview-row').forEach((tr) => {
        tr.onclick = () => {
          if (typeof window.show === 'function') window.show(tr.dataset.fid);
        };
      });
    } catch (e) {
      slot.innerHTML = `<div class="card" style="margin-bottom:14px"><span class="muted">Admin overview unavailable: ${esc(e.message)}</span></div>`;
    }
  }

  function renderAdminReassign(slot, f) {
    if (!slot || state.role !== 'admin') {
      if (slot) slot.innerHTML = '';
      return;
    }
    const agros = state.rolesMeta.agronomists || [];
    const cur = f.team && f.team.agronomist ? f.team.agronomist : '';
    const opts = agros.map((a) => `<option value="${esc(a)}" ${a === cur ? 'selected' : ''}>${esc(a)}</option>`).join('');
    slot.innerHTML = `<div class="visit">
      <div class="cardhead">
        <h3>Admin · Farmer Assignment</h3>
        <span class="muted" style="font-size:12px">Current agronomist: <b>${esc(cur || 'Unassigned')}</b> · FPO: <b>${esc((f.team && f.team.fpo_operator) || 'None')}</b></span>
      </div>
      <div class="row">
        <select id="adminReassignAgro">${opts}</select>
        <input id="adminReassignReason" placeholder="Reassignment reason (optional)" style="flex:1;min-width:200px">
        <button type="button" id="adminReassignBtn">Reassign Agronomist</button>
        <span id="adminReassignMsg" class="msg"></span>
      </div>
    </div>`;
    document.getElementById('adminReassignBtn').onclick = async () => {
      const msg = document.getElementById('adminReassignMsg');
      msg.textContent = 'Reassigning…';
      try {
        await roleApi(`/api/farmers/${encodeURIComponent(f.farmer_id)}/reassign`, {
          agronomist: document.getElementById('adminReassignAgro').value,
          reason: document.getElementById('adminReassignReason').value || 'Reassigned by Admin',
        });
        invalidateOverview();
        if (typeof window.refresh === 'function') await window.refresh();
      } catch (e) {
        msg.textContent = e.message;
      }
    };
  }

  function renderFpoBillPanel(slot, f) {
    if (!slot) return;
    if (state.role !== 'fpo') {
      slot.innerHTML = '';
      return;
    }
    const bills = f.bills || [];
    const rx = f.prescription || {};
    const selImg = state.selectedImage;
    const isProductsPhoto = state.fpoPhotoType === 'products';
    slot.innerHTML = `<div class="visit" style="border-color:#0f766e">
      <div class="cardhead">
        <h3>FPO Bill / Products</h3>
        <span class="muted" style="font-size:12px">Operator: <b>${esc(state.actor || (f.team && f.team.fpo_operator) || 'FPO')}</b> · Advisory ${esc(rx.prescription_id || 'none')} v${esc(rx.version || 0)} (${esc(rx.status || 'draft')})</span>
      </div>
      <p>Upload either the <b>FPO store bill</b> or a <b>photo of the products</b> prepared for <b>${esc(f.name)}</b>. Matching photos move to <b>Products Ready</b> and trigger the farmer call automatically; unclear or mismatched photos route to <b>${esc((f.team && f.team.agronomist) || 'Agronomist')}</b> for review.</p>
      <div class="seg-row" style="margin-bottom:8px">
        <span style="font-size:12px;font-weight:600">Photo type:</span>
        <label style="font-size:13px;display:flex;gap:4px;align-items:center">
          <input type="radio" name="fpoPhotoType" value="bill" ${!isProductsPhoto ? 'checked' : ''}> Bill photo (receipt)
        </label>
        <label style="font-size:13px;display:flex;gap:4px;align-items:center">
          <input type="radio" name="fpoPhotoType" value="products" ${isProductsPhoto ? 'checked' : ''}> Products photo (bottles / bags)
        </label>
      </div>
      <input type="file" id="fpoCameraInput" accept="image/*" capture="environment" style="display:none">
      <input type="file" id="fpoUploadInput" accept="image/png,image/jpeg,image/webp" style="display:none">
      <div class="seg-row">
        <button type="button" class="btn-teal" id="fpoTakePhotoBtn">Take Photo</button>
        <button type="button" class="ghost" id="fpoUploadImgBtn">Upload Image</button>
        <span class="muted" id="fpoImgMeta" style="font-size:12px">${selImg ? `${esc(selImg.filename)} ready` : 'PNG, JPEG or WEBP up to 5 MB'}</span>
      </div>
      ${selImg ? `<img class="bill-preview" src="${esc(selImg.dataUrl)}" alt="Selected bill preview">` : ''}
      <div class="seg-row" style="margin-top:10px">
        <span style="font-size:12px;font-weight:600">Fulfilment:</span>
        <label style="font-size:13px;display:flex;gap:4px;align-items:center">
          <input type="radio" name="fpoFulfil" value="pickup" ${state.fpoFulfilMode !== 'delivery' ? 'checked' : ''}> Pickup
        </label>
        <label style="font-size:13px;display:flex;gap:4px;align-items:center">
          <input type="radio" name="fpoFulfil" value="delivery" ${state.fpoFulfilMode === 'delivery' ? 'checked' : ''}> Delivery
        </label>
        <label id="fpoDateWrap" style="display:${state.fpoFulfilMode === 'delivery' ? 'flex' : 'none'};font-size:12px;gap:6px;align-items:center">
          Delivery date <input type="date" id="fpoDeliveryDate" value="${esc(state.fpoDeliveryDate || '')}">
        </label>
        <label id="fpoManualTotWrap" style="display:${isProductsPhoto ? 'flex' : 'none'};font-size:12px;gap:6px;align-items:center">
          Bill total (Rs, optional) <input type="number" min="0" step="0.01" id="fpoManualTotal" value="${esc(state.fpoManualTotal || '')}" placeholder="Optional" style="width:110px">
        </label>
      </div>
      <div class="row" style="margin-top:10px">
        <button type="button" id="fpoSaveBillBtn">${isProductsPhoto ? 'Save Products Photo' : 'Save Bill'}</button>
        <span id="fpoBillMsg" class="msg"></span>
      </div>
      ${bills.length ? `<div style="margin-top:14px"><b style="font-size:13px">Saved FPO Bills (${bills.length})</b>${bills.map((b) => renderReadOnlyBill(b, false, f, true)).join('')}</div>` : ''}
    </div>`;

    const handleFile = (file) => {
      const msg = document.getElementById('fpoBillMsg');
      msg.textContent = '';
      if (!file) return;
      const okTypes = ['image/png', 'image/jpeg', 'image/webp'];
      if (!okTypes.includes(file.type)) {
        msg.textContent = 'Unsupported image format. Please choose PNG, JPEG, or WEBP.';
        return;
      }
      if (file.size > 5 * 1024 * 1024) {
        msg.textContent = 'Image exceeds the 5 MB limit.';
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        state.selectedImage = {
          dataUrl: String(reader.result || ''),
          filename: file.name || 'bill.png',
          contentType: file.type || 'image/png',
          idempotencyKey: `bill-${f.farmer_id}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        };
        renderFpoBillPanel(slot, f);
      };
      reader.readAsDataURL(file);
    };

    document.getElementById('fpoTakePhotoBtn').onclick = () => document.getElementById('fpoCameraInput').click();
    document.getElementById('fpoUploadImgBtn').onclick = () => document.getElementById('fpoUploadInput').click();
    document.getElementById('fpoCameraInput').onchange = (e) => handleFile(e.target.files && e.target.files[0]);
    document.getElementById('fpoUploadInput').onchange = (e) => handleFile(e.target.files && e.target.files[0]);

    slot.querySelectorAll('input[name="fpoPhotoType"]').forEach((r) => {
      r.onchange = () => {
        if (r.checked) state.fpoPhotoType = r.value;
        const isProd = state.fpoPhotoType === 'products';
        const totWrap = document.getElementById('fpoManualTotWrap');
        if (totWrap) totWrap.style.display = isProd ? 'flex' : 'none';
        const saveBtn = document.getElementById('fpoSaveBillBtn');
        if (saveBtn) saveBtn.textContent = isProd ? 'Save Products Photo' : 'Save Bill';
      };
    });
    const manTotInput = document.getElementById('fpoManualTotal');
    if (manTotInput) {
      manTotInput.oninput = () => { state.fpoManualTotal = manTotInput.value; };
    }
    slot.querySelectorAll('input[name="fpoFulfil"]').forEach((r) => {
      r.onchange = () => {
        if (r.checked) state.fpoFulfilMode = r.value;
        const wrap = document.getElementById('fpoDateWrap');
        if (wrap) wrap.style.display = state.fpoFulfilMode === 'delivery' ? 'flex' : 'none';
      };
    });
    const ddateInput = document.getElementById('fpoDeliveryDate');
    if (ddateInput) {
      ddateInput.onchange = () => { state.fpoDeliveryDate = ddateInput.value; };
    }

    document.getElementById('fpoSaveBillBtn').onclick = async () => {
      const msg = document.getElementById('fpoBillMsg');
      if (!state.selectedImage) {
        msg.textContent = 'Select or capture a bill image first.';
        return;
      }
      const modeEl = slot.querySelector('input[name="fpoFulfil"]:checked');
      const mode = modeEl ? modeEl.value : 'pickup';
      const photoEl = slot.querySelector('input[name="fpoPhotoType"]:checked');
      const photoType = photoEl ? photoEl.value : (state.fpoPhotoType || 'bill');
      const manTotRaw = document.getElementById('fpoManualTotal') ? document.getElementById('fpoManualTotal').value : '';
      const ddate = document.getElementById('fpoDeliveryDate') ? document.getElementById('fpoDeliveryDate').value : '';
      const btn = document.getElementById('fpoSaveBillBtn');
      btn.disabled = true;
      msg.textContent = photoType === 'products' ? 'Saving products photo & verifying items…' : 'Saving bill & running OCR check…';
      try {
        await roleApi(`/api/farmers/${encodeURIComponent(f.farmer_id)}/bills`, {
          image_data: state.selectedImage.dataUrl,
          filename: state.selectedImage.filename,
          content_type: state.selectedImage.contentType,
          photo_type: photoType,
          ...(photoType === 'products' && manTotRaw !== '' ? { total_cost: Number(manTotRaw) } : {}),
          fulfilment_mode: mode,
          delivery_date: mode === 'delivery' ? ddate : '',
          idempotency_key: state.selectedImage.idempotencyKey,
        });
        state.selectedImage = null;
        state.fpoPhotoType = 'bill';
        state.fpoManualTotal = '';
        state.fpoFulfilMode = 'pickup';
        state.fpoDeliveryDate = '';
        invalidateOverview();
        await loadNotifications();
        if (typeof window.show === 'function') await window.show(f.farmer_id);
      } catch (e) {
        msg.textContent = e.message;
        btn.disabled = false;
      }
    };
  }

  function renderBillsCard(slot, f) {
    if (!slot || state.role === 'fpo') {
      if (slot) slot.innerHTML = '';
      return;
    }
    const bills = f.bills || [];
    if (!bills.length) {
      slot.innerHTML = `<div class="bill-card">
        <div class="cardhead"><h3>FPO Bills</h3><span class="muted" style="font-size:12px">${f.team && f.team.fpo_operator ? `FPO: ${esc(f.team.fpo_operator)}` : 'Optional · no FPO assigned'}</span></div>
        <span class="muted">No FPO bills uploaded for this farmer yet.</span>
      </div>`;
      return;
    }
    const pending = bills.some((b) => b.status === 'Needs Agronomist Review');
    const latestStatus = (bills[0] && bills[0].status) || 'All Ready';
    const cardPill = pending ? 'warn' : (BILL_PILL[latestStatus] || 'ok');
    const cardLabel = pending ? 'Needs Agronomist Review' : (latestStatus === 'Rejected' ? 'Rejected · Awaiting Corrected Bill' : 'All Ready');
    slot.innerHTML = `<div class="bill-card ${pending ? 'pending-rev' : (latestStatus === 'Rejected' ? '' : 'ready')}">
      <div class="cardhead">
        <h3>FPO Bills (${bills.length})</h3>
        <span class="pill ${cardPill}">${esc(cardLabel)}</span>
      </div>
      ${bills.map((b) => (state.role === 'agronomist' && b.status === 'Needs Agronomist Review' && b.assigned_agronomist === state.actor)
        ? renderAgronomistEditableBill(b, f)
        : renderReadOnlyBill(b, state.role === 'admin', f)).join('')}
    </div>`;

    slot.querySelectorAll('.bill-add-row').forEach((btn) => {
      btn.onclick = () => {
        const tbody = document.getElementById(`bill-rows-${btn.dataset.bid}`);
        if (tbody) {
          tbody.insertAdjacentHTML('beforeend', `<tr class="bill-row-inp">
            <td><input data-bk="product" value="" style="width:100%"></td>
            <td><input data-bk="quantity" value="" style="width:90px"></td>
            <td><input data-bk="unit" value="" style="width:80px"></td>
          </tr>`);
        }
      };
    });
    slot.querySelectorAll('.bill-mode-sel').forEach((sel) => {
      sel.onchange = () => {
        const di = document.getElementById(`bill-ddate-${sel.dataset.bid}`);
        if (di) di.style.display = sel.value === 'delivery' ? 'inline-block' : 'none';
      };
    });
    slot.querySelectorAll('.bill-approve-btn').forEach((btn) => {
      btn.onclick = async () => {
        const bid = btn.dataset.bid;
        const msg = document.getElementById(`bill-msg-${bid}`);
        const tbody = document.getElementById(`bill-rows-${bid}`);
        const rows = [...tbody.querySelectorAll('.bill-row-inp')].map((tr) => {
          const obj = {};
          tr.querySelectorAll('input').forEach((inp) => { obj[inp.dataset.bk] = inp.value; });
          if (obj.quantity !== '') obj.quantity = Number(obj.quantity);
          return obj;
        }).filter((r) => (r.product || '').trim());
        const totalVal = document.getElementById(`bill-total-${bid}`).value;
        const modeVal = document.getElementById(`bill-mode-${bid}`).value;
        const dateVal = document.getElementById(`bill-ddate-${bid}`).value;
        const reasonVal = document.getElementById(`bill-reason-${bid}`).value;
        const driftChk = document.getElementById(`ack-drift-${bid}`);
        btn.disabled = true;
        msg.textContent = 'Approving bill…';
        try {
          await roleApi(`/api/bills/${encodeURIComponent(bid)}/approve`, {
            items: rows,
            total_cost: String(totalVal || '').trim() !== '' ? Number(totalVal) : null,
            fulfilment_mode: modeVal,
            delivery_date: modeVal === 'delivery' ? dateVal : '',
            reason: reasonVal,
            acknowledge_version_change: driftChk ? driftChk.checked : false,
          });
          invalidateOverview();
          await loadNotifications();
          if (typeof window.show === 'function') await window.show(f.farmer_id);
        } catch (e) {
          msg.textContent = e.message;
          btn.disabled = false;
        }
      };
    });
    slot.querySelectorAll('.bill-reject-btn').forEach((btn) => {
      btn.onclick = async () => {
        const bid = btn.dataset.bid;
        const msg = document.getElementById(`bill-msg-${bid}`);
        const reasonVal = (document.getElementById(`bill-reason-${bid}`).value || '').trim();
        if (!reasonVal) {
          msg.textContent = 'Enter a rejection reason (e.g. products do not match advisory) before rejecting.';
          return;
        }
        btn.disabled = true;
        msg.textContent = 'Rejecting bill & notifying FPO…';
        try {
          await roleApi(`/api/bills/${encodeURIComponent(bid)}/reject`, { reason: reasonVal });
          invalidateOverview();
          await loadNotifications();
          if (typeof window.show === 'function') await window.show(f.farmer_id);
        } catch (e) {
          msg.textContent = e.message;
          btn.disabled = false;
        }
      };
    });
    slot.querySelectorAll('.bill-fup-btn').forEach((btn) => {
      btn.onclick = async () => {
        const bid = btn.dataset.bid;
        const deliv = btn.dataset.deliv === '1';
        const msg = document.getElementById(`bill-fup-msg-${bid}`);
        btn.disabled = true;
        if (msg) msg.textContent = 'Running follow-up call…';
        try {
          await roleApi(`/api/bills/${encodeURIComponent(bid)}/delivery-check`, { delivered: deliv });
          if (typeof window.show === 'function') await window.show(f.farmer_id);
        } catch (e) {
          if (msg) msg.textContent = e.message;
          btn.disabled = false;
        }
      };
    });
  }

  function renderFpoApprovedAdvisory(f) {
    const rx = f.prescription || {};
    if (rx.status !== 'approved') {
      return `<div class="visit advisory">
        <h3>Approved Advisory</h3>
        <span class="muted">No approved advisory yet (${esc(rx.status || 'draft')}). An agronomist must approve the advisory before FPO verification can auto-complete.</span>
      </div>`;
    }
    const items = rx.items || [];
    return `<div class="visit" style="border-color:var(--blue)">
      <div class="cardhead">
        <h3>Approved Advisory</h3>
        <span class="row">
          <span class="pill ok">approved</span>
          <span class="muted" style="font-size:12px">${esc(rx.prescription_id || '')} · v${esc(rx.version)} · approved by ${esc(rx.approved_by || '')}${rx.approved_on ? ' on ' + esc(rx.approved_on) : ''}</span>
        </span>
      </div>
      ${items.length ? `<table>
        <thead><tr><th>Product</th><th>Purchase Qty</th><th>Unit</th><th>Spray Dose (Ref)</th><th>When</th></tr></thead>
        <tbody>${items.map((it) => `<tr>
          <td><b>${esc(it.product || '')}</b></td>
          <td>${it.purchase_quantity != null && it.purchase_quantity !== '' ? esc(it.purchase_quantity) : '<span class="muted">Not set (needs review)</span>'}</td>
          <td>${esc(it.purchase_unit || '-')}</td>
          <td class="muted">${esc(it.dose || '-')}</td>
          <td class="muted">${esc(it.timing || '-')}</td>
        </tr>`).join('')}</tbody>
      </table>` : '<div class="muted">No advisory products listed.</div>'}
      ${rx.notes ? `<div style="margin-top:8px;font-size:12px"><b>Notes:</b> ${esc(rx.notes)}</div>` : ''}
    </div>`;
  }

  function renderFpoFarmerCropSummary(slot, f) {
    if (!slot) return;
    if (state.role !== 'fpo') {
      slot.innerHTML = '';
      return;
    }
    const loc = f.location || {};
    const c = f.crop_cycle || {};
    slot.innerHTML = `<div class="card" style="margin-bottom:14px">
      <h3>Farmer &amp; Crop Summary</h3>
      <dl>
        <dt>Village</dt><dd>${esc(loc.village || '-')}</dd>
        <dt>Taluk</dt><dd>${esc(loc.taluk || '-')}</dd>
        <dt>District</dt><dd>${esc(loc.district || '-')}</dd>
        <dt>Consent</dt><dd>${f.consent ? 'Yes' : 'No'}</dd>
        <dt>Crop</dt><dd>${esc(c.crop || '-')}</dd>
        <dt>Variety</dt><dd>${esc(c.variety || '-')}</dd>
        <dt>Season</dt><dd>${esc(c.season || '-')}</dd>
        <dt>Stage</dt><dd>${esc(c.stage || '-')}</dd>
      </dl>
    </div>`;
  }

  function applyRoleVisibilityToDetail(f) {
    const isFpo = state.role === 'fpo';
    const isAdmin = state.role === 'admin';
    const visitCard = document.getElementById('visitCard');
    const casesCard = document.getElementById('casesCard');
    const eventsCard = document.getElementById('eventsCard');
    const detailGrid = document.getElementById('detailGrid');
    const editBtn = document.getElementById('edittoggle');
    const removeBtn = document.getElementById('remove');
    const advControls = document.getElementById('advControls');
    const advFpoNote = document.getElementById('advFpoNote');
    const agroInput = document.getElementById('agro');
    const approverInput = document.getElementById('approver');

    if (visitCard) visitCard.style.display = isFpo ? 'none' : '';
    if (casesCard) casesCard.style.display = isFpo ? 'none' : '';
    if (eventsCard) eventsCard.style.display = isFpo ? 'none' : '';
    if (detailGrid) detailGrid.style.display = isFpo ? 'none' : '';
    if (editBtn) editBtn.style.display = isAdmin ? '' : 'none';
    if (removeBtn) removeBtn.style.display = isAdmin ? '' : 'none';
    if (advControls) advControls.style.display = isFpo ? 'none' : '';
    if (advFpoNote) advFpoNote.style.display = 'none';
    if (state.role === 'agronomist' && state.actor) {
      if (agroInput) agroInput.value = state.actor;
      if (approverInput) approverInput.value = state.actor;
    }
    if (isFpo) {
      if (window.FieldNotes) window.FieldNotes.stopRecognition();
      const advWrap = document.getElementById('advisoryWrap');
      if (advWrap) advWrap.innerHTML = renderFpoApprovedAdvisory(f);
    } else {
      const fpoChk = document.getElementById('fpoAvailChk');
      const fpoSel = document.getElementById('fpoOpSel');
      const fpoHint = document.getElementById('fpoAvailHint');
      if (fpoSel) {
        const ops = Array.from(new Set([...(state.rolesMeta.fpo_operators || ['Basavaraj K']), (f.team && f.team.fpo_operator) || ''].filter(Boolean)));
        const curOp = (f.team && f.team.fpo_operator) || ops[0] || 'Basavaraj K';
        fpoSel.innerHTML = ops.map((op) => `<option value="${esc(op)}" ${op === curOp ? 'selected' : ''}>${esc(op)}</option>`).join('')
          + '<option value="__custom__">+ New FPO operator…</option>';
      }
      const saveFpoAvailability = async () => {
        const avail = fpoChk ? fpoChk.checked : false;
        let op = fpoSel ? fpoSel.value : '';
        if (avail && op === '__custom__') {
          const entered = (window.prompt('Enter FPO operator name:', '') || '').trim().slice(0, 60);
          if (!entered) {
            if (typeof window.show === 'function') await window.show(f.farmer_id);
            return;
          }
          op = entered;
        }
        if (fpoSel) fpoSel.disabled = !avail;
        if (fpoHint) {
          fpoHint.textContent = avail
            ? 'Approved advisory details and notification will be sent to FPO.'
            : 'No FPO assigned — advisory details will NOT be sent to any FPO.';
        }
        try {
          await roleApi(`/api/farmers/${encodeURIComponent(f.farmer_id)}/fpo`, {
            fpo_available: avail,
            fpo_operator: avail ? op : '',
          });
          invalidateOverview();
          await loadRolesMeta(true);
          if (typeof window.refresh === 'function') await window.refresh();
        } catch (e) {
          if (fpoHint) fpoHint.textContent = e.message;
        }
      };
      if (fpoChk) fpoChk.onchange = saveFpoAvailability;
      if (fpoSel) fpoSel.onchange = saveFpoAvailability;
    }
    renderFpoFarmerCropSummary(document.getElementById('fpoSummarySlot'), f);
  }

  async function onFarmerShown(f, opts = {}) {
    ensureHeaderUi();
    await loadRolesMeta(Boolean(opts.forceRoles));
    applyRoleVisibilityToDetail(f);
    renderAdminReassign(document.getElementById('adminReassignSlot'), f);
    renderFpoBillPanel(document.getElementById('fpoBillSlot'), f);
    renderBillsCard(document.getElementById('agroBillsSlot'), f);
    await renderAdminOverview(document.getElementById('adminOverviewSlot'), Boolean(opts.forceOverview));
    if (opts.refreshNotifs) {
      await loadNotifications();
    }

    if (state.pendingScrollTarget) {
      const targetId = state.pendingScrollTarget;
      setTimeout(() => {
        const el = document.getElementById(targetId);
        if (el) {
          el.scrollIntoView({ behavior: 'smooth', block: 'center' });
          el.classList.add('highlight');
          setTimeout(() => el.classList.remove('highlight'), 2600);
          state.pendingScrollTarget = null;
        }
      }, 180);
    }
  }

  injectStyles();
  ensureHeaderUi();
  loadRolesMeta();
  loadNotifications();
  if (window._lastFarmer) onFarmerShown(window._lastFarmer);

  window.Panels = {
    getHeaders,
    onFarmerShown,
    loadNotifications,
    loadRolesMeta,
    invalidateOverview,
    getState: () => state,
    switchRole,
  };
})();
