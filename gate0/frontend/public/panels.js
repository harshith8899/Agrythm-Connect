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
    fpoFulfilMode: 'pickup',
    fpoDeliveryDate: '',
    notifOpen: false,
  };

  function invalidateOverview() {
    state.overviewDirty = true;
  }

  const isHosted = () => typeof location !== 'undefined' && String(location.pathname || '').startsWith('/mock-trust-ai');
  const sessionToken = () => { try { return localStorage.getItem('gate0_session_token') || ''; } catch { return ''; } };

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

  // the header is part of the page (redesign, 17 Dec 2026): here its role tabs, "Acting as" and the bell get their actions
  let headerBound = false;
  function ensureHeaderUi() {
    if (headerBound || !document.getElementById('roleBar')) return;
    headerBound = true;
    document.querySelectorAll('#roleBar .rtab').forEach((btn) => {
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

  function syncRoleControls() {
    document.querySelectorAll('#roleBar .rtab').forEach((b) => {
      b.classList.toggle('on', b.dataset.role === state.role);
      b.setAttribute('aria-pressed', String(b.dataset.role === state.role));
    });
    const sel = document.getElementById('actorSelect');
    const who = document.getElementById('whoWrap');
    const bell = document.getElementById('notifWrap');
    const addBtn = document.getElementById('addtoggle');
    const preBtn = document.getElementById('pretoggle');
    const isAdmin = state.role === 'admin';
    if (!isAdmin) {
      const list = (state.role === 'agronomist' ? state.rolesMeta.agronomists : state.rolesMeta.fpo_operators) || [];
      if (!list.includes(state.actor)) state.actor = list[0] || '';
      sel.innerHTML = list.map((a) => `<option value="${esc(a)}" ${a === state.actor ? 'selected' : ''}>${esc(a)}</option>`).join('');
      if (who) who.hidden = !list.length;
    } else {
      if (who) who.hidden = true;
      state.notifOpen = false;
    }
    if (bell) bell.hidden = isAdmin;
    // the admin adds farmers and runs pre-onboarding; the agronomist and the FPO work on their own farmers
    if (preBtn) preBtn.hidden = !isAdmin;
    if (addBtn) addBtn.hidden = !isAdmin;
    if (!isAdmin && typeof window.openAdd === 'function') window.openAdd(false);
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
    await loadNotifications();
    if (typeof window.goHome === 'function') await window.goHome();
    else if (typeof window.loadList === 'function') await window.loadList();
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
      if (typeof window.fillAddFpo === 'function') window.fillAddFpo(meta.fpo_operators || []);
      if (typeof window.fillAgros === 'function') window.fillAgros(meta.agronomists || []);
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
    badge.hidden = n <= 0;
    const bell = document.getElementById('notifBellBtn');
    if (bell) bell.setAttribute('aria-label', n > 0 ? `${n} notification${n === 1 ? '' : 's'}` : 'Notifications');
  }

  function renderNotifMenu() {
    const menu = document.getElementById('notifMenu');
    if (!menu) return;
    if (!state.notifOpen) {
      menu.hidden = true;
      return;
    }
    const items = state.notifications.items || [];
    menu.hidden = false;
    menu.innerHTML = `<div class="row" style="justify-content:space-between;padding:2px 4px">
        <b style="font-size:12px">Notifications (${items.length})</b>
        <span class="muted" style="font-size:11px">${esc(state.actor || 'All')}</span>
      </div>` + (items.length ? items.map((n, idx) => {
        const pillClass = n.kind === 'bill_review' || n.kind === 'consultation'
          ? 'warn'
          : ((n.kind === 'fpo_advisory_approved' || n.kind === 'bill_call_placed') ? 'ok' : 'bad');
        const pillText = n.kind === 'bill_review'
          ? 'Bill Escalated'
          : n.kind === 'consultation' ? 'Question' : (n.kind === 'fpo_advisory_approved' ? 'Approved Advisory'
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
        if (item.kind === 'consultation') { await window.showConsult(item.id); return; }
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
          ${(b.review_reasons || []).length ? `<p class="alert" style="margin-top:0"><b>Checked because:</b> ${b.review_reasons.map(esc).join('; ')}</p>` : ''}
          <div style="font-size:12.5px;margin-top:6px"><b>Read from the photo:</b> Total ${ext.total_cost != null ? '₹ ' + esc(ext.total_cost) : 'missing'} · Items: ${renderApprovedItemsSummary(ext.items || [])}</div>
          ${b.status === 'Rejected'
            ? `<div class="drift-warn"><b>Rejected by ${esc(b.approved_by || b.assigned_agronomist)}</b> on ${esc(fmtTime(b.approved_at))}${b.approval_reason ? ' · Reason: ' + esc(b.approval_reason) : ''}</div>`
            : `<div style="font-size:12.5px;margin-top:6px"><b>Approved:</b> Total ${b.total_cost != null ? '₹ ' + esc(b.total_cost) : '-'} ${renderApprovedItemsSummary(b.approved_items || [])}</div>${b.approved_by ? `<div class="muted" style="font-size:12px;margin-top:6px">Approved by <b>${esc(b.approved_by)}</b> on ${esc(fmtTime(b.approved_at))}${b.approval_reason ? ' · Reason: ' + esc(b.approval_reason) : ''}</div>` : ''}`}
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
          <span class="muted" style="font-size:12px">Saved against ${esc(b.advisory_id)} v${esc(b.advisory_version)} by ${esc(b.fpo_operator || 'FPO')}</span>
        </div>
        <span class="muted" style="font-size:11px">${esc(fmtTime(b.created_at))}</span>
      </div>
      <div style="margin-top:6px">${renderWhatsAppBadge(b.whatsapp_reminder) || '<span class="wa-badge">In-app notified · 6h WhatsApp timer active</span>'}</div>
      ${(b.review_reasons || []).length ? `<p class="alert"><b>Check this:</b> ${b.review_reasons.map(esc).join('; ')}</p>` : ''}
      ${b.version_changed ? `<div class="drift-warn">
        <b>Advisory changed while bill was pending!</b> Captured at v${esc(b.advisory_version)}${rxVer !== '' ? `, current advisory is v${esc(rxVer)}` : ''}.
        <label class="tick" style="margin-top:6px">
          <input type="checkbox" id="ack-drift-${bid}"> Acknowledge advisory version change and proceed
        </label>
      </div>` : ''}
      <div class="bill-grid">
        <div>
          ${b.image_data_url ? `<img class="bill-img" src="${esc(b.image_data_url)}" alt="Original FPO bill ${bid}">` : '<div class="muted">No image</div>'}
        </div>
        <div>
          <p class="sm-t" style="margin-bottom:4px">Correct what the bill says if needed, then approve: the farmer is called about the products.</p>
          ${b.raw_ocr_text ? `<details class="cmeta" style="margin-bottom:6px"><summary>Raw OCR text</summary><pre style="margin:4px 0;white-space:pre-wrap;font-size:11px;background:#f8faf9;padding:6px;border-radius:6px;border:1px solid var(--line)">${esc(b.raw_ocr_text)}</pre></details>` : ''}
          <div class="tw"><table><thead><tr><th>Product</th><th>Qty</th><th>Unit</th></tr></thead>
            <tbody id="bill-rows-${bid}">
              ${prefillItems.map((it) => `<tr class="bill-row-inp">
                <td><input data-bk="product" value="${esc(it.product || '')}" style="width:100%"></td>
                <td><input data-bk="quantity" value="${esc(it.quantity ?? '')}" style="width:90px"></td>
                <td><input data-bk="unit" value="${esc(it.unit || '')}" style="width:80px"></td>
              </tr>`).join('')}
            </tbody>
          </table></div>
          <div class="row" style="margin-top:8px">
            <button type="button" class="ghost sm bill-add-row" data-bid="${bid}">+ Item</button>
            <label class="tick">Total ₹ <input id="bill-total-${bid}" value="${esc(ext.total_cost ?? b.total_cost ?? '')}" style="width:110px"></label>
            <label class="tick">Fulfilment
              <select id="bill-mode-${bid}" class="bill-mode-sel" data-bid="${bid}">
                <option value="pickup" ${b.fulfilment_mode !== 'delivery' ? 'selected' : ''}>Pickup</option>
                <option value="delivery" ${b.fulfilment_mode === 'delivery' ? 'selected' : ''}>Delivery</option>
              </select>
            </label>
            <input type="date" id="bill-ddate-${bid}" value="${esc(b.delivery_date || '')}" ${b.fulfilment_mode === 'delivery' ? '' : 'hidden'}>
          </div>
          <div class="row" style="margin-top:8px">
            <input id="bill-reason-${bid}" placeholder="Reason (needed to reject)" style="flex:1;min-width:200px">
            <button type="button" class="bill-approve-btn" data-bid="${bid}">Approve &amp; trigger call</button>
            <button type="button" class="btn-danger bill-reject-btn" data-bid="${bid}">Reject Bill</button>
          </div>
          <div id="bill-msg-${bid}" class="msg"></div>
          ${renderReviewHistory(b.review_history)}
        </div>
      </div>
    </div>`;
  }

  // the admin's home (redesign, 17 Dec 2026): counts, every farmer with their cases and FPO bills, and moving a farmer
  // to another agronomist
  // the admin ticks farmers and deletes them together (user, 18 Dec 2026); the ticks survive the page's own refresh
  const ovChosen = new Set();
  function wireOverviewDelete(slot, farmers) {
    const btn = document.getElementById('ovDelete'), all = document.getElementById('ovAll');
    const to = document.getElementById('ovAgro'), move = document.getElementById('ovMove');
    const picks = [...slot.querySelectorAll('.ov-pick')];
    const there = new Set(farmers.map((f) => f.farmer_id));
    [...ovChosen].forEach((id) => { if (!there.has(id)) ovChosen.delete(id); });
    const show = () => {
      btn.disabled = !ovChosen.size;
      btn.textContent = ovChosen.size ? `Delete ${ovChosen.size} farmer${ovChosen.size === 1 ? '' : 's'}` : 'Delete farmers';
      all.checked = picks.length > 0 && ovChosen.size === picks.length;
      move.disabled = !ovChosen.size || !to.value;
    };
    picks.forEach((p) => { p.onchange = () => { if (p.checked) ovChosen.add(p.dataset.fid); else ovChosen.delete(p.dataset.fid); show(); }; });
    all.onchange = () => { picks.forEach((p) => { p.checked = all.checked; if (all.checked) ovChosen.add(p.dataset.fid); else ovChosen.delete(p.dataset.fid); }); show(); };
    to.onchange = show;
    move.onclick = async () => {
      const ids = [...ovChosen], fpo = to.value.startsWith('f:'), name = to.value.slice(2), many = `${ids.length} farmer${ids.length === 1 ? '' : 's'}`;
      if (!ids.length || !to.value) return;
      if (!confirm(fpo ? (name ? `Set ${name} as the FPO of ${many}? Their unfinished bills go there too.` : `No FPO for ${many}? They are then called without waiting for an FPO's bill.`)
        : `Give ${many} to ${name}? Their open cases and bills waiting for review go there too.`)) return;
      move.disabled = true;
      document.getElementById('ovMsg').textContent = 'Changing…';
      await changePeople(slot, fpo ? '/api/farmers/set-fpo' : '/api/farmers/reassign', { farmer_ids: ids, [fpo ? 'fpo' : 'agronomist']: name }, 'ovMsg',
        (o) => { ovChosen.clear(); return `${o.count} farmer${o.count === 1 ? '' : 's'} now with ${fpo ? o.fpo || 'no FPO' : o.agronomist}.`; });
      show();
    };
    btn.onclick = async () => {
      const ids = [...ovChosen], names = farmers.filter((f) => ovChosen.has(f.farmer_id)).map((f) => f.name);
      if (!ids.length || !confirm(`Delete ${names.slice(0, 5).join(', ')}${names.length > 5 ? ` and ${names.length - 5} more` : ''}? Their farm details and advisories are deleted for good, and their waiting calls are cancelled. Calls already made stay in Call Logs.`)) return;
      btn.disabled = true;
      document.getElementById('ovMsg').textContent = 'Deleting…';
      try {
        await roleApi('/api/farmers/remove', { farmer_ids: ids });
        ovChosen.clear();
        invalidateOverview();
        if (typeof window.loadList === 'function') window.loadList();
        await renderAdminOverview(slot, true);
      } catch (e) {
        show();
        const m = document.getElementById('ovMsg');
        if (m) m.textContent = e.message;
      }
    };
    show();
  }

  // adds, deletes or changes agronomists and FPOs, then draws the page again with what happened (user, 19 Dec 2026)
  async function changePeople(slot, path, body, msgId, said) {
    const tell = (t) => { const m = document.getElementById(msgId); if (m) m.textContent = t; };
    try {
      const text = said(await roleApi(path, body));
      await loadRolesMeta(true);
      invalidateOverview();
      if (typeof window.loadList === 'function') window.loadList();
      await renderAdminOverview(slot, true);
      tell(text);
      return true;
    } catch (e) {
      tell(e.message);
      return false;
    }
  }

  // the two lists of people (user, 19 Dec 2026)
  const PEOPLE = {
    agro: { title: 'Agronomists', one: 'agronomist', field: 'agronomist', path: '/api/agronomists', does: 'looks after',
      text: "The farmer hears the agronomist's name on the call." },
    fpo: { title: 'FPOs', one: 'FPO', field: 'fpo_operator', path: '/api/fpos', does: 'serves',
      text: 'The FPO gets the products ready and uploads the bill. A farmer can also have no FPO.' },
  };
  function peopleBox(kind, names, farmers) {
    const p = PEOPLE[kind];
    return `<div class="sec"><h2>${p.title}</h2><p class="sm-t" style="margin-bottom:10px">${p.text}</p>
      <form id="${kind}Add" class="row" autocomplete="off"><input name="name" maxlength="60" required placeholder="New ${p.one}'s name" aria-label="New ${p.one}'s name" style="flex:1;min-width:150px">
        ${kind === 'fpo' ? '<input name="email" type="email" maxlength="120" placeholder="Email (optional)" aria-label="New FPO\'s email, optional" style="flex:1;min-width:150px">' : ''}
        <button type="submit">Add ${p.one}</button></form>
      <div id="${kind}Msg" class="msg" role="status" style="margin-top:6px"></div>
      <div class="tw mt"><table class="at"><thead><tr><th>Name</th><th>Farmers</th><th></th></tr></thead><tbody>${names.length ? '' : `<tr><td colspan="3" class="muted">None yet. Add the first one above.</td></tr>`}${names.map((name) => {
        const n = farmers.filter((f) => f[p.field] === name).length, others = names.filter((x) => x !== name);
        return `<tr><td data-l="Name"><b>${esc(name)}</b></td><td data-l="Farmers">${n}</td><td><span class="row" style="justify-content:flex-end">${n && (others.length || kind === 'fpo')
          ? `<select hidden aria-label="Who takes over the farmers of ${esc(name)}" style="width:auto"><option value="">Who takes them over?</option>${others.map((x) => `<option value="${esc(x)}">${esc(x)}</option>`).join('')}${kind === 'fpo' ? '<option value="__none__">No FPO</option>' : ''}</select>` : ''}<button type="button" class="ghost ${kind}-del" data-name="${esc(name)}">Delete</button></span></td></tr>`;
      }).join('')}</tbody></table></div></div>`;
  }
  function wirePeople(slot, kind, farmers) {
    const p = PEOPLE[kind], tell = (t) => { document.getElementById(`${kind}Msg`).textContent = t; };
    document.getElementById(`${kind}Add`).onsubmit = (e) => {
      e.preventDefault();
      changePeople(slot, p.path, Object.fromEntries(new FormData(e.target)), `${kind}Msg`, (o) => `${o.added} added.`);
    };
    slot.querySelectorAll(`.${kind}-del`).forEach((b) => {
      b.onclick = () => {
        const name = b.dataset.name, n = farmers.filter((f) => f[p.field] === name).length, sel = b.closest('tr').querySelector('select');
        const many = `${n} farmer${n === 1 ? '' : 's'}`;
        if (n && !sel) { tell(`${name} ${p.does} ${many}. Add another ${p.one} first.`); return; }
        if (n && sel.hidden) { sel.hidden = false; sel.focus(); tell(`${name} ${p.does} ${many}. Choose who takes them over, then press Delete again.`); return; }
        if (n && !sel.value) { sel.focus(); return; }
        const none = n && sel.value === '__none__';
        if (!confirm(`Delete ${name}?${n ? ` ${many} ${n === 1 ? 'goes' : 'go'} to ${none ? 'no FPO' : sel.value}.` : ''} What is already recorded keeps the name.`)) return;
        changePeople(slot, `${p.path}/delete`, { name, move_to: n && !none ? sel.value : '', ...(none ? { no_fpo: true } : {}) }, `${kind}Msg`,
          (o) => `${o.deleted} deleted${o.moved ? `, ${o.moved} farmer${o.moved === 1 ? '' : 's'} moved` : ''}.`);
      };
    });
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
      const allCases = Object.values(casesByFarmer).filter(Array.isArray).flat();
      // a call that is queued, ringing or waiting for its retry needs nobody: only these do (user, 18 Dec 2026)
      const needsPerson = (c) => ['S09', 'S12', 'S13'].includes(c.call_state || '');
      const openCases = allCases.filter(needsPerson).length;
      const callsToday = state.overviewCache.calls_today ?? '–';
      const pendingCount = bills.filter((b) => b.status === 'Needs Agronomist Review').length;
      const offline = Object.values(casesByFarmer).some((v) => v === null);
      const agros = state.rolesMeta.agronomists || [], fpos = state.rolesMeta.fpo_operators || [];
      slot.innerHTML = `<div class="head"><h1>All farmers, cases and FPO bills</h1><span class="sp"></span>
          <button type="button" class="ghost" id="adminImportBtn">Import from Excel</button><button type="button" id="adminAddBtn">+ Add farmer</button></div>
        <div class="tiles">
          <div class="tile"><b>${farmers.length}</b><span>Farmers</span></div>
          <div class="tile"><b>${callsToday}</b><span>Calls today</span></div>
          <div class="tile"><b>${offline ? '–' : openCases}</b><span>Need follow-up${offline ? ' (Connect offline)' : ''}</span></div>
          <div class="tile"><b>${pendingCount}</b><span>Bill${pendingCount === 1 ? '' : 's'} to review</span></div>
        </div>
        <section id="peopleBoxes" aria-label="Agronomists and FPOs" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:12px;margin-bottom:12px">${peopleBox('agro', agros, farmers)}${peopleBox('fpo', fpos, farmers)}</section>
        <section class="sec"><div class="row"><h2 style="margin:0">Overview</h2><span class="sp"></span>
            <select id="ovAgro" aria-label="Agronomist or FPO for the chosen farmers" style="width:auto"><option value="">Give chosen farmers to…</option><optgroup label="Agronomist">${agros.map((a) => `<option value="a:${esc(a)}">${esc(a)}</option>`).join('')}</optgroup><optgroup label="FPO">${fpos.map((a) => `<option value="f:${esc(a)}">${esc(a)}</option>`).join('')}<option value="f:">No FPO</option></optgroup></select>
            <button type="button" class="ghost" id="ovMove" disabled>Change</button>
            <button type="button" class="danger" id="ovDelete" disabled>Delete farmers</button><span id="ovMsg" class="msg"></span></div>
          <div class="tw"><table class="at"><thead><tr><th><input type="checkbox" id="ovAll" aria-label="Choose all farmers"></th><th>Farmer</th><th>Agronomist</th><th>FPO</th><th>Cases</th><th>FPO bill</th><th></th></tr></thead>
          <tbody>${farmers.length ? '' : '<tr><td colspan="7" class="muted">No farmers yet. Use + Add farmer to add one.</td></tr>'}${farmers.map((f) => {
            const fb = byFarmer[f.farmer_id] || [];
            const fc = casesByFarmer[f.farmer_id];
            const openCnt = Array.isArray(fc) ? fc.filter(needsPerson).length : 0;
            const totalCnt = Array.isArray(fc) ? fc.length : 0;
            const caseSummary = fc === null
              ? '<span class="muted">Offline</span>'
              : (totalCnt ? `<span class="pill ${openCnt ? 'warn' : 'ok'}">${openCnt ? `${openCnt} to do` : 'Nothing to do'}</span>` : '<span class="pill n">None</span>');
            const billSummary = fb.length
              ? fb.map((b) => `<span class="pill ${BILL_PILL[b.status] || 'info'}">${esc(b.status)}</span>`).join(' ')
              : '<span class="pill n">None</span>';
            return `<tr>
              <td data-l="Choose"><input type="checkbox" class="ov-pick" data-fid="${esc(f.farmer_id)}" aria-label="Choose ${esc(f.name)}" ${ovChosen.has(f.farmer_id) ? 'checked' : ''}></td>
              <td data-l="Farmer"><span><b>${esc(f.name || 'No name')}</b><br><span class="msg">${esc([f.village, f.crop, f.farmer_id].filter(Boolean).join(' · '))}</span>${(f.missing || []).length ? `<br><span class="pill bad">Missing: ${esc(f.missing.map((k) => (k === 'phone' ? 'phone number' : k)).join(', '))}</span>` : ''}</span></td>
              <td data-l="Agronomist">${esc(f.agronomist || 'Unassigned')}</td>
              <td data-l="FPO">${esc(f.fpo_operator || 'No FPO')}</td>
              <td data-l="Cases">${caseSummary}</td>
              <td data-l="FPO bill"><span>${billSummary}</span></td>
              <td><button type="button" class="ghost overview-open" data-fid="${esc(f.farmer_id)}">Open</button></td>
            </tr>`;
          }).join('')}</tbody>
          </table></div>
        </section>
        <section class="mt"><div class="row"><button type="button" class="ghost" id="adminPreBtn">Pre-onboarding · Soil tests</button></div>
        </section>`;
      document.getElementById('adminPreBtn').onclick = () => { if (typeof window.showPre === 'function') window.showPre(); };
      document.getElementById('adminImportBtn').onclick = () => { if (typeof window.openImport === 'function') window.openImport(true); };
      document.getElementById('adminAddBtn').onclick = () => { if (typeof window.openAdd === 'function') window.openAdd(true); };
      wireOverviewDelete(slot, farmers);
      slot.querySelectorAll('.overview-open').forEach((btn) => {
        btn.onclick = () => { if (typeof window.openFarmer === 'function') window.openFarmer(btn.dataset.fid); };
      });
      wirePeople(slot, 'agro', farmers);
      wirePeople(slot, 'fpo', farmers);
    } catch (e) {
      slot.innerHTML = `<div class="empty">The admin overview is not available: ${esc(e.message)}</div>`;
    }
  }

  // ---- Consultation (19 Dec 2026): who has a plan, what farmers asked on calls, and the agronomist's answers ----
  const ASKED = { answered: ['ok', 'Answered'], agronomist: ['warn', 'Sent to agronomist'], failed: ['bad', 'No answer, sent to agronomist'],
    limit: ['info', 'Month used up'], no_plan: ['n', 'No plan'], working: ['n', 'In progress'] };
  const REVIEW = { to_review: ['warn', 'Waiting for agronomist'], reviewed: ['ok', 'Done'] };
  const FILTERS = [['', 'All calls', () => true], ['review', 'Waiting for agronomist', (c) => c.review === 'to_review'], ['answered', 'Answered', (c) => c.status === 'answered'],
    ['no_plan', 'Asked without a plan', (c) => c.status === 'no_plan'], ['limit', 'Month used up', (c) => c.status === 'limit']];
  const LANGS = { hi: 'Hindi', kn: 'Kannada', te: 'Telugu', en: 'English' };
  const SHOWN = 30;
  const consult = { search: '', filter: null, overview: {}, calls: [], plans: [], farmers: [] };
  const pill = ([cls, text]) => `<span class="pill ${cls}">${text}</span>`;
  const rupees = (n) => (n === null || n === undefined ? 'not known' : n > 0 && n < 0.01 ? 'under ₹0.01' : `₹${Number(n).toFixed(2)}`);
  const dayOf = (d) => (d ? new Date(`${d}T00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : '');
  const minutes = (s) => (s ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} min` : 'not known yet');
  const enc = encodeURIComponent;

  async function renderConsult(slot) {
    const admin = state.role === 'admin';
    try {
      const [o, c, s] = await Promise.all([roleApi('/api/consultation/overview'), roleApi('/api/consultation/calls'),
        admin ? roleApi('/api/consultation/subscriptions') : { plans: [], farmers: [] }]);
      Object.assign(consult, { overview: o, calls: c.calls, plans: s.plans, farmers: s.farmers });
    } catch (e) {
      slot.innerHTML = `<div class="empty">Consultation is not available: ${esc(e.message)}</div>`;
      return;
    }
    const o = consult.overview;
    // the agronomist starts with what waits for an answer, the admin with everything; after that the choice stays
    const who = `${state.role}/${state.actor}`;
    if (consult.filter === null || consult.who !== who) consult.filter = !admin && o.to_review ? 'review' : '';
    consult.who = who;
    const tile = (n, text) => `<div class="tile"><b>${n}</b><span>${text}</span></div>`;
    slot.innerHTML = `<div class="head"><h1>Consultation</h1><p class="sub">${admin ? 'Farmers with a plan ask farming questions on a call.' : 'Questions your farmers asked on calls.'}</p></div>
      ${o.gemini_ready ? '' : '<p class="alert">Gemini is not set up on this server, so every question goes to the agronomist. Add GEMINI_API_KEY to its settings.</p>'}
      <div class="tiles">${admin ? tile(o.subscribers, 'Farmers with a plan') : ''}${tile(o.month, 'Consultations this month')}${tile(o.to_review, 'Waiting for the agronomist')}${admin ? tile(rupees(o.cost_inr), 'Estimated cost this month') : ''}</div>
      <div class="col">
        ${admin ? `<section class="sec" aria-labelledby="planTitle"><div class="sechead"><h2 id="planTitle">Plans</h2><span class="sm-t">${consult.plans.map((p) => `${esc(p.name)} ₹${p.price_inr} for ${p.consultations} a month`).join(', ')}</span></div>
          <input id="planSearch" type="search" placeholder="Find a farmer by name, village or crop" aria-label="Find a farmer" value="${esc(consult.search)}" style="width:min(100%, 360px)">
          <div id="planMsg" class="msg" role="status" style="margin:6px 0;min-height:18px"></div><div id="planRows"></div></section>` : ''}
        <section class="sec" aria-labelledby="callsTitle"><div class="sechead"><h2 id="callsTitle">Questions asked on calls</h2><span class="sp"></span>
          <select id="callFilter" aria-label="Show">${FILTERS.map(([k, t, f]) => `<option value="${k}" ${k === consult.filter ? 'selected' : ''}>${t} (${consult.calls.filter(f).length})</option>`).join('')}</select></div>
          <div id="callRows"></div></section>
        ${o.can_try ? `<section class="sec"><details><summary>Try a call without a phone</summary>
          <p class="sm-t">The question goes through the same steps as a real call and uses the farmer's plan. Only while calls are Simulated.</p>
          <form id="tryForm" autocomplete="off"><div class="two"><label class="lb">Farmer<select name="farmer_id">${consult.farmers.map((f) => `<option value="${esc(f.farmer_id)}">${esc(f.name || f.farmer_id)}${f.plan ? ` (${esc(f.plan)})` : ''}</option>`).join('')}</select></label>
            <label class="lb">Language<select name="language"><option value="">The farmer's own</option>${Object.entries(LANGS).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label></div>
            <label class="lb mt">Question<textarea name="question" required maxlength="1000" placeholder="Which tomato variety should I sow in January?"></textarea></label>
            <div class="row mt"><button type="submit">Try the call</button><span id="tryMsg" class="msg" role="status"></span></div></form></details></section>` : ''}
      </div>`;
    if (admin) {
      drawPlans(slot);
      document.getElementById('planSearch').oninput = (e) => { consult.search = e.target.value; drawPlans(slot); };
    }
    drawCalls();
    document.getElementById('callFilter').onchange = (e) => { consult.filter = e.target.value; drawCalls(); };
    const form = document.getElementById('tryForm');
    if (form) form.onsubmit = async (e) => {
      e.preventDefault();
      const msg = document.getElementById('tryMsg'), btn = form.querySelector('button');
      btn.disabled = true; msg.textContent = 'Asking…';
      try {
        const out = await roleApi('/api/consultation/try', Object.fromEntries(new FormData(form)));
        await renderConsult(slot);
        await openConsultCall(out.consultation_id);
      } catch (err) { msg.textContent = err.message; btn.disabled = false; }
    };
  }

  function drawPlans(slot) {
    const q = consult.search.trim().toLowerCase();
    const found = consult.farmers.filter((f) => !q || [f.name, f.village, f.crop, ...f.farmer_ids].join(' ').toLowerCase().includes(q));
    const rows = found.slice(0, SHOWN);
    document.getElementById('planRows').innerHTML = !rows.length ? `<p class="muted">${q ? 'No farmer matches this search.' : 'No farmers yet. Add one from the overview.'}</p>`
      : `<div class="tw"><table class="at"><thead><tr><th>Farmer</th><th>Plan</th><th>Used this month</th><th>New month starts</th><th></th></tr></thead><tbody>${rows.map((f) => `<tr>
        <td data-l="Farmer"><span><b>${esc(f.name || 'No name')}</b><br><span class="msg">${esc([f.village, f.crop].filter(Boolean).join(', '))}${f.farmer_ids.length > 1 ? `, ${f.farmer_ids.length} plots` : ''}</span></span></td>
        <td data-l="Plan">${f.plan ? pill(['ok', esc(f.plan)]) : pill(['n', 'No plan'])}</td>
        <td data-l="Used this month">${f.plan ? `<span class="meter ${f.left ? '' : 'full'}"><i aria-hidden="true"><span style="width:${Math.min(100, (100 * f.used) / f.limit)}%"></span></i>${f.used} of ${f.limit}</span>` : '<span class="muted">-</span>'}</td>
        <td data-l="New month starts">${f.plan ? esc(dayOf(f.until)) : '<span class="muted">-</span>'}</td>
        <td><span class="planset"><select aria-label="Plan for ${esc(f.name)}" data-was="${esc(f.plan_id)}">${f.plan ? '' : '<option value="">Choose a plan</option>'}${consult.plans.map((p) => `<option value="${esc(p.plan_id)}" ${p.plan_id === f.plan_id ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select>
          <button type="button" class="ghost plan-set" data-fid="${esc(f.farmer_id)}" disabled>${f.plan ? 'Change' : 'Give plan'}</button>${f.plan ? `<button type="button" class="danger plan-del" data-fid="${esc(f.farmer_id)}">Remove</button>` : ''}</span></td></tr>`).join('')}</tbody></table></div>
        ${found.length > rows.length ? `<p class="msg mt">Showing ${rows.length} of ${found.length} farmers. Search to find the others.</p>` : ''}`;
    const box = document.getElementById('planRows');
    const save = async (path, body, said) => {
      try {
        const out = await roleApi(path, body);
        await renderConsult(slot);
        document.getElementById('planMsg').textContent = said(out);
      } catch (e) { document.getElementById('planMsg').textContent = e.message; }
    };
    box.querySelectorAll('.planset select').forEach((s) => { s.onchange = () => { s.parentElement.querySelector('.plan-set').disabled = !s.value || s.value === s.dataset.was; }; });
    const nameOf = (id) => (consult.farmers.find((f) => f.farmer_id === id) || {}).name || id;
    box.querySelectorAll('.plan-set').forEach((b) => {
      b.onclick = () => { b.disabled = true; save('/api/consultation/subscriptions', { farmer_id: b.dataset.fid, plan_id: b.parentElement.querySelector('select').value },
        (o) => `${nameOf(b.dataset.fid)} now has the ${o.plan} plan: ${o.left} of ${o.limit} consultations left this month.`); };
    });
    box.querySelectorAll('.plan-del').forEach((b) => {
      b.onclick = () => {
        const name = nameOf(b.dataset.fid);
        if (confirm(`Remove the plan of ${name}? On their next call they hear about the plans instead of an answer. What they asked before stays here.`)) {
          save('/api/consultation/subscriptions/remove', { farmer_id: b.dataset.fid }, () => `${name} has no plan now.`);
        }
      };
    });
  }

  function drawCalls() {
    const rows = consult.calls.filter((FILTERS.find(([k]) => k === consult.filter) || FILTERS[0])[2]);
    const admin = state.role === 'admin';
    const box = document.getElementById('callRows');
    box.innerHTML = !rows.length ? `<p class="muted">${consult.calls.length ? 'No calls of this kind.' : 'No questions yet. They show here as soon as a farmer asks one on a call.'}</p>`
      : `<div class="tw"><table class="at"><thead><tr><th>When</th><th>Farmer</th><th>Question</th><th>Result</th>${admin ? '<th>Cost</th>' : ''}<th></th></tr></thead><tbody>${rows.map((c) => `<tr>
        <td data-l="When" style="white-space:nowrap">${esc(fmtTime(c.created_at))}</td>
        <td data-l="Farmer"><span><b>${esc(c.farmer_name)}</b>${admin ? `<br><span class="msg">${esc(c.agronomist || 'No agronomist')}</span>` : ''}</span></td>
        <td data-l="Question"><span class="ask" title="${esc(c.question)}">${esc(c.question)}</span>${c.questions > 1 ? `<span class="msg">and ${c.questions - 1} more</span>` : ''}</td>
        <td data-l="Result"><span class="row" style="gap:4px">${c.review ? pill(REVIEW[c.review]) : pill(ASKED[c.status] || ASKED.working)}${c.simulated ? pill(['n', 'Simulated']) : ''}</span></td>
        ${admin ? `<td data-l="Cost" style="white-space:nowrap">${rupees(c.cost.total_inr)}</td>` : ''}
        <td><button type="button" class="${c.review === 'to_review' && !admin ? '' : 'ghost '}call-open" data-id="${esc(c.consultation_id)}" aria-label="Open the call of ${esc(c.farmer_name)}, ${esc(fmtTime(c.created_at))}">${c.review === 'to_review' && !admin ? 'Answer' : 'Open'}</button></td></tr>`).join('')}</tbody></table></div>`;
    box.querySelectorAll('.call-open').forEach((b) => { b.onclick = () => openConsultCall(b.dataset.id); });
  }

  // one call: what was asked and said, the agronomist's answer, the recording and what it cost
  async function openConsultCall(id) {
    const box = document.getElementById('consultDrawer');
    box.innerHTML = '<div class="dhead"><h2>Loading…</h2></div>';
    if (!box.open) box.showModal();
    box.onclick = (e) => { if (e.target === box) box.close(); };
    try { drawCall(box, await roleApi(`/api/consultation/calls/${enc(id)}`)); } catch (e) {
      box.innerHTML = `<div class="dhead"><h2>This call could not be opened</h2><span class="sp"></span><button type="button" class="ghost" id="drawerClose">Close</button></div><div class="dbody"><p>${esc(e.message)}</p></div>`;
      document.getElementById('drawerClose').onclick = () => box.close();
    }
  }

  function drawCall(box, c) {
    const mine = state.role === 'agronomist' && c.review === 'to_review';
    const pairs = (list) => `<dl>${list.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join('')}</dl>`;
    const noRecord = c.simulated ? 'A simulated call has no recording.' : c.record === 'waiting' ? 'Waiting for Sarvam to send the record of this call.' : 'Sarvam sent no record of this call. What was asked and answered is kept above.';
    box.innerHTML = `<div class="dhead"><div><h2>${esc(c.farmer_name)}</h2><p class="sm-t">${esc(fmtTime(c.created_at))}, ${esc(LANGS[c.language] || c.language)}</p>
        <p class="row" style="margin-top:6px;gap:4px">${pill(ASKED[c.status] || ASKED.working)}${c.review ? pill(REVIEW[c.review]) : ''}${c.simulated ? pill(['n', 'Simulated']) : ''}</p></div>
        <span class="sp"></span><button type="button" class="ghost" id="drawerClose">Close</button></div>
      <div class="dbody">
        <section class="sec"><h2>Question and answer</h2>${c.asked.map((a) => `<div class="qa ${esc(a.status)}"><p class="q">${esc(a.question)}</p>
          <p>${a.said ? esc(a.said) : '<span class="muted">Being answered…</span>'}</p>
          ${a.reason ? `<p class="sm-t">Why it went to the agronomist: ${esc(a.reason)}</p>` : ''}
          ${a.draft ? `<p class="draft"><b>Gemini's draft, not told to the farmer:</b> ${esc(a.draft)}</p>` : ''}</div>`).join('')}</section>
        ${c.review ? `<section class="sec"><h2>Agronomist</h2>${c.review === 'reviewed'
          ? `${c.review_answer ? `<p style="white-space:pre-wrap">${esc(c.review_answer)}</p>` : ''}${c.review_note ? `<p>${esc(c.review_note)}</p>` : ''}
             <p class="sm-t" style="margin-top:6px">${esc(c.reviewed_by)}, ${esc(fmtTime(c.reviewed_at))}${c.farmer_told ? `. Message to the farmer: ${esc(c.farmer_told)}` : ''}</p>`
          : mine ? `<label class="lb">Your answer for the farmer<textarea id="revAnswer" rows="4" maxlength="2000"></textarea></label>
             <div class="row mt"><button type="button" id="revSend">Send answer</button></div>
             <label class="lb mt">Or, if you already spoke to the farmer, what you did<input id="revNote" maxlength="500"></label>
             <div class="row mt"><button type="button" class="ghost" id="revDone">Mark as done</button></div><p id="revMsg" class="msg" role="status"></p>`
          : `<p>Waiting for ${esc(c.agronomist || 'an agronomist. This farmer has none: give them one from the overview')}.</p>
             <p class="sm-t">${c.team_told ? `An email goes to ${c.team_told} ${c.team_told === 1 ? 'person' : 'people'} on the escalation list.` : 'No email went out: escalation emails are off, or nobody is on the list in Agrythm Connect, Settings.'}</p>`}</section>` : ''}
        ${c.summary ? `<section class="sec"><h2>Summary</h2><p>${esc(c.summary)}</p></section>` : ''}
        <section class="sec"><h2>Call</h2>
          ${c.recording ? (c.can_download ? '<div id="recBox"><button type="button" class="ghost" id="recLoad">Load the recording</button> <span id="recMsg" class="msg" role="status"></span></div>'
            : '<p class="sm-t">Recorded. Only Admin can open the recording.</p>') : `<p class="sm-t">${noRecord}</p>`}
          <details class="mt"><summary>Transcript</summary>${c.transcript.length ? `<ul class="said">${c.transcript.map((t) => `<li><b>${esc(t.speaker)}</b>${esc(t.text)}</li>`).join('')}</ul>` : `<p class="muted">${c.record === 'here' ? 'Sarvam has not sent the transcript yet.' : 'No transcript.'}</p>`}</details>
          <details><summary>Use and cost</summary>${pairs([['Counted in the plan', c.counted ? `Yes, once${c.plan ? ` (${c.plan})` : ''}` : 'No'], ['Length', minutes(c.duration_s)],
            ['Tokens', `${c.tokens.input} in, ${c.tokens.output} out`], ['Gemini', rupees(c.cost.gemini_inr)], ['Phone call', rupees(c.cost.call_inr)], ['Estimated total', rupees(c.cost.total_inr)]])}</details></section>
      </div>`;
    document.getElementById('drawerClose').onclick = () => box.close();
    const load = document.getElementById('recLoad');
    if (load) load.onclick = async () => {
      const msg = document.getElementById('recMsg');
      load.disabled = true; msg.textContent = 'Loading…';
      try {
        const headers = getHeaders();
        if (isHosted() && sessionToken()) headers.Authorization = `Bearer ${sessionToken()}`;
        const r = await fetch(`${isHosted() ? '/api/mock-trust-ai' : ''}/api/consultation/calls/${enc(c.consultation_id)}/recording`, { headers });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`);
        const url = URL.createObjectURL(await r.blob());
        document.getElementById('recBox').innerHTML = `<audio controls src="${url}"></audio><p style="margin-top:6px"><a href="${url}" download="${esc(c.consultation_id)}.wav">Download the recording</a></p>`;
        box.addEventListener('close', () => URL.revokeObjectURL(url), { once: true });
      } catch (e) { msg.textContent = e.message; load.disabled = false; }
    };
    const send = async (body) => {
      const msg = document.getElementById('revMsg');
      const btns = [document.getElementById('revSend'), document.getElementById('revDone')];
      btns.forEach((b) => { b.disabled = true; });
      msg.textContent = 'Saving…';
      try {
        const after = await roleApi(`/api/consultation/calls/${enc(c.consultation_id)}/review`, body);
        consult.filter = null;
        drawCall(box, after);
        const slot = document.getElementById('consultSlot');
        if (slot) await renderConsult(slot);
        loadNotifications();
      } catch (e) { msg.textContent = e.message; btns.forEach((b) => { b.disabled = false; }); }
    };
    if (mine) {
      document.getElementById('revSend').onclick = () => send({ action: 'answer', answer: document.getElementById('revAnswer').value });
      document.getElementById('revDone').onclick = () => send({ action: 'done', note: document.getElementById('revNote').value });
    }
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
    const latest = bills[0];
    slot.innerHTML = `<section class="sec">
      <div class="sechead"><h2>Bill</h2>${latest ? `<span class="pill ${BILL_PILL[latest.status] || 'info'}">${esc(latest.status)}</span>` : '<span class="pill warn">Waiting for the bill</span>'}
        <span class="msg">${esc(state.actor || (f.team && f.team.fpo_operator) || 'FPO')} · advisory v${esc(rx.version || 0)}</span></div>
      <h3 style="margin-top:0">Upload the bill</h3>
      <input type="file" id="fpoCameraInput" accept="image/*" capture="environment" hidden>
      <input type="file" id="fpoUploadInput" accept="image/png,image/jpeg,image/webp" hidden>
      <div class="photo">${selImg ? `<img class="bill-preview" style="margin:0" src="${esc(selImg.dataUrl)}" alt="The bill photo to save">` : 'Photo of the bill: PNG, JPEG or WEBP, up to 5 MB'}</div>
      <div class="seg-row">
        <button type="button" id="fpoTakePhotoBtn">Take Photo</button>
        <button type="button" class="ghost" id="fpoUploadImgBtn">Upload Image</button>
        <span class="msg" id="fpoImgMeta">${selImg ? `${esc(selImg.filename)} ready` : ''}</span>
      </div>
      <div class="seg-row" style="margin-top:12px">
        <label class="tick"><input type="radio" name="fpoFulfil" value="pickup" ${state.fpoFulfilMode !== 'delivery' ? 'checked' : ''}> Pickup</label>
        <label class="tick"><input type="radio" name="fpoFulfil" value="delivery" ${state.fpoFulfilMode === 'delivery' ? 'checked' : ''}> Delivery</label>
        <label class="tick" id="fpoDateWrap" ${state.fpoFulfilMode === 'delivery' ? '' : 'hidden'}>Delivery date <input type="date" id="fpoDeliveryDate" value="${esc(state.fpoDeliveryDate || '')}"></label>
      </div>
      <p class="sm-t mt">Saving reads the bill and checks it against the advisory. A bill that matches tells Connect the products are ready, and the farmer is called. One that does not goes to the agronomist to check.</p>
      <div class="row mt">
        <button type="button" id="fpoSaveBillBtn">Save Bill</button>
        <span id="fpoBillMsg" class="msg"></span>
      </div>
      ${bills.length ? `<h3>Saved bills (${bills.length})</h3>${bills.map((b) => renderReadOnlyBill(b, false, f, true)).join('')}` : ''}
    </section>`;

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

    slot.querySelectorAll('input[name="fpoFulfil"]').forEach((r) => {
      r.onchange = () => {
        if (r.checked) state.fpoFulfilMode = r.value;
        const wrap = document.getElementById('fpoDateWrap');
        if (wrap) wrap.hidden = state.fpoFulfilMode !== 'delivery';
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
      const ddate = document.getElementById('fpoDeliveryDate') ? document.getElementById('fpoDeliveryDate').value : '';
      const btn = document.getElementById('fpoSaveBillBtn');
      btn.disabled = true;
      msg.textContent = 'Saving bill & running OCR check…';
      try {
        await roleApi(`/api/farmers/${encodeURIComponent(f.farmer_id)}/bills`, {
          image_data: state.selectedImage.dataUrl,
          filename: state.selectedImage.filename,
          content_type: state.selectedImage.contentType,
          fulfilment_mode: mode,
          delivery_date: mode === 'delivery' ? ddate : '',
          idempotency_key: state.selectedImage.idempotencyKey,
        });
        state.selectedImage = null;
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
      slot.innerHTML = '';                       // nothing to show until the FPO saves a bill (the rail says where it stands)
      return;
    }
    const pending = bills.some((b) => b.status === 'Needs Agronomist Review');
    const latestStatus = (bills[0] && bills[0].status) || 'All Ready';
    const cardPill = pending ? 'warn' : (BILL_PILL[latestStatus] || 'ok');
    const cardLabel = pending ? 'Needs Agronomist Review' : (latestStatus === 'Rejected' ? 'Rejected · Awaiting Corrected Bill' : 'All Ready');
    slot.innerHTML = `<section class="sec">
      <div class="sechead">
        <h2>${pending ? 'FPO bill to review' : `FPO bill${bills.length === 1 ? '' : 's'}`}</h2>
        <span class="pill ${cardPill}">${esc(cardLabel)}</span>
      </div>
      ${bills.map((b) => (state.role === 'agronomist' && b.status === 'Needs Agronomist Review' && b.assigned_agronomist === state.actor)
        ? renderAgronomistEditableBill(b, f)
        : renderReadOnlyBill(b, state.role === 'admin', f)).join('')}
    </section>`;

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
        if (di) di.hidden = sel.value !== 'delivery';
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
            total_cost: Number(totalVal),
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
          msg.textContent = 'Enter a reason first.';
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

  // what the agronomist advised: the FPO checks the bill against this
  function renderFpoApprovedAdvisory(f) {
    const rx = f.prescription || {};
    if (rx.status !== 'approved') {
      return `<section class="sec"><h2>Approved Advisory</h2>
        <p class="muted">No approved advisory yet (${esc(rx.status || 'draft')}). The agronomist approves it first.</p></section>`;
    }
    const items = rx.items || [];
    return `<section class="sec">
      <div class="sechead"><h2>Advised</h2><span class="pill ok">Approved v${esc(rx.version)}</span>
        <span class="msg">by ${esc(rx.approved_by || '')}${rx.approved_on ? ' on ' + esc(rx.approved_on) : ''}</span></div>
      ${items.length ? `<div class="tw"><table>
        <thead><tr><th>Product</th><th>Buy</th><th>Spray dose</th><th>When</th></tr></thead>
        <tbody>${items.map((it) => `<tr>
          <td><b>${esc(it.product || '')}</b></td>
          <td>${it.purchase_quantity != null && it.purchase_quantity !== '' ? `${esc(it.purchase_quantity)} ${esc(it.purchase_unit || '')}` : '<span class="pill warn">Not set: needs review</span>'}</td>
          <td class="muted">${esc(it.dose || '-')}</td>
          <td class="muted">${esc(it.timing || '-')}</td>
        </tr>`).join('')}</tbody>
      </table></div>` : '<p class="muted">No products listed.</p>'}
      ${rx.notes ? `<p class="sm-t mt"><b>Also:</b> ${esc(rx.notes)}</p>` : ''}
    </section>`;
  }

  function renderFpoFarmerCropSummary(slot, f) {
    if (!slot) return;
    if (state.role !== 'fpo') {
      slot.innerHTML = '';
      return;
    }
    const loc = f.location || {};
    const c = f.crop_cycle || {};
    slot.innerHTML = `<details class="sec" style="padding-top:6px;padding-bottom:6px"><summary>Farmer and crop</summary>
      <dl>
        <dt>Village</dt><dd>${esc(loc.village || '-')}</dd>
        <dt>Taluk</dt><dd>${esc(loc.taluk || '-')}</dd>
        <dt>District</dt><dd>${esc(loc.district || '-')}</dd>
        <dt>Crop</dt><dd>${esc(c.crop || '-')}</dd>
        <dt>Variety</dt><dd>${esc(c.variety || '-')}</dd>
        <dt>Season</dt><dd>${esc(c.season || '-')}</dd>
        <dt>Stage</dt><dd>${esc(c.stage || '-')}</dd>
      </dl>
    </details>`;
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

    if (visitCard) visitCard.hidden = isFpo;
    if (casesCard) casesCard.hidden = isFpo;
    if (eventsCard) eventsCard.hidden = isFpo;
    if (detailGrid) detailGrid.hidden = isFpo;
    if (editBtn) editBtn.hidden = !isAdmin;
    if (removeBtn) removeBtn.hidden = !isAdmin;
    if (advControls) advControls.hidden = isFpo;
    if (advFpoNote) advFpoNote.hidden = true;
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
        const ops = Array.from(new Set([...(state.rolesMeta.fpo_operators || []), (f.team && f.team.fpo_operator) || ''].filter(Boolean)));
        const curOp = (f.team && f.team.fpo_operator) || ops[0] || '';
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
        const fpoMail = document.getElementById('fpoEmail');
        if (fpoMail) fpoMail.disabled = !avail;
        if (fpoHint) {
          fpoHint.textContent = '';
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
    renderFpoBillPanel(document.getElementById('fpoBillSlot'), f);
    renderBillsCard(document.getElementById('agroBillsSlot'), f);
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
    renderAdminOverview,
    renderConsult,
    openConsultCall,
  };
})();
