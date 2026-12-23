(function () {
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  const MIC_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><line x1="12" y1="17" x2="12" y2="22"/></svg>';
  const STOP_ICON = '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>';

  const POLISH_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/></svg>';

  const MIC_TARGETS = {
    advisory: {
      inputId: 'fieldNotesInput',
      btnId: 'micBtn',
      badgeId: 'micListeningBadge',
      statusId: 'micStatus',
      interimId: 'micInterim',
      idleLabel: 'Dictate advisory (English)',
      unsupportedMsg: 'Voice dictation unavailable in this browser — type or paste field notes below.',
    },
    visit: {
      inputId: 'obs',
      btnId: 'visitMicBtn',
      badgeId: 'visitMicListeningBadge',
      statusId: 'visitMicStatus',
      interimId: 'visitMicInterim',
      idleLabel: 'Dictate observation (English)',
      unsupportedMsg: 'Voice dictation unavailable in this browser — type or paste observations above.',
    },
  };

  const state = {
    farmerId: '',
    plotId: '',
    notesByFarmer: {},
    previewByFarmer: {},
    visitPreviewByFarmer: {},
    activeMicTarget: '',
    recognition: null,
    interimText: '',
    micStatusByTarget: {
      advisory: { msg: '', isError: false },
      visit: { msg: '', isError: false },
    },
  };

  function getSpeechRecognitionCtor() {
    return window.SpeechRecognition || window.webkitSpeechRecognition || null;
  }

  function appendTranscript(targetKey, chunk) {
    const clean = String(chunk || '').trim();
    if (!clean) return;
    const cfg = MIC_TARGETS[targetKey];
    if (!cfg) return;
    // one box (user, 14 Dec 2026): a custom advisory is dictated straight into "Advice for the farmer"; a product
    // advisory into a hidden buffer that is turned into the step rows
    // the box chosen when the mic was pressed: switching Product/Custom never moves the words (user, 14 Dec 2026)
    const box = document.getElementById(state.micBox || (targetKey === 'advisory' && isCustom() ? 'rxadvice' : cfg.inputId));
    if (!box) return;
    const cur = box.value || '';
    const sep = cur && !/\s$/.test(cur) ? ' ' : '';
    box.value = cur + sep + clean;
    if (typeof window.keepDraft === 'function') window.keepDraft();
    if (targetKey === 'advisory' && state.farmerId) {
      state.notesByFarmer[state.farmerId] = box.value;
    }
  }

  function updateMicUiForTarget(targetKey) {
    const cfg = MIC_TARGETS[targetKey];
    if (!cfg) return;
    const isListening = state.activeMicTarget === targetKey;
    const sr = getSpeechRecognitionCtor();
    const st = state.micStatusByTarget[targetKey] || { msg: '', isError: false };

    const btn = document.getElementById(cfg.btnId);
    const badge = document.getElementById(cfg.badgeId);
    const statusEl = document.getElementById(cfg.statusId);
    const interimEl = document.getElementById(cfg.interimId);

    if (btn) {
      btn.innerHTML = isListening ? STOP_ICON : MIC_ICON;      // a mic inside the box, like a chat app
      btn.classList.toggle('listening', isListening);
      btn.classList.toggle('ghost', !isListening);
      btn.disabled = !sr && !isListening;
      btn.title = !sr
        ? 'Browser speech recognition is unavailable here; type or paste text instead'
        : (isListening ? 'Stop voice dictation' : cfg.idleLabel);
    }
    if (badge) badge.style.display = isListening ? 'inline-block' : 'none';
    if (statusEl) {
      const msg = !sr && !st.msg ? cfg.unsupportedMsg : st.msg;
      statusEl.textContent = msg;
      statusEl.style.color = st.isError ? 'var(--red)' : 'var(--muted)';
    }
    if (interimEl) {
      const txt = isListening ? state.interimText : '';
      interimEl.style.display = txt ? 'block' : 'none';
      interimEl.textContent = txt ? `Hearing: ${txt}` : '';
    }
  }

  function updateAllMicUi() {
    updateMicUiForTarget('advisory');
    updateMicUiForTarget('visit');
  }

  function stopRecognition(statusText) {
    const prevTarget = state.activeMicTarget;
    if (state.recognition) {
      const rec = state.recognition;
      state.recognition = null;
      try {
        rec.onresult = null;
        rec.onerror = null;
        rec.onend = null;
        rec.stop();
      } catch (_) {}
    }
    state.activeMicTarget = '';
    state.micBox = '';
    state.interimText = '';
    if (statusText !== undefined && prevTarget && state.micStatusByTarget[prevTarget]) {
      state.micStatusByTarget[prevTarget] = { msg: statusText, isError: false };
    }
    updateAllMicUi();
  }

  // fewer clicks (MoM 13 Dec 2026): stopping the dictation polishes it and puts it straight in the form, still editable
  function afterDictation(targetKey) {
    if (targetKey === 'visit') polishVisitObservation();
    else if (targetKey === 'advisory') polishNotes();
  }

  function toggleMic(targetKey) {
    if (state.activeMicTarget === targetKey) {
      stopRecognition('');
      afterDictation(targetKey);
      return;
    }
    if (state.activeMicTarget) {
      stopRecognition('Dictation stopped.');
    }
    const SpeechRec = getSpeechRecognitionCtor();
    if (!SpeechRec) {
      state.micStatusByTarget[targetKey] = {
        msg: 'Speech recognition is not supported in this browser — existing notes preserved.',
        isError: true,
      };
      updateMicUiForTarget(targetKey);
      return;
    }

    let rec;
    try {
      rec = new SpeechRec();
      rec.lang = 'en-IN';
      rec.continuous = true;
      rec.interimResults = true;
    } catch (e) {
      state.micStatusByTarget[targetKey] = {
        msg: `Could not start voice dictation (${e.message || 'error'}) — existing notes preserved.`,
        isError: true,
      };
      updateMicUiForTarget(targetKey);
      return;
    }

    state.recognition = rec;
    state.activeMicTarget = targetKey;
    state.micBox = targetKey === 'advisory' && isCustom() ? 'rxadvice' : MIC_TARGETS[targetKey].inputId;
    state.interimText = '';
    state.micStatusByTarget[targetKey] = { msg: 'Listening… press the mic again when you are done.', isError: false };
    updateAllMicUi();

    rec.onresult = (event) => {
      let interim = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const res = event.results[i];
        const transcript = res && res[0] ? String(res[0].transcript || '') : '';
        if (res.isFinal) {
          appendTranscript(targetKey, transcript);
        } else {
          interim += (interim ? ' ' : '') + transcript.trim();
        }
      }
      state.interimText = interim.trim();
      updateMicUiForTarget(targetKey);
    };

    rec.onerror = (event) => {
      const code = String((event && event.error) || 'error');
      if (code === 'no-speech' || code === 'aborted') return;   // a pause: keep listening (user, 14 Dec 2026)
      const friendly = {
        'not-allowed': 'Microphone permission denied — existing notes preserved; keep typing.',
        'service-not-allowed': 'Microphone permission blocked — existing notes preserved; keep typing.',
        'no-speech': 'No speech detected — existing notes preserved.',
        'audio-capture': 'No microphone detected — existing notes preserved; keep typing.',
        'network': 'Speech recognition network error — existing notes preserved; keep typing.',
      }[code] || `Speech recognition error (${code}) — existing notes preserved.`;
      state.recognition = null;
      state.activeMicTarget = '';
      state.interimText = '';
      state.micStatusByTarget[targetKey] = { msg: friendly, isError: code !== 'no-speech' };
      updateAllMicUi();
    };

    rec.onend = () => {
      // the browser stops by itself after a few seconds of silence: listen again, so what is said next is added to
      // what was said before; only the mic button ends the dictation (user, 14 Dec 2026)
      if (state.activeMicTarget === targetKey && state.recognition === rec) {
        try {
          rec.start();
          return;
        } catch (_) { /* could not listen again: end the dictation below */ }
        state.recognition = null;
        state.activeMicTarget = '';
        state.interimText = '';
        updateAllMicUi();
        afterDictation(targetKey);
      }
    };

    try {
      rec.start();
    } catch (e) {
      state.recognition = null;
      state.activeMicTarget = '';
      state.micStatusByTarget[targetKey] = {
        msg: `Could not start microphone (${e.message || 'error'}) — existing notes preserved.`,
        isError: true,
      };
      updateAllMicUi();
    }
  }

  async function requestPolishNotes(rawText, mode = '') {
    const hosted = typeof location !== 'undefined' && String(location.pathname || '').startsWith('/mock-trust-ai');
    const token = (() => { try { return localStorage.getItem('gate0_session_token') || ''; } catch { return ''; } })();
    const headers = window.Panels ? window.Panels.getHeaders() : {};
    if (hosted && token) headers.Authorization = `Bearer ${token}`;
    headers['Content-Type'] = 'application/json';
    const url = `${hosted ? '/api/mock-trust-ai' : ''}/api/farmers/${encodeURIComponent(state.farmerId)}/advisory/polish-notes`;
    const resp = await fetch(url, {
      method: 'POST',
      headers,
      body: JSON.stringify({ notes: rawText, plot_id: state.plotId, mode }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
    return data;
  }

  function renderComparisonHtml(preview, originalId, flagsId) {
    const flags = Array.isArray(preview.review_flags) ? preview.review_flags : [];
    return `
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
        <div>
          <div style="font-size:12px;font-weight:600;margin-bottom:3px">Original notes (for comparison)</div>
          <pre id="${originalId}" style="margin:0;white-space:pre-wrap;font-family:inherit;font-size:12px;background:#fff;border:1px solid var(--line);border-radius:7px;padding:7px 9px;min-height:66px">${esc(preview.original_notes || '')}</pre>
        </div>
        <div>
          <div style="font-size:12px;font-weight:600;margin-bottom:3px">Phrases needing clarification</div>
          <div id="${flagsId}" style="background:#fff;border:1px solid var(--line);border-radius:7px;padding:7px 9px;min-height:66px;font-size:12px">
            ${flags.length ? `<ul style="margin:0;padding-left:16px">${flags.map((fl) => `<li>${fl.phrase ? `<b>"${esc(fl.phrase)}"</b> ` : ''}<span class="pill warn">${esc(fl.field || 'general')}</span> — ${esc(fl.reason || '')}</li>`).join('')}</ul>` : '<span class="pill ok">No ambiguities flagged</span>'}
          </div>
        </div>
      </div>`;
  }

  function showOverwriteConfirm(confirmBox, msgEl, conflicts, onConfirm, onCancelMsg) {
    confirmBox.style.display = 'block';
    confirmBox.innerHTML = `
      <div style="font-weight:600;color:#7a4f00;margin-bottom:6px">Confirm replacing existing form values</div>
      <div class="muted" style="font-size:12px;margin-bottom:6px">These populated fields already contain text in the form. Review proposed replacements before overwriting:</div>
      <table style="margin-bottom:8px">
        <thead><tr><th>Field</th><th>Current value</th><th>Proposed replacement</th></tr></thead>
        <tbody>${conflicts.map((c) => `<tr>
          <td><b>${esc(c.label)}</b></td>
          <td>${esc(c.current)}</td>
          <td>${esc(c.proposed)}</td>
        </tr>`).join('')}</tbody>
      </table>
      <div class="row">
        <button type="button" class="sm btn-amber confirm-apply-yes">Confirm &amp; Apply</button>
        <button type="button" class="ghost sm confirm-apply-no">Cancel</button>
      </div>`;
    if (msgEl) msgEl.textContent = '';
    confirmBox.querySelector('.confirm-apply-yes').onclick = onConfirm;
    confirmBox.querySelector('.confirm-apply-no').onclick = () => {
      confirmBox.style.display = 'none';
      if (msgEl) {
        msgEl.style.color = 'var(--muted)';
        msgEl.textContent = onCancelMsg;
      }
    };
  }

  // -- Visit Observation Polish & Apply ------------------------------------------------------------------------------
  function applyVisitObservation(nextObs) {
    const obsEl = document.getElementById('obs');
    if (obsEl && nextObs) obsEl.value = nextObs;
    const confirmBox = document.getElementById('visitApplyConfirmBox');
    if (confirmBox) confirmBox.style.display = 'none';
    const msg = document.getElementById('visitApplyMsg');
    if (msg) {
      msg.style.color = nextObs ? 'var(--green)' : 'var(--amber)';
      msg.textContent = nextObs
        ? 'Updated Field Visit Observations above (not saved yet; no farmer call triggered).'
        : 'Observation preview is blank; existing Visit Observations kept.';
    }
  }

  function handleVisitApplyClick() {
    const prevObsEl = document.getElementById('visitPrevObs');
    const proposed = prevObsEl ? String(prevObsEl.value || '').trim() : '';
    const obsEl = document.getElementById('obs');
    const current = obsEl ? String(obsEl.value || '').trim() : '';
    const msg = document.getElementById('visitApplyMsg');
    const confirmBox = document.getElementById('visitApplyConfirmBox');

    if (!proposed) {
      if (confirmBox) confirmBox.style.display = 'none';
      if (msg) {
        msg.style.color = 'var(--amber)';
        msg.textContent = 'Observation preview is blank; existing Visit Observations kept.';
      }
      return;
    }
    if (current && current !== proposed && confirmBox) {
      showOverwriteConfirm(
        confirmBox,
        msg,
        [{ label: 'Visit Observations', current, proposed }],
        () => applyVisitObservation(String((document.getElementById('visitPrevObs') || {}).value || '').trim()),
        'Apply cancelled; Visit Observations left unchanged.',
      );
      return;
    }
    applyVisitObservation(proposed);
  }

  function renderVisitPreview(preview) {
    const host = document.getElementById('visitObsPreview');
    if (!host) return;
    if (!preview) {
      host.style.display = 'none';
      host.innerHTML = '';
      return;
    }
    host.style.display = 'block';
    host.innerHTML = `
      <div class="subpanel" style="margin-top:8px;border-color:#bcd9c5;background:#f7fbf8">
        <div class="cardhead" style="margin-bottom:4px">
          <b style="font-size:13px;color:var(--green)">Editable Visit Observation Preview (Review before applying)</b>
          <span class="muted" style="font-size:11px">${preview.model ? `Model: ${esc(preview.model)}` : ''}</span>
        </div>
        ${renderComparisonHtml(preview, 'visitPreviewOriginal', 'visitPreviewFlags')}
        <div style="margin-top:6px">
          <label style="font-size:12px;font-weight:600;display:block;margin-bottom:3px">Polished visit observation</label>
          <textarea id="visitPrevObs" rows="2">${esc(preview.observation || '')}</textarea>
        </div>
        <div id="visitApplyConfirmBox" class="subpanel" style="display:none;border-color:var(--amber);background:var(--amber-l)"></div>
        <div class="row" style="margin-top:4px">
          <button type="button" id="visitApplyBtn">Apply to visit observation</button>
          <button type="button" id="visitDiscardBtn" class="ghost sm">Discard preview</button>
          <span id="visitApplyMsg" class="msg"></span>
        </div>
      </div>`;

    document.getElementById('visitApplyBtn').onclick = handleVisitApplyClick;
    document.getElementById('visitDiscardBtn').onclick = () => {
      if (state.farmerId) delete state.visitPreviewByFarmer[state.farmerId];
      renderVisitPreview(null);
    };
  }

  async function polishVisitObservation() {
    const obsEl = document.getElementById('obs');
    const btn = document.getElementById('visitPolishBtn');
    const msg = document.getElementById('visitPolishMsg');
    const raw = obsEl ? String(obsEl.value || '').trim() : '';
    if (!raw) {
      if (msg) {
        msg.style.color = 'var(--red)';
        msg.textContent = 'Type, paste, or dictate visit observations first.';
      }
      return;
    }
    if (btn) btn.disabled = true;
    if (msg) {
      msg.style.color = 'var(--muted)';
      msg.textContent = 'Polishing visit observation…';
    }
    try {
      const data = await requestPolishNotes(raw);
      const polished = String((data && data.observation) || '').trim();
      if (polished && obsEl) obsEl.value = polished;               // straight into the observation, still editable
      state.lastRawObs = raw;
      if (polished) {
        askOkay('visitPolishMsg', 'Polished.', () => { if (obsEl) obsEl.value = raw; });
      } else if (msg) {
        msg.style.color = 'var(--amber)';
        msg.textContent = 'Nothing to polish; your observation is unchanged.';
      }
    } catch (e) {
      if (msg) {
        msg.style.color = 'var(--red)';
        msg.textContent = e.message || 'Cleanup failed; your visit observations are unchanged.';
      }
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  // -- Advisory Field Notes Polish & Apply ---------------------------------------------------------------------------
  function previewStepRow(it) {
    const cols = ['technical', 'product', 'dose', 'purchase_quantity', 'purchase_unit', 'method', 'timing'];
    return `<tr class="prev-step">
      ${cols.map((k) => {
        const ph = k === 'purchase_quantity' ? 'qty' : (k === 'purchase_unit' ? 'unit' : '');
        const val = it && it[k] != null ? it[k] : '';
        return `<td><input data-pk="${k}" value="${esc(val)}" placeholder="${ph}" style="width:100%"></td>`;
      }).join('')}
      <td><button type="button" class="ghost sm prev-del-row" title="Remove row">×</button></td>
    </tr>`;
  }

  function readPreviewValues() {
    const obsEl = document.getElementById('prevObs');
    const diagEl = document.getElementById('prevDiagnosis');
    const notesEl = document.getElementById('prevNotes');
    const items = [];
    document.querySelectorAll('#prevSteps .prev-step').forEach((tr) => {
      const row = {};
      tr.querySelectorAll('input').forEach((inp) => {
        const k = inp.dataset.pk;
        const v = String(inp.value || '').trim();
        if ((k === 'purchase_quantity' || k === 'purchase_unit') && !v) return;
        if (k === 'purchase_quantity') {
          const num = Number(v);
          if (!Number.isNaN(num) && num > 0) row[k] = num;
        } else {
          row[k] = v;
        }
      });
      if (row.product || row.technical || row.dose || row.method || row.timing || row.purchase_quantity != null) {
        items.push({
          ...(row.technical ? { technical: row.technical } : {}),
          product: row.product || '',
          dose: row.dose || '',
          ...(row.purchase_quantity != null ? { purchase_quantity: row.purchase_quantity } : {}),
          ...(row.purchase_unit ? { purchase_unit: row.purchase_unit } : {}),
          method: row.method || '',
          timing: row.timing || '',
        });
      }
    });
    return {
      observation: obsEl ? String(obsEl.value || '').trim() : '',
      diagnosis: diagEl ? String(diagEl.value || '').trim() : '',
      items,
      notes: notesEl ? String(notesEl.value || '').trim() : '',
    };
  }

  function formatStepsSummary(items) {
    return items.map((it) => {
      const bits = [it.product || '(unspecified product)', it.dose, it.timing].filter(Boolean);
      const pq = it.purchase_quantity != null ? `buy ${it.purchase_quantity}${it.purchase_unit ? ' ' + it.purchase_unit : ''}` : '';
      if (pq) bits.push(pq);
      return bits.join(' · ');
    }).join('; ');
  }

  function currentFormSteps() {
    const out = [];
    document.querySelectorAll('#steps .step').forEach((tr) => {
      const row = {};
      let any = false;
      tr.querySelectorAll('input:not([type=checkbox])').forEach((inp) => {
        const k = inp.dataset.k;
        const v = String(inp.value || '').trim();
        if (v) any = true;
        row[k] = v;
      });
      if (any) out.push(row);
    });
    return out;
  }

  function sameSteps(a, b) {
    if (a.length !== b.length) return false;
    const keys = ['technical', 'product', 'dose', 'purchase_quantity', 'purchase_unit', 'method', 'timing'];
    return a.every((rowA, idx) => {
      const rowB = b[idx];
      return keys.every((k) => String(rowA[k] ?? '').trim() === String(rowB[k] ?? '').trim());
    });
  }

  function collectConflicts(reviewed) {
    const conflicts = [];
    const obsEl = document.getElementById('obs');
    const diagEl = document.getElementById('rxdiagnosis');
    const notesEl = document.getElementById('rxnotes');

    const curObs = obsEl ? String(obsEl.value || '').trim() : '';
    if (reviewed.observation && curObs && curObs !== reviewed.observation) {
      conflicts.push({ label: 'Field Visit Observations', current: curObs, proposed: reviewed.observation });
    }
    const curDiag = diagEl ? String(diagEl.value || '').trim() : '';
    if (reviewed.diagnosis && curDiag && curDiag !== reviewed.diagnosis) {
      conflicts.push({ label: 'Diagnosis', current: curDiag, proposed: reviewed.diagnosis });
    }
    const curSteps = currentFormSteps();
    if (reviewed.items.length && curSteps.length && !sameSteps(curSteps, reviewed.items)) {
      conflicts.push({
        label: 'Advisory steps',
        current: formatStepsSummary(curSteps),
        proposed: formatStepsSummary(reviewed.items),
      });
    }
    const curNotes = notesEl ? String(notesEl.value || '').trim() : '';
    if (reviewed.notes && curNotes && curNotes !== reviewed.notes) {
      conflicts.push({ label: 'Advisory notes', current: curNotes, proposed: reviewed.notes });
    }
    return conflicts;
  }

  function applyReviewedToForm(reviewed) {
    const updated = [];
    const obsEl = document.getElementById('obs');
    const diagEl = document.getElementById('rxdiagnosis');
    const stepsEl = document.getElementById('steps');
    const notesEl = document.getElementById('rxnotes');

    if (reviewed.observation && obsEl) {
      obsEl.value = reviewed.observation;
      updated.push('Visit Observations');
    }
    if (reviewed.diagnosis && diagEl) {
      diagEl.value = reviewed.diagnosis;
      updated.push('Diagnosis');
    }
    if (reviewed.items.length && stepsEl && typeof window.stepRow === 'function') {
      stepsEl.innerHTML = reviewed.items.map((it) => window.stepRow(it)).join('');
      updated.push('Advisory steps');
    }
    if (reviewed.notes && notesEl) {
      notesEl.value = reviewed.notes;
      updated.push('Advisory notes');
    }

    const confirmBox = document.getElementById('applyConfirmBox');
    if (confirmBox) confirmBox.style.display = 'none';
    const msg = document.getElementById('applyPreviewMsg');
    if (msg) {
      msg.style.color = updated.length ? 'var(--green)' : 'var(--amber)';
      msg.textContent = updated.length
        ? `Applied (${updated.join(', ')}) to the form (not saved yet; no farmer call triggered). Review and click Save draft when ready.`
        : 'No populated fields in the preview to apply. Existing form values were kept.';
    }
  }

  function handleApplyClick() {
    const reviewed = readPreviewValues();
    const msg = document.getElementById('applyPreviewMsg');
    const confirmBox = document.getElementById('applyConfirmBox');
    if (!reviewed.observation && !reviewed.diagnosis && !reviewed.items.length && !reviewed.notes) {
      if (confirmBox) confirmBox.style.display = 'none';
      if (msg) {
        msg.style.color = 'var(--amber)';
        msg.textContent = 'No populated fields in the preview to apply. Existing form values were kept.';
      }
      return;
    }
    const conflicts = collectConflicts(reviewed);
    if (conflicts.length && confirmBox) {
      showOverwriteConfirm(
        confirmBox,
        msg,
        conflicts,
        () => applyReviewedToForm(readPreviewValues()),
        'Apply cancelled; existing form values left unchanged.',
      );
      return;
    }
    applyReviewedToForm(reviewed);
  }

  function bindPreviewRowButtons() {
    document.querySelectorAll('#prevSteps .prev-del-row').forEach((btn) => {
      btn.onclick = () => {
        const tr = btn.closest('tr');
        if (tr) tr.remove();
        const emptyEl = document.getElementById('prevStepsEmpty');
        if (emptyEl) emptyEl.style.display = document.querySelectorAll('#prevSteps .prev-step').length ? 'none' : 'block';
      };
    });
  }

  function renderPreview(preview) {
    const host = document.getElementById('fieldNotesPreview');
    if (!host) return;
    if (!preview) {
      host.style.display = 'none';
      host.innerHTML = '';
      return;
    }
    const items = Array.isArray(preview.items) ? preview.items : [];
    host.style.display = 'block';
    host.innerHTML = `
      <div class="subpanel" style="margin-top:10px;border-color:#c5d8ef;background:#f8fbff">
        <div class="cardhead" style="margin-bottom:4px">
          <b style="font-size:13px;color:var(--blue)">Editable AI Preview (Review before applying)</b>
          <span class="muted" style="font-size:11px">${preview.model ? `Model: ${esc(preview.model)}` : ''}</span>
        </div>
        ${renderComparisonHtml(preview, 'previewOriginalNotes', 'previewReviewFlags')}
        <div style="margin-top:6px">
          <label style="font-size:12px;font-weight:600;display:block;margin-bottom:3px">Polished observation <span class="muted" style="font-weight:400">(maps to Field Visit Observations)</span></label>
          <textarea id="prevObs" rows="2">${esc(preview.observation || '')}</textarea>
        </div>
        <div>
          <label style="font-size:12px;font-weight:600;display:block;margin-bottom:3px">Diagnosis <span class="muted" style="font-weight:400">(left blank unless explicitly stated)</span></label>
          <input id="prevDiagnosis" value="${esc(preview.diagnosis || '')}" placeholder="Blank unless agronomist explicitly stated a diagnosis" style="width:100%">
        </div>
        <div>
          <div class="row" style="justify-content:space-between;margin-bottom:3px">
            <label style="font-size:12px;font-weight:600">Extracted advisory steps <span class="muted" style="font-weight:400">(blank when no treatment stated)</span></label>
            <button type="button" id="prevAddStepBtn" class="ghost sm">+ Row</button>
          </div>
          <div id="prevStepsEmpty" class="muted" style="font-size:12px;margin-bottom:4px;display:${items.length ? 'none' : 'block'}">No treatment steps extracted from notes (existing advisory steps in the form will be left untouched).</div>
          <table>
            <thead><tr><th>Technical name</th><th>Brand</th><th>Spray dose</th><th>Purchase qty</th><th>Unit</th><th>How</th><th>When</th><th></th></tr></thead>
            <tbody id="prevSteps">${items.map(previewStepRow).join('')}</tbody>
          </table>
        </div>
        <div>
          <label style="font-size:12px;font-weight:600;display:block;margin-bottom:3px">Additional advisory notes</label>
          <textarea id="prevNotes" rows="2" placeholder="Blank unless explicitly stated">${esc(preview.notes || '')}</textarea>
        </div>
        <div id="applyConfirmBox" class="subpanel" style="display:none;border-color:var(--amber);background:var(--amber-l)"></div>
        <div class="row" style="margin-top:4px">
          <button type="button" id="applyPreviewBtn">Apply to advisory form</button>
          <button type="button" id="discardPreviewBtn" class="ghost sm">Discard preview</button>
          <span id="applyPreviewMsg" class="msg"></span>
        </div>
      </div>`;

    bindPreviewRowButtons();
    document.getElementById('prevAddStepBtn').onclick = () => {
      document.getElementById('prevSteps').insertAdjacentHTML('beforeend', previewStepRow({}));
      const emptyEl = document.getElementById('prevStepsEmpty');
      if (emptyEl) emptyEl.style.display = 'none';
      bindPreviewRowButtons();
    };
    document.getElementById('applyPreviewBtn').onclick = handleApplyClick;
    document.getElementById('discardPreviewBtn').onclick = () => {
      if (state.farmerId) delete state.previewByFarmer[state.farmerId];
      renderPreview(null);
    };
  }

  function isCustom() {
    return typeof window.advKind === 'function' && window.advKind() === 'custom';
  }

  // the polish applies by itself; the only choice is to take it back (user, 14 Dec 2026)
  function askOkay(msgId, text, onUndo) {
    const msg = document.getElementById(msgId);
    if (typeof window.keepDraft === 'function') window.keepDraft();
    if (!msg) return;
    msg.style.color = 'var(--green)';
    msg.innerHTML = `${esc(text)} <button type="button" class="lnk" data-undo>Undo polish</button>`;
    msg.querySelector('[data-undo]').onclick = () => { onUndo(); msg.textContent = '';
      if (typeof window.keepDraft === 'function') window.keepDraft(); };
  }

  // a one-way call plays the text exactly as it was typed or pasted: nothing may rewrite it (user, 20 Dec 2026)
  const isOneWay = () => isCustom() && typeof window.oneWay === 'function' && window.oneWay();

  async function polishNotes() {
    if (isOneWay()) return;
    const custom = isCustom();
    const box = document.getElementById(custom ? 'rxadvice' : 'fieldNotesInput');
    const btn = document.getElementById('polishNotesBtn');
    const msg = document.getElementById('polishMsg');
    const raw = box ? String(box.value || '').trim() : '';
    if (!raw) {
      if (msg) {
        msg.style.color = 'var(--red)';
        msg.textContent = '';
      }
      return;
    }
    if (btn) btn.disabled = true;
    if (msg) {
      msg.style.color = 'var(--muted)';
      msg.textContent = 'Polishing…';
    }
    const diagEl = document.getElementById('rxdiagnosis');
    try {
      const data = await requestPolishNotes(raw, custom ? 'advice' : '');
      if (custom) {
        if (isOneWay() || box.value.trim() !== raw) {      // switched to one-way, or typed on, while it was polishing
          if (msg) msg.textContent = '';
          return;
        }
        const before = { advice: box.value, diag: diagEl ? diagEl.value : '' };
        box.value = String((data && (data.notes || data.observation)) || raw).trim();   // advice mode: in notes
        if (data && data.diagnosis && diagEl) diagEl.value = data.diagnosis;
        askOkay('polishMsg', 'Polished.', () => { box.value = before.advice; if (diagEl) diagEl.value = before.diag; });
        return;
      }
      const stepsEl = document.getElementById('steps');
      const notesEl = document.getElementById('rxnotes');
      const before = { steps: stepsEl ? stepsEl.innerHTML : '', notes: notesEl ? notesEl.value : '', diag: diagEl ? diagEl.value : '', raw };
      const items = Array.isArray(data && data.items) ? data.items : [];
      applyReviewedToForm({ observation: '', diagnosis: String((data && data.diagnosis) || '').trim(), items,
        notes: String((data && data.notes) || '').trim() });
      if (!items.length && !(data && (data.diagnosis || data.notes))) {
        if (msg) { msg.style.color = 'var(--amber)'; msg.textContent = 'No products or steps were heard; the advisory is unchanged.'; }
        return;
      }
      askOkay('polishMsg', `Filled ${items.length} step${items.length === 1 ? '' : 's'}.`, () => {
        if (stepsEl) stepsEl.innerHTML = before.steps;
        if (notesEl) notesEl.value = before.notes;
        if (diagEl) diagEl.value = before.diag;
      });
    } catch (e) {
      if (msg) {
        msg.style.color = 'var(--red)';
        msg.textContent = e.message || 'Polishing failed; nothing was changed.';
      }
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function renderForFarmer(f) {
    stopRecognition();
    const advSlot = document.getElementById('fieldNotesSlot');
    const visitSlot = document.getElementById('visitNotesSlot');
    if (!f) return;
    const role = window.Panels ? window.Panels.getState().role : 'admin';
    if (role === 'fpo') {                          // the agronomist and the admin write visits and advisories
      if (advSlot) advSlot.innerHTML = '';
      if (visitSlot) visitSlot.innerHTML = '';
      return;
    }

    state.farmerId = f.farmer_id || '';
    state.plotId = (f.farm && f.farm.plot_id) || '';
    state.micStatusByTarget = {
      advisory: { msg: '', isError: false },
      visit: { msg: '', isError: false },
    };

    if (visitSlot) {
      visitSlot.innerHTML = `
        <div style="margin-top:6px">
          <div class="tools" id="visitTools">
            <button type="button" id="visitMicBtn" class="iconbtn ghost" aria-label="Speak the observation"></button>
            <button type="button" id="visitPolishBtn" class="iconbtn polishbtn" title="Polish" aria-label="Polish the observation">${POLISH_ICON}</button>
          </div>
          <div id="visitMicInterim" class="muted" style="font-size:12px;font-style:italic;display:none;margin-bottom:4px"></div>
          <span id="visitMicListeningBadge" class="pill bad" style="display:none">● Listening (English)…</span>
          <span id="visitMicStatus" class="muted" style="font-size:12px"></span>
          <div id="visitPolishMsg" class="msg" style="margin-left:0"></div>
          <div id="visitObsPreview" style="display:none"></div>
        </div>`;
      document.getElementById('visitMicBtn').onclick = () => toggleMic('visit');
      const obsBox = document.getElementById('obs');          // typed text is polished when the box is left
      if (obsBox) obsBox.onchange = polishVisitObservation;
      document.getElementById('visitPolishBtn').onclick = polishVisitObservation;
      renderVisitPreview(state.visitPreviewByFarmer[state.farmerId] || null);
    }

    if (advSlot) {
      const savedNotes = state.notesByFarmer[state.farmerId] || '';
      advSlot.innerHTML = `
        <div style="margin:0 0 4px 0">
          <div class="composer" id="productComposer">
            <textarea id="fieldNotesInput" rows="3" aria-label="Say or type the advice" placeholder="Say or type the advice: products, dose, when. Polish fills the steps below.">${esc(savedNotes)}</textarea>
          </div>
          <div class="tools" id="advTools">
            <button type="button" id="micBtn" class="iconbtn ghost" aria-label="Speak the advisory"></button>
            <button type="button" id="polishNotesBtn" class="iconbtn polishbtn" title="Polish" aria-label="Polish the advisory">${POLISH_ICON}</button>
          </div>
          <div id="micInterim" class="muted" style="font-size:12px;font-style:italic;display:none"></div>
          <span id="micListeningBadge" class="pill bad" style="display:none">● Listening (English)…</span>
          <span id="micStatus" class="muted" style="font-size:12px"></span>
          <div id="polishMsg" class="msg" style="margin-left:0"></div>
          <div id="fieldNotesPreview" style="display:none"></div>
        </div>`;

      const inputEl = document.getElementById('fieldNotesInput');
      inputEl.oninput = () => {
        state.notesByFarmer[state.farmerId] = inputEl.value;
      };
      document.getElementById('micBtn').onclick = () => toggleMic('advisory');
      inputEl.onchange = polishNotes;
      document.getElementById('polishNotesBtn').onclick = polishNotes;
      const adviceBox = document.getElementById('rxadvice');
      if (adviceBox) adviceBox.onchange = null;            // a pasted or typed custom script is never polished by itself
      renderPreview(state.previewByFarmer[state.farmerId] || null);
    }

    placeTools();
    updateAllMicUi();
  }

  // the mic and the arrow sit inside the box being written: the advice (custom), the product box, the observation
  function placeTools() {
    const custom = isCustom();
    const adv = document.getElementById('advTools');
    const into = document.getElementById(custom ? 'adviceComposer' : 'productComposer');
    if (adv && into && adv.parentElement !== into) into.appendChild(adv);
    const polish = document.getElementById('polishNotesBtn');
    if (polish) polish.style.display = isOneWay() ? 'none' : '';
    const pc = document.getElementById('productComposer');
    if (pc) pc.style.display = custom ? 'none' : '';
    const vt = document.getElementById('visitTools');
    const oc = document.getElementById('obsComposer');
    if (vt && oc && vt.parentElement !== oc) oc.appendChild(vt);
  }

  // switching Product/Custom ends the dictation; what was said stays in its own box, as said (Polish when wanted)
  function stopMic() {
    if (state.activeMicTarget) stopRecognition('');
  }

  window.FieldNotes = {
    stopMic,
    placeTools,
    renderForFarmer,
    stopRecognition,
    readPreviewValues,
  };
})();
