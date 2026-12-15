(function () {
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  const MIC_TARGETS = {
    advisory: {
      inputId: 'fieldNotesInput',
      btnId: 'micBtn',
      badgeId: 'micListeningBadge',
      statusId: 'micStatus',
      interimId: 'micInterim',
      idleLabel: 'Dictate (English)',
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
    autoPolish: true,
    notesByFarmer: {},
    previewByFarmer: {},
    visitPreviewByFarmer: {},
    visitBackupByFarmer: {},
    advBackupByFarmer: {},
    visitInitialByFarmer: {},
    visitAutoSuppressed: {},
    visitDirtyByFarmer: {},
    lastAdvPolishedInput: {},
    visitTimer: null,
    advTimer: null,
    visitPromise: null,
    advPromise: null,
    dictatedHasText: false,
    activeMicTarget: '',
    recognition: null,
    interimText: '',
    micStatusByTarget: {
      advisory: { msg: '', isError: false },
      visit: { msg: '', isError: false },
    },
  };

  function clearAutoTimers() {
    if (state.visitTimer) { clearTimeout(state.visitTimer); state.visitTimer = null; }
    if (state.advTimer) { clearTimeout(state.advTimer); state.advTimer = null; }
  }

  function syncAutoPolishToggles() {
    ['visitAutoPolishChk', 'advAutoPolishChk'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.checked = Boolean(state.autoPolish);
    });
  }

  function getSpeechRecognitionCtor() {
    return window.SpeechRecognition || window.webkitSpeechRecognition || null;
  }

  function appendTranscript(targetKey, chunk) {
    const clean = String(chunk || '').trim();
    if (!clean) return;
    const cfg = MIC_TARGETS[targetKey];
    if (!cfg) return;
    const box = document.getElementById(cfg.inputId);
    if (!box) return;
    const cur = box.value || '';
    const sep = cur && !/\s$/.test(cur) ? ' ' : '';
    box.value = cur + sep + clean;
    state.dictatedHasText = true;
    if (targetKey === 'visit' && state.farmerId) {
      state.visitDirtyByFarmer[state.farmerId] = true;
      state.visitAutoSuppressed[state.farmerId] = false;
    } else if (targetKey === 'advisory' && state.farmerId) {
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
      btn.textContent = isListening ? 'Stop listening' : cfg.idleLabel;
      btn.classList.toggle('btn-danger', isListening);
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

  function triggerAutoAfterDictation(targetKey) {
    if (!state.autoPolish || !state.dictatedHasText) return;
    state.dictatedHasText = false;
    if (targetKey === 'visit') {
      polishVisitObservation({ auto: true });
    } else if (targetKey === 'advisory') {
      polishNotes({ auto: true });
    }
  }

  function stopRecognition(statusText, { suppressAuto = false } = {}) {
    const prevTarget = state.activeMicTarget;
    const hadText = state.dictatedHasText;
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
    state.interimText = '';
    if (statusText !== undefined && prevTarget && state.micStatusByTarget[prevTarget]) {
      state.micStatusByTarget[prevTarget] = { msg: statusText, isError: false };
    }
    updateAllMicUi();
    if (!suppressAuto && hadText) {
      triggerAutoAfterDictation(prevTarget);
    } else {
      state.dictatedHasText = false;
    }
  }

  function toggleMic(targetKey) {
    if (state.activeMicTarget === targetKey) {
      stopRecognition('Dictation stopped.');
      return;
    }
    if (state.activeMicTarget) {
      stopRecognition('Dictation stopped.', { suppressAuto: true });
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
    state.interimText = '';
    state.dictatedHasText = false;
    state.micStatusByTarget[targetKey] = {
      msg: 'Speak clearly in English. Final segments append without clearing typed text.',
      isError: false,
    };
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
      if (state.activeMicTarget === targetKey) {
        const hadText = state.dictatedHasText;
        state.recognition = null;
        state.activeMicTarget = '';
        state.interimText = '';
        if (!state.micStatusByTarget[targetKey].isError) {
          state.micStatusByTarget[targetKey] = { msg: 'Dictation stopped.', isError: false };
        }
        updateAllMicUi();
        if (hadText) triggerAutoAfterDictation(targetKey);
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

  async function requestPolishNotes(rawText) {
    const hosted = typeof location !== 'undefined' && String(location.pathname || '').startsWith('/mock-trust-ai');
    const token = (() => { try { return sessionStorage.getItem('gate0_session_token') || ''; } catch { return ''; } })();
    const headers = window.Panels ? window.Panels.getHeaders() : {};
    if (hosted && token) headers.Authorization = `Bearer ${token}`;
    headers['Content-Type'] = 'application/json';
    const url = `${hosted ? '/api/mock-trust-ai' : ''}/api/farmers/${encodeURIComponent(state.farmerId)}/advisory/polish-notes`;
    const resp = await fetch(url, {
      method: 'POST',
      headers,
      body: JSON.stringify({ notes: rawText, plot_id: state.plotId }),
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

  // -- Visit Observation Polish & Auto-Apply -------------------------------------------------------------------------
  function applyVisitObservation(nextObs) {
    const obsEl = document.getElementById('obs');
    if (obsEl && nextObs) obsEl.value = nextObs;
    const msg = document.getElementById('visitPolishMsg');
    if (msg) {
      msg.style.color = nextObs ? 'var(--green)' : 'var(--amber)';
      msg.textContent = nextObs
        ? 'Gemini observation applied above — edit directly if needed, then click Visit done or Approve.'
        : 'Gemini returned a blank observation; existing Visit Observations kept.';
    }
  }

  function restoreVisitObservation() {
    const obsEl = document.getElementById('obs');
    const prev = state.farmerId ? state.visitBackupByFarmer[state.farmerId] : undefined;
    if (obsEl && prev !== undefined) obsEl.value = prev;
    if (state.farmerId) {
      delete state.visitPreviewByFarmer[state.farmerId];
      delete state.visitBackupByFarmer[state.farmerId];
      state.visitAutoSuppressed[state.farmerId] = true;
    }
    renderVisitPreview(null);
    const msg = document.getElementById('visitPolishMsg');
    if (msg) {
      msg.style.color = 'var(--muted)';
      msg.textContent = 'Restored previous Visit Observations.';
    }
  }

  function renderVisitPreview(preview) {
    const host = document.getElementById('visitObsPreview');
    if (!host) return;
    if (!preview) {
      host.style.display = 'none';
      host.innerHTML = '';
      return;
    }
    const hasBackup = state.farmerId && state.visitBackupByFarmer[state.farmerId] !== undefined;
    host.style.display = 'block';
    host.innerHTML = `
      <div class="subpanel" style="margin-top:8px;border-color:#bcd9c5;background:#f7fbf8">
        <div class="cardhead" style="margin-bottom:4px">
          <b style="font-size:13px;color:var(--green)">Gemini Polished &amp; Applied to Observations</b>
          <span class="muted" style="font-size:11px">${preview.model ? `Model: ${esc(preview.model)}` : ''}</span>
        </div>
        ${renderComparisonHtml(preview, 'visitPreviewOriginal', 'visitPreviewFlags')}
        <div class="row" style="margin-top:6px">
          ${hasBackup ? '<button type="button" id="visitUndoPolishBtn" class="ghost sm">Undo polish</button>' : ''}
          <button type="button" id="visitDiscardBtn" class="ghost sm">Dismiss</button>
          <span class="muted" style="font-size:12px">Edit the Observations box directly above, then click <b>Visit done</b> or <b>Approve</b>.</span>
        </div>
      </div>`;

    const undoBtn = document.getElementById('visitUndoPolishBtn');
    if (undoBtn) undoBtn.onclick = restoreVisitObservation;
    document.getElementById('visitDiscardBtn').onclick = () => {
      if (state.farmerId) delete state.visitPreviewByFarmer[state.farmerId];
      renderVisitPreview(null);
    };
  }

  async function polishVisitObservation({ auto = false } = {}) {
    if (state.visitTimer) { clearTimeout(state.visitTimer); state.visitTimer = null; }
    const obsEl = document.getElementById('obs');
    const btn = document.getElementById('visitPolishBtn');
    const msg = document.getElementById('visitPolishMsg');
    const reqFarmerId = state.farmerId;
    const raw = obsEl ? String(obsEl.value || '').trim() : '';
    if (!raw) {
      if (!auto && msg) {
        msg.style.color = 'var(--red)';
        msg.textContent = 'Type, paste, or dictate visit observations first.';
      }
      return;
    }
    if (auto) {
      if (!state.autoPolish || state.visitAutoSuppressed[reqFarmerId]) return;
      if (state.visitPromise) return state.visitPromise;
    }
    if (btn) btn.disabled = true;
    if (msg) {
      msg.style.color = 'var(--muted)';
      msg.textContent = auto ? 'Auto-polishing visit observation with Gemini…' : 'Polishing visit observation with Gemini…';
    }
    const p = (async () => {
      try {
        const data = await requestPolishNotes(raw);
        if (state.farmerId !== reqFarmerId) return;
        const curObsEl = document.getElementById('obs');
        const curRaw = curObsEl ? String(curObsEl.value || '').trim() : '';
        if (auto && curRaw !== raw) return;
        const nextObs = String(data.observation || '').trim();
        if (reqFarmerId && nextObs) {
          state.visitBackupByFarmer[reqFarmerId] = curObsEl ? curObsEl.value : raw;
        }
        state.visitAutoSuppressed[reqFarmerId] = true;
        state.visitDirtyByFarmer[reqFarmerId] = false;
        state.visitPreviewByFarmer[reqFarmerId] = data;
        applyVisitObservation(nextObs);
        renderVisitPreview(data);
      } catch (e) {
        if (state.farmerId !== reqFarmerId) return;
        if (auto) state.visitAutoSuppressed[reqFarmerId] = true;
        if (msg) {
          msg.style.color = auto ? 'var(--amber)' : 'var(--red)';
          msg.textContent = auto
            ? `Auto-polish skipped (${e.message || 'error'}); kept your observations as typed.`
            : (e.message || 'Cleanup failed; your visit observations are unchanged.');
        }
      } finally {
        state.visitPromise = null;
        if (btn) btn.disabled = false;
      }
    })();
    state.visitPromise = p;
    return p;
  }

  function scheduleVisitAutoPolish(delayMs = 1400) {
    if (state.visitTimer) { clearTimeout(state.visitTimer); state.visitTimer = null; }
    const fid = state.farmerId;
    if (!state.autoPolish || !fid || state.visitAutoSuppressed[fid] || !state.visitDirtyByFarmer[fid]) return;
    if (state.activeMicTarget === 'visit') return;
    const obsEl = document.getElementById('obs');
    if (!obsEl || String(obsEl.value || '').trim().length < 8) return;
    state.visitTimer = setTimeout(() => {
      state.visitTimer = null;
      polishVisitObservation({ auto: true });
    }, delayMs);
  }

  // -- Advisory Field Notes Polish & Auto-Apply ----------------------------------------------------------------------
  function currentFormSteps() {
    const out = [];
    document.querySelectorAll('#steps .step').forEach((tr) => {
      const row = {};
      let any = false;
      tr.querySelectorAll('input').forEach((inp) => {
        const k = inp.dataset.k;
        const v = String(inp.value || '').trim();
        if (v) any = true;
        row[k] = v;
      });
      if (any) out.push(row);
    });
    return out;
  }

  function currentFormValues() {
    const obsEl = document.getElementById('obs');
    const diagEl = document.getElementById('rxdiagnosis');
    const notesEl = document.getElementById('rxnotes');
    return {
      observation: obsEl ? obsEl.value : '',
      diagnosis: diagEl ? diagEl.value : '',
      items: currentFormSteps(),
      notes: notesEl ? notesEl.value : '',
    };
  }

  function applyReviewedToForm(reviewed) {
    const updated = [];
    const obsEl = document.getElementById('obs');
    const diagEl = document.getElementById('rxdiagnosis');
    const stepsEl = document.getElementById('steps');
    const notesEl = document.getElementById('rxnotes');
    const items = Array.isArray(reviewed.items) ? reviewed.items : [];

    if (reviewed.observation && obsEl) {
      obsEl.value = reviewed.observation;
      updated.push('Visit Observations');
    }
    if (reviewed.diagnosis && diagEl) {
      diagEl.value = reviewed.diagnosis;
      updated.push('Diagnosis');
    }
    if (items.length && stepsEl && typeof window.stepRow === 'function') {
      stepsEl.innerHTML = items.map((it) => window.stepRow(it)).join('');
      updated.push('Advisory steps');
    }
    if (reviewed.notes && notesEl) {
      notesEl.value = reviewed.notes;
      updated.push('Advisory notes');
    }
    return updated;
  }

  function restoreAdvisoryFormBackup() {
    const backup = state.farmerId ? state.advBackupByFarmer[state.farmerId] : null;
    if (backup) {
      const obsEl = document.getElementById('obs');
      const diagEl = document.getElementById('rxdiagnosis');
      const stepsEl = document.getElementById('steps');
      const notesEl = document.getElementById('rxnotes');
      if (obsEl) obsEl.value = backup.observation || '';
      if (diagEl) diagEl.value = backup.diagnosis || '';
      if (stepsEl && typeof window.stepRow === 'function') {
        const rows = backup.items && backup.items.length ? backup.items : [{}];
        stepsEl.innerHTML = rows.map((it) => window.stepRow(it)).join('');
      }
      if (notesEl) notesEl.value = backup.notes || '';
    }
    if (state.farmerId) {
      delete state.previewByFarmer[state.farmerId];
      delete state.advBackupByFarmer[state.farmerId];
    }
    renderPreview(null);
    const msg = document.getElementById('polishMsg');
    if (msg) {
      msg.style.color = 'var(--muted)';
      msg.textContent = 'Restored previous observation and advisory form values.';
    }
  }

  function renderPreview(preview) {
    const host = document.getElementById('fieldNotesPreview');
    if (!host) return;
    if (!preview) {
      host.style.display = 'none';
      host.innerHTML = '';
      return;
    }
    const applied = Array.isArray(preview._appliedFields) ? preview._appliedFields : [];
    const hasBackup = state.farmerId && state.advBackupByFarmer[state.farmerId] !== undefined;
    host.style.display = 'block';
    host.innerHTML = `
      <div class="subpanel" style="margin-top:10px;border-color:#c5d8ef;background:#f8fbff">
        <div class="cardhead" style="margin-bottom:4px">
          <b style="font-size:13px;color:var(--blue)">Gemini Cleanup Applied to Form (${applied.length ? esc(applied.join(', ')) : 'No fields changed'})</b>
          <span class="muted" style="font-size:11px">${preview.model ? `Model: ${esc(preview.model)}` : ''}</span>
        </div>
        ${renderComparisonHtml(preview, 'previewOriginalNotes', 'previewReviewFlags')}
        <div class="row" style="margin-top:6px">
          ${hasBackup ? '<button type="button" id="undoAdvPolishBtn" class="ghost sm">Undo polish</button>' : ''}
          <button type="button" id="discardPreviewBtn" class="ghost sm">Dismiss</button>
          <span class="muted" style="font-size:12px">Edit Observation, Diagnosis, Steps, or Notes directly, then click <b>Save draft</b>, <b>Approve</b>, or <b>Visit done</b>.</span>
        </div>
      </div>`;

    const undoBtn = document.getElementById('undoAdvPolishBtn');
    if (undoBtn) undoBtn.onclick = restoreAdvisoryFormBackup;
    document.getElementById('discardPreviewBtn').onclick = () => {
      if (state.farmerId) delete state.previewByFarmer[state.farmerId];
      renderPreview(null);
    };
  }

  async function polishNotes({ auto = false } = {}) {
    if (state.advTimer) { clearTimeout(state.advTimer); state.advTimer = null; }
    const box = document.getElementById('fieldNotesInput');
    const btn = document.getElementById('polishNotesBtn');
    const msg = document.getElementById('polishMsg');
    const reqFarmerId = state.farmerId;
    const raw = box ? String(box.value || '').trim() : '';
    if (!raw) {
      if (!auto && msg) {
        msg.style.color = 'var(--red)';
        msg.textContent = 'Type, paste, or dictate English field notes first.';
      }
      return;
    }
    if (auto) {
      if (!state.autoPolish || state.lastAdvPolishedInput[reqFarmerId] === raw) return;
      if (state.advPromise) return state.advPromise;
    }
    if (btn) btn.disabled = true;
    if (msg) {
      msg.style.color = 'var(--muted)';
      msg.textContent = auto ? 'Auto-polishing and applying field notes with Gemini…' : 'Polishing and applying field notes with Gemini…';
    }
    const p = (async () => {
      try {
        const data = await requestPolishNotes(raw);
        if (state.farmerId !== reqFarmerId) return;
        const curBox = document.getElementById('fieldNotesInput');
        if (auto && curBox && String(curBox.value || '').trim() !== raw) return;
        state.advBackupByFarmer[reqFarmerId] = currentFormValues();
        state.lastAdvPolishedInput[reqFarmerId] = raw;
        state.visitAutoSuppressed[reqFarmerId] = true;
        const updated = applyReviewedToForm(data);
        data._appliedFields = updated;
        state.previewByFarmer[reqFarmerId] = data;
        renderPreview(data);
        if (msg) {
          msg.style.color = updated.length ? 'var(--green)' : 'var(--amber)';
          msg.textContent = updated.length
            ? `Applied (${updated.join(', ')}) directly to the form — edit fields as needed, then click Save draft or Approve.`
            : 'Cleanup finished, but no populated fields were found to apply. Existing form values kept.';
        }
      } catch (e) {
        if (state.farmerId !== reqFarmerId) return;
        if (auto) state.lastAdvPolishedInput[reqFarmerId] = raw;
        if (msg) {
          msg.style.color = auto ? 'var(--amber)' : 'var(--red)';
          msg.textContent = auto
            ? `Auto-polish skipped (${e.message || 'error'}); existing notes and form values preserved.`
            : (e.message || 'Cleanup failed; your notes and form values are unchanged.');
        }
      } finally {
        state.advPromise = null;
        if (btn) btn.disabled = false;
      }
    })();
    state.advPromise = p;
    return p;
  }

  function scheduleAdvAutoPolish(delayMs = 1400) {
    if (state.advTimer) { clearTimeout(state.advTimer); state.advTimer = null; }
    const fid = state.farmerId;
    if (!state.autoPolish || !fid || state.activeMicTarget === 'advisory') return;
    const box = document.getElementById('fieldNotesInput');
    const raw = box ? String(box.value || '').trim() : '';
    if (raw.length < 8 || state.lastAdvPolishedInput[fid] === raw) return;
    state.advTimer = setTimeout(() => {
      state.advTimer = null;
      polishNotes({ auto: true });
    }, delayMs);
  }

  async function flushBeforeSubmit() {
    clearAutoTimers();
    if (!state.autoPolish || !state.farmerId) return;
    if (state.visitPromise) await state.visitPromise;
    if (state.advPromise) await state.advPromise;
    const obsEl = document.getElementById('obs');
    if (obsEl && state.visitDirtyByFarmer[state.farmerId] && !state.visitAutoSuppressed[state.farmerId] && String(obsEl.value || '').trim().length >= 8) {
      await polishVisitObservation({ auto: true });
    }
    const box = document.getElementById('fieldNotesInput');
    const advRaw = box ? String(box.value || '').trim() : '';
    if (advRaw.length >= 8 && state.lastAdvPolishedInput[state.farmerId] !== advRaw) {
      await polishNotes({ auto: true });
    }
  }

  function renderForFarmer(f) {
    clearAutoTimers();
    stopRecognition(undefined, { suppressAuto: true });
    const advSlot = document.getElementById('fieldNotesSlot');
    const visitSlot = document.getElementById('visitNotesSlot');
    if (!f) return;
    const role = window.Panels ? window.Panels.getState().role : 'admin';
    if (role !== 'agronomist') {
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
    const crop = (f.crop_cycle && f.crop_cycle.crop) || '';

    const obsEl = document.getElementById('obs');
    if (obsEl) {
      if (state.visitInitialByFarmer[state.farmerId] === undefined) {
        state.visitInitialByFarmer[state.farmerId] = obsEl.value || '';
      }
      obsEl.oninput = () => {
        if (!String(obsEl.value || '').trim()) {
          state.visitAutoSuppressed[state.farmerId] = false;
          state.visitDirtyByFarmer[state.farmerId] = false;
          return;
        }
        if (obsEl.value !== state.visitInitialByFarmer[state.farmerId]) {
          state.visitDirtyByFarmer[state.farmerId] = true;
        }
        scheduleVisitAutoPolish(1400);
      };
      obsEl.onblur = () => scheduleVisitAutoPolish(0);
    }

    if (visitSlot) {
      visitSlot.innerHTML = `
        <div style="margin-top:6px">
          <div id="visitMicInterim" class="muted" style="font-size:12px;font-style:italic;display:none;margin-bottom:4px"></div>
          <div class="row">
            <button type="button" id="visitMicBtn" class="ghost sm">Dictate observation (English)</button>
            <span id="visitMicListeningBadge" class="pill bad" style="display:none">● Listening (English)…</span>
            <button type="button" id="visitPolishBtn" class="sm" style="background:var(--blue)">Polish now</button>
            <label style="font-size:12px;display:inline-flex;gap:4px;align-items:center;cursor:pointer">
              <input type="checkbox" id="visitAutoPolishChk" ${state.autoPolish ? 'checked' : ''}> Auto-polish
            </label>
            <span id="visitMicStatus" class="muted" style="font-size:12px"></span>
          </div>
          <div id="visitPolishMsg" class="msg" style="margin-left:0"></div>
          <div id="visitObsPreview" style="display:none"></div>
        </div>`;
      document.getElementById('visitMicBtn').onclick = () => toggleMic('visit');
      document.getElementById('visitPolishBtn').onclick = () => {
        if (state.farmerId) state.visitAutoSuppressed[state.farmerId] = false;
        polishVisitObservation({ auto: false });
      };
      document.getElementById('visitAutoPolishChk').onchange = (e) => {
        state.autoPolish = Boolean(e.target.checked);
        syncAutoPolishToggles();
        if (!state.autoPolish) clearAutoTimers();
      };
      renderVisitPreview(state.visitPreviewByFarmer[state.farmerId] || null);
    }

    if (advSlot) {
      const savedNotes = state.notesByFarmer[state.farmerId] || '';
      advSlot.innerHTML = `
        <div class="subpanel" style="margin:0 0 10px 0;background:#fafcfb;border-color:#bcd9c5">
          <div class="cardhead" style="margin-bottom:2px">
            <div class="row">
              <b style="font-size:13px;color:var(--green)">Field notes (English voice or text)</b>
              <span id="micListeningBadge" class="pill bad" style="display:none">● Listening (English)…</span>
            </div>
            <span class="muted" style="font-size:11px">${esc(f.name || '')} · Plot ${esc(state.plotId || '-')}${crop ? ' · ' + esc(crop) : ''}</span>
          </div>
          <textarea id="fieldNotesInput" rows="3" placeholder="Type, paste, or click Dictate (English) — Gemini auto-polishes &amp; fills the form…">${esc(savedNotes)}</textarea>
          <div id="micInterim" class="muted" style="font-size:12px;font-style:italic;display:none"></div>
          <div class="row">
            <button type="button" id="micBtn" class="ghost sm">Dictate (English)</button>
            <button type="button" id="polishNotesBtn" class="sm" style="background:var(--blue)">Polish &amp; apply now</button>
            <label style="font-size:12px;display:inline-flex;gap:4px;align-items:center;cursor:pointer">
              <input type="checkbox" id="advAutoPolishChk" ${state.autoPolish ? 'checked' : ''}> Auto-polish
            </label>
            <span id="micStatus" class="muted" style="font-size:12px"></span>
          </div>
          <div id="polishMsg" class="msg" style="margin-left:0"></div>
          <div id="fieldNotesPreview" style="display:none"></div>
        </div>`;

      const inputEl = document.getElementById('fieldNotesInput');
      inputEl.oninput = () => {
        state.notesByFarmer[state.farmerId] = inputEl.value;
        scheduleAdvAutoPolish(1400);
      };
      inputEl.onblur = () => scheduleAdvAutoPolish(0);
      document.getElementById('micBtn').onclick = () => toggleMic('advisory');
      document.getElementById('polishNotesBtn').onclick = () => polishNotes({ auto: false });
      document.getElementById('advAutoPolishChk').onchange = (e) => {
        state.autoPolish = Boolean(e.target.checked);
        syncAutoPolishToggles();
        if (!state.autoPolish) clearAutoTimers();
      };
      renderPreview(state.previewByFarmer[state.farmerId] || null);
    }

    updateAllMicUi();
  }

  function clearComparison(farmerId) {
    const id = farmerId || state.farmerId;
    if (!id) return;
    delete state.visitPreviewByFarmer[id];
    delete state.visitBackupByFarmer[id];
    delete state.visitAutoSuppressed[id];
    delete state.visitDirtyByFarmer[id];
    delete state.visitInitialByFarmer[id];
    delete state.previewByFarmer[id];
    delete state.advBackupByFarmer[id];
    delete state.lastAdvPolishedInput[id];
  }

  window.FieldNotes = {
    renderForFarmer,
    stopRecognition,
    clearComparison,
    flushBeforeSubmit,
    readFormValues: currentFormValues,
    applyVisitObservation,
    applyReviewedToForm,
  };
})();
