const API = '/api';

async function checkConfig() {
  try {
    const res = await fetch(`${API}/config`);
    const data = await res.json();
    return data;
  } catch (e) {
    return { ok: false, missing: ['API unreachable'] };
  }
}

async function loadSetupValues() {
  try {
    const res = await fetch(`${API}/setup`);
    if (!res.ok) return null;
    return await res.json();
  } catch (e) {
    return null;
  }
}

function showPage(page) {
  const setup = document.getElementById('setupPage');
  const dashboard = document.getElementById('dashboardPage');
  if (page === 'setup') {
    setup.style.display = 'flex';
    dashboard.style.display = 'none';
  } else {
    setup.style.display = 'none';
    dashboard.style.display = 'flex';
  }
}

function escapeHtml(s) {
  const div = document.createElement('div');
  div.textContent = s;
  return div.innerHTML;
}

function updateConfigStatus(el, config) {
  if (!el) return;
  el.classList.remove('ok', 'err');
  el.classList.add(config.ok ? 'ok' : 'err');
  el.querySelector('.status-text').textContent = config.ok
    ? 'Config OK'
    : `Missing: ${config.missing.join(', ')}`;
}

async function showSetupPage() {
  showPage('setup');
  const values = await loadSetupValues();
  if (values === null) {
    const resultEl = document.getElementById('setupResult');
    if (resultEl) {
      resultEl.className = 'setup-result error';
      resultEl.textContent = 'Setup endpoint not available. Start the server with: python scripts/dev_server.py';
    }
  }
  if (values) {
    document.getElementById('configDir').textContent = `Config saved to: ${escapeHtml(values.config_dir)}`;
    document.getElementById('google_sheet_id').value = values.google_sheet_id || '';
    document.getElementById('google_sheet_name').value = values.google_sheet_name || 'Sheet1';
    document.getElementById('google_sheet_name_discovered').value = values.google_sheet_name_discovered || '';
    document.getElementById('gmail_user').value = values.gmail_user || '';
    document.getElementById('gmail_app_password').value = '';
    document.getElementById('gmail_app_password').placeholder = values.gmail_app_password ? '•••••••• (leave blank to keep)' : '16-char app password';
    document.getElementById('sender_name').value = values.sender_name || 'Nexgentics';
    document.getElementById('sender_address').value = values.sender_address || 'PO Box 14523, Cincinnati, OH 45250';
    document.getElementById('batch_size').value = values.batch_size || 20;
    document.getElementById('delay_minutes').value = values.delay_minutes ?? 2;
    document.getElementById('subject_variant').value = values.subject_variant || 'quick_tip';
    document.getElementById('google_places_api_key').value = '';
    document.getElementById('google_places_api_key').placeholder = values.google_places_api_key ? '•••••••• (set in Configure)' : 'Optional: for Discover churches/schools';
    document.getElementById('saStatus').textContent = values.service_account_configured
      ? '✓ Service account configured (upload new file to replace)'
      : 'Upload the JSON key from Google Cloud Console';
  }
}

async function saveSetup(e) {
  e.preventDefault();
  const btn = document.getElementById('saveBtn');
  const resultEl = document.getElementById('setupResult');
  btn.disabled = true;
  btn.classList.add('loading');
  resultEl.textContent = '';
  resultEl.className = 'setup-result';

  const form = document.getElementById('setupForm');
  const fd = new FormData(form);
  const pwd = document.getElementById('gmail_app_password').value;
  if (pwd) fd.set('gmail_app_password', pwd);
  else if (document.getElementById('gmail_app_password').placeholder.includes('keep')) {
    fd.set('gmail_app_password', '••••••••');
  }
  const placesKey = document.getElementById('google_places_api_key').value;
  if (placesKey) fd.set('google_places_api_key', placesKey);

  try {
    const res = await fetch(`${API}/setup`, { method: 'POST', body: fd });
    const data = res.headers.get('content-type')?.includes('json') ? await res.json() : {};
    if (res.ok) {
      resultEl.className = 'setup-result success';
      resultEl.textContent = data.message || 'Saved! Refreshing…';
      const config = await checkConfig();
      updateConfigStatus(document.getElementById('configStatus'), config);
      if (config.ok) {
        document.getElementById('configureBtn').style.display = 'inline-flex';
        document.getElementById('backToDashboard').style.display = 'inline-flex';
        setTimeout(() => { showPage('dashboard'); initDashboard(); }, 800);
      }
    } else {
      resultEl.className = 'setup-result error';
      if (res.status === 404) {
        resultEl.textContent = 'Save configuration endpoint not found. On Windows, start the server with: python scripts/dev_server.py';
      } else {
        resultEl.textContent = data.detail || JSON.stringify(data);
      }
    }
  } catch (e) {
    resultEl.className = 'setup-result error';
    resultEl.textContent = String(e.message);
  } finally {
    btn.disabled = false;
    btn.classList.remove('loading');
  }
}

async function runOutreach() {
  const btn = document.getElementById('runBtn');
  const resultEl = document.getElementById('runResult');
  btn.disabled = true;
  btn.classList.add('loading');
  resultEl.classList.remove('visible', 'success', 'error');

  const templateId = document.getElementById('runTemplateSelect').value || null;
  const campaignName = document.getElementById('runCampaignName').value.trim() || null;
  const maxBatch = parseInt(document.getElementById('runMaxBatch').value, 10) || 20;
  const filters = getFiltersFromUI();

  // Get custom email template if no template_id selected
  let customSubject = null;
  let customBody = null;
  if (!templateId) {
    customSubject = document.getElementById('customEmailSubject').value.trim() || null;
    // Build full body from components
    const opening = document.getElementById('customEmailOpening').value.trim() || 'Hi {name},';
    const body = document.getElementById('customEmailBody').value.trim() || '';
    const cta = document.getElementById('customEmailCTA').value.trim() || '';
    const closing = document.getElementById('customEmailClosing').value || 'Best,';
    
    // Get signature
    const sig = JSON.parse(localStorage.getItem('emailSignature') || '{}');
    let sigText = '';
    if (sig.name) {
      sigText = sig.name;
      if (sig.title) sigText += '\n' + sig.title;
      if (sig.company) sigText += '\n' + sig.company;
      if (sig.phone) sigText += '\n' + sig.phone;
      if (sig.email) sigText += '\n' + sig.email;
      if (sig.website) sigText += '\n' + sig.website;
    } else {
      sigText = '{sender_name}\n{sender_address}';
    }
    
    customBody = `${opening}\n\n${body}\n\n${cta}\n\n${closing}\n${sigText}`;
  }

  try {
    const res = await fetch(`${API}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        template_id: templateId,
        campaign_name: campaignName,
        max_batch: maxBatch,
        filters: Object.keys(filters).length > 0 ? filters : null,
        custom_subject: customSubject,
        custom_body: customBody,
      }),
    });
    const data = await res.json();
    resultEl.classList.add('visible');
    if (res.ok) {
      resultEl.classList.add('success');
      resultEl.innerHTML = `
        <div class="summary">Sent ${data.sent_count} of ${data.batch_size} emails${campaignName ? ` (Campaign: ${escapeHtml(campaignName)})` : ''}</div>
        ${data.errors?.length
          ? `<div class="errors">${data.errors.map(e => escapeHtml(e)).join('<br>')}</div>`
          : ''}
      `;
      loadLeads(getFiltersFromUI());
    } else {
      resultEl.classList.add('error');
      resultEl.innerHTML = `<div class="summary">Error</div><div class="errors">${escapeHtml(data.detail || JSON.stringify(data))}</div>`;
    }
  } catch (e) {
    resultEl.classList.add('visible', 'error');
    resultEl.innerHTML = `<div class="summary">Request failed</div><div class="errors">${escapeHtml(String(e.message))}</div>`;
  } finally {
    btn.disabled = false;
    btn.classList.remove('loading');
  }
}

function updateRunTemplateSelect() {
  const select = document.getElementById('runTemplateSelect');
  select.innerHTML = '<option value="">Default (built-in)</option>' +
    templates.map(t => `<option value="${escapeHtml(t.TemplateId)}">${escapeHtml(t.Name)}</option>`).join('');
}

async function loadLeads(filters = null) {
  const wrap = document.getElementById('leadsTable');
  const countEl = document.getElementById('leadsCount');
  try {
    let leads;
    if (filters && Object.keys(filters).length > 0) {
      const res = await fetch(`${API}/leads/filtered`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(filters),
      });
      const data = await res.json();
      if (!res.ok) {
        const msg = data?.detail ?? 'Failed to load';
        wrap.innerHTML = `<p class="empty-state">${escapeHtml(msg)}</p>`;
        return;
      }
      leads = data.leads || [];
      countEl.textContent = `${leads.length} leads (filtered)`;
    } else {
      const res = await fetch(`${API}/leads`);
      const text = await res.text();
      try {
        leads = text ? JSON.parse(text) : null;
      } catch {
        wrap.innerHTML = `<p class="empty-state">${escapeHtml(res.ok ? 'Invalid response' : text || `Error ${res.status}`)}</p>`;
        return;
      }
      if (!res.ok) {
        const msg = Array.isArray(leads?.detail) ? leads.detail.join(', ') : (leads?.detail ?? 'Failed to load');
        wrap.innerHTML = `
          <div class="leads-error-block">
            <div class="leads-error-message">${escapeHtml(msg)}</div>
            <button type="button" class="btn btn-ghost btn-sm leads-copy-error">Copy error</button>
          </div>
        `;
        wrap.querySelector('.leads-copy-error')?.addEventListener('click', function () {
          const text = wrap.querySelector('.leads-error-message')?.textContent ?? '';
          navigator.clipboard.writeText(text).then(() => { this.textContent = 'Copied'; setTimeout(() => { this.textContent = 'Copy error'; }, 1500); });
        });
        return;
      }
      countEl.textContent = `${leads?.length || 0} leads`;
    }
    if (!leads?.length) {
      wrap.innerHTML = '<p class="empty-state">No leads found</p>';
      return;
    }
    wrap.innerHTML = `
      <table class="leads-table leads-table-full">
        <thead>
          <tr>
            <th>Score</th>
            <th>Company</th>
            <th>Email</th>
            <th>Phone</th>
            <th>Website</th>
            <th>EmailSent</th>
            <th>CallOutcome</th>
            <th>ReplyStatus</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          ${leads.map((l, i) => {
            const phoneOrEmail = (l.Email || '').trim() || (l.Phone || '').trim();
            const canLogCall = !!phoneOrEmail;
            const hasPhone = !!(l.Phone || '').trim();
            const qualifyLabel = hasPhone ? 'Qualify with AI' : '—';
            const qualifyBtn = hasPhone ? `<button type="button" class="btn btn-ghost btn-sm btn-qualify-ai" data-index="${i}" title="AI calls the lead to qualify; you call manually if qualified">${qualifyLabel}</button>` : '—';
            return `
            <tr>
              <td class="score-cell">${escapeHtml(String(l.Score ?? '0'))}</td>
              <td>${escapeHtml(String(l.Company ?? ''))}</td>
              <td>${escapeHtml(String(l.Email ?? ''))}</td>
              <td>${escapeHtml(String(l.Phone ?? ''))}</td>
              <td>${l.Website ? `<a href="${escapeHtml(l.Website)}" target="_blank" rel="noopener">Link</a>` : ''}</td>
              <td class="${(l.EmailSent || '').toLowerCase() === 'yes' ? 'sent' : 'unsent'}">${escapeHtml(String(l.EmailSent ?? 'No'))}</td>
              <td class="${l.CallOutcome ? 'has-value' : ''}">${escapeHtml(String(l.CallOutcome ?? ''))}</td>
              <td class="${l.ReplyStatus ? 'has-value' : ''}">${escapeHtml(String(l.ReplyStatus ?? ''))}</td>
              <td class="actions-cell">${qualifyBtn} ${canLogCall ? `<button type="button" class="btn btn-ghost btn-sm btn-log-call" data-index="${i}">Log call</button>` : ''}</td>
            </tr>
          `; }).join('')}
        </tbody>
      </table>
    `;
    // Wire Log call and Qualify with AI buttons
    wrap._currentLeads = leads;
    wrap.querySelectorAll('.btn-log-call').forEach(btn => {
      btn.addEventListener('click', function () {
        const idx = parseInt(this.getAttribute('data-index'), 10);
        const lead = wrap._currentLeads[idx];
        if (lead) openLogCallModal(lead);
      });
    });
    wrap.querySelectorAll('.btn-qualify-ai').forEach(btn => {
      btn.addEventListener('click', function () {
        const idx = parseInt(this.getAttribute('data-index'), 10);
        const lead = wrap._currentLeads[idx];
        if (lead) startAIQualify(lead, idx, this);
      });
    });
    // Update preview lead selector
    populatePreviewLeadSelect(leads);
  } catch (e) {
    wrap.innerHTML = `<p class="empty-state">${escapeHtml(String(e.message))}</p>`;
  }
}

function getFiltersFromUI() {
  const filters = {};
  if (document.getElementById('filterHasPhone').checked) filters.has_phone = true;
  if (document.getElementById('filterHasEmail').checked) filters.has_email = true;
  if (document.getElementById('filterEmailSent').checked) filters.email_sent = true;
  const minScore = document.getElementById('filterMinScore').value;
  if (minScore) filters.min_score = parseInt(minScore, 10);
  const replyStatus = document.getElementById('filterReplyStatus').value;
  if (replyStatus) filters.reply_status = replyStatus;
  const callOutcome = document.getElementById('filterCallOutcome').value;
  if (callOutcome) filters.call_outcome = callOutcome;
  return filters;
}

function clearFiltersUI() {
  document.getElementById('filterHasPhone').checked = false;
  document.getElementById('filterHasEmail').checked = false;
  document.getElementById('filterEmailSent').checked = false;
  document.getElementById('filterMinScore').value = '';
  document.getElementById('filterReplyStatus').value = '';
  document.getElementById('filterCallOutcome').value = '';
}

async function recomputeScores() {
  const btn = document.getElementById('recomputeScoresBtn');
  btn.disabled = true;
  btn.textContent = 'Computing...';
  try {
    const res = await fetch(`${API}/leads/recompute-scores`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      btn.textContent = `Updated ${data.updated}`;
      setTimeout(() => { btn.textContent = 'Recompute scores'; btn.disabled = false; }, 2000);
      loadLeads(getFiltersFromUI());
    } else {
      alert(data.detail || 'Failed');
      btn.textContent = 'Recompute scores';
      btn.disabled = false;
    }
  } catch (e) {
    alert(e.message);
    btn.textContent = 'Recompute scores';
    btn.disabled = false;
  }
}

async function startAIQualify(lead, rowIndex, buttonEl) {
  const phone = (lead.Phone || '').trim();
  const email = (lead.Email || '').trim();
  const phoneOrEmail = phone || email;
  if (!phoneOrEmail) return;
  if (!phone) {
    alert('This lead has no phone number. AI qualification calls require a phone number.');
    return;
  }
  if (buttonEl) { buttonEl.disabled = true; buttonEl.textContent = 'Starting…'; }
  try {
    const res = await fetch(`${API}/ai-call/qualify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone_or_email: phoneOrEmail }),
    });
    const data = await res.json();
    if (res.ok) {
      alert('AI qualification call started. The AI will call the lead and record the outcome. Call qualified leads (Interested/Callback) manually when ready.');
      loadLeads(getFiltersFromUI());
    } else {
      alert(data.detail || data.error || 'Failed to start AI call');
    }
  } catch (e) {
    alert(e.message || 'Failed to start AI call');
  } finally {
    if (buttonEl) { buttonEl.disabled = false; buttonEl.textContent = 'Qualify with AI'; }
  }
}

function openLogCallModal(lead) {
  const phoneOrEmail = (lead.Email || '').trim() || (lead.Phone || '').trim();
  if (!phoneOrEmail) return;
  const modal = document.getElementById('logCallModal');
  document.getElementById('logCallPhoneOrEmail').value = phoneOrEmail;
  document.getElementById('logCallLeadInfo').textContent = `${lead.Company || '—'} · ${lead.Email || '—'} · ${lead.Phone || '—'}`;
  document.getElementById('logCallStatus').value = 'Completed';
  document.getElementById('logCallOutcome').value = 'interested';
  modal.setAttribute('aria-hidden', 'false');
  modal.classList.add('modal-open');
}

function closeLogCallModal() {
  const modal = document.getElementById('logCallModal');
  modal.setAttribute('aria-hidden', 'true');
  modal.classList.remove('modal-open');
}

async function submitLogCall() {
  const phoneOrEmail = document.getElementById('logCallPhoneOrEmail').value.trim();
  const callStatus = document.getElementById('logCallStatus').value;
  const callOutcome = document.getElementById('logCallOutcome').value;
  if (!phoneOrEmail) return;
  const btn = document.getElementById('logCallSubmit');
  btn.disabled = true;
  btn.textContent = 'Saving...';
  try {
    const res = await fetch(`${API}/leads/call-outcome`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone_or_email: phoneOrEmail, call_status: callStatus, call_outcome: callOutcome }),
    });
    const data = await res.json();
    if (res.ok) {
      closeLogCallModal();
      loadLeads(getFiltersFromUI());
    } else {
      alert(data.detail || 'Failed to save call outcome');
    }
  } catch (e) {
    alert(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Save';
  }
}

function initLogCallModal() {
  document.getElementById('logCallModalClose').addEventListener('click', closeLogCallModal);
  document.getElementById('logCallCancel').addEventListener('click', closeLogCallModal);
  document.getElementById('logCallSubmit').addEventListener('click', submitLogCall);
  document.getElementById('logCallModal').addEventListener('click', function (e) {
    if (e.target === this) closeLogCallModal();
  });
}

async function loadFunnel() {
  const wrap = document.getElementById('funnelSteps');
  if (!wrap) return;
  wrap.innerHTML = '<p class="empty-state">Running diagnostics…</p>';
  try {
    const res = await fetch(`${API}/debug/funnel`);
    const data = await res.json();
    const c = data.config;
    const sa = data.service_account;
    const so = data.sheet_open;
    const ws = data.worksheet;
    const ls = data.leads_sample;
    const step1 = c.ok ? 'OK' : `Missing: ${(c.missing || []).join(', ')}`;
    const step2 = sa.ok ? 'OK' : (sa.error || 'File missing / invalid');
    const step3 = so.ok ? 'OK' : (so.error || 'Cannot open spreadsheet');
    const step4 = ws.ok
      ? (ls.ok ? `OK (${ls.count} rows)` : `Worksheet OK, leads error: ${ls.error || '?'}`)
      : (ws.error || 'Worksheet not found');
    const allOk = c.ok && sa.ok && so.ok && ws.ok && ls.ok;
    wrap.innerHTML = `
      <div class="funnel-step ${c.ok ? 'ok' : 'err'}" data-step="1">
        <span class="funnel-step-label">1. Config</span>
        <span class="funnel-step-status">${escapeHtml(step1)}</span>
      </div>
      <div class="funnel-step ${sa.ok ? 'ok' : 'err'}" data-step="2">
        <span class="funnel-step-label">2. Service account file</span>
        <span class="funnel-step-status">${escapeHtml(step2)}</span>
      </div>
      <div class="funnel-step ${so.ok ? 'ok' : 'err'}" data-step="3">
        <span class="funnel-step-label">3. Sheet access</span>
        <span class="funnel-step-status">${escapeHtml(step3)}</span>
      </div>
      <div class="funnel-step ${ws.ok && ls.ok ? 'ok' : 'err'}" data-step="4">
        <span class="funnel-step-label">4. Worksheet & leads</span>
        <span class="funnel-step-status">${escapeHtml(step4)}</span>
      </div>
      <div class="funnel-step ${allOk ? 'ok' : 'err'}" data-step="5">
        <span class="funnel-step-label">5. Ready to send</span>
        <span class="funnel-step-status">${allOk ? 'All green — use Run outreach below' : 'Fix steps above first'}</span>
      </div>
    `;
  } catch (e) {
    wrap.innerHTML = `<p class="empty-state">${escapeHtml(String(e.message))}</p>`;
  }
}

async function initDashboard() {
  document.getElementById('runBtn').disabled = false;
  loadFunnel();
  loadLeads();
  loadEmailTemplate();  // Load custom email template
  await loadTemplates();  // Load templates first so sequence form has template options
  loadSequences();
  loadDiscoverStates();
}

document.getElementById('setupForm').addEventListener('submit', saveSetup);
document.getElementById('runBtn').addEventListener('click', runOutreach);
document.getElementById('refreshLeads').addEventListener('click', loadLeads);
document.getElementById('testFunnelBtn').addEventListener('click', loadFunnel);

let discoveredPlaces = [];
let discoverProgressInterval = null;

const US_STATES_FALLBACK = [
  { abbr: 'AL', name: 'Alabama' }, { abbr: 'AK', name: 'Alaska' }, { abbr: 'AZ', name: 'Arizona' },
  { abbr: 'AR', name: 'Arkansas' }, { abbr: 'CA', name: 'California' }, { abbr: 'CO', name: 'Colorado' },
  { abbr: 'CT', name: 'Connecticut' }, { abbr: 'DE', name: 'Delaware' }, { abbr: 'DC', name: 'District of Columbia' },
  { abbr: 'FL', name: 'Florida' }, { abbr: 'GA', name: 'Georgia' }, { abbr: 'HI', name: 'Hawaii' },
  { abbr: 'ID', name: 'Idaho' }, { abbr: 'IL', name: 'Illinois' }, { abbr: 'IN', name: 'Indiana' },
  { abbr: 'IA', name: 'Iowa' }, { abbr: 'KS', name: 'Kansas' }, { abbr: 'KY', name: 'Kentucky' },
  { abbr: 'LA', name: 'Louisiana' }, { abbr: 'ME', name: 'Maine' }, { abbr: 'MD', name: 'Maryland' },
  { abbr: 'MA', name: 'Massachusetts' }, { abbr: 'MI', name: 'Michigan' }, { abbr: 'MN', name: 'Minnesota' },
  { abbr: 'MS', name: 'Mississippi' }, { abbr: 'MO', name: 'Missouri' }, { abbr: 'MT', name: 'Montana' },
  { abbr: 'NE', name: 'Nebraska' }, { abbr: 'NV', name: 'Nevada' }, { abbr: 'NH', name: 'New Hampshire' },
  { abbr: 'NJ', name: 'New Jersey' }, { abbr: 'NM', name: 'New Mexico' }, { abbr: 'NY', name: 'New York' },
  { abbr: 'NC', name: 'North Carolina' }, { abbr: 'ND', name: 'North Dakota' }, { abbr: 'OH', name: 'Ohio' },
  { abbr: 'OK', name: 'Oklahoma' }, { abbr: 'OR', name: 'Oregon' }, { abbr: 'PA', name: 'Pennsylvania' },
  { abbr: 'RI', name: 'Rhode Island' }, { abbr: 'SC', name: 'South Carolina' }, { abbr: 'SD', name: 'South Dakota' },
  { abbr: 'TN', name: 'Tennessee' }, { abbr: 'TX', name: 'Texas' }, { abbr: 'UT', name: 'Utah' },
  { abbr: 'VT', name: 'Vermont' }, { abbr: 'VA', name: 'Virginia' }, { abbr: 'WA', name: 'Washington' },
  { abbr: 'WV', name: 'West Virginia' }, { abbr: 'WI', name: 'Wisconsin' }, { abbr: 'WY', name: 'Wyoming' }
];

function populateStateDropdown(sel, states) {
  if (!sel || !Array.isArray(states) || states.length === 0) return;
  states.forEach(s => {
    const opt = document.createElement('option');
    opt.value = s.name || s.abbr || '';
    opt.textContent = s.name ? `${s.name} (${s.abbr})` : s.abbr;
    sel.appendChild(opt);
  });
}

async function loadDiscoverStates() {
  const sel = document.getElementById('discoverState');
  if (!sel || sel.options.length > 1) return; // Already populated
  try {
    const res = await fetch(`${API}/states`);
    const states = await res.json();
    if (Array.isArray(states) && states.length) {
      populateStateDropdown(sel, states);
      return;
    }
  } catch (e) {
    console.warn('Could not load states from API, using fallback:', e);
  }
  populateStateDropdown(sel, US_STATES_FALLBACK);
}

function setDiscoverStage(stage, progressPercent) {
  const progressBar = document.getElementById('discoverProgressBar');
  const stages = document.querySelectorAll('.progress-stage');
  const stageOrder = ['search', 'details', 'scrape', 'sheet'];
  const currentIdx = stageOrder.indexOf(stage);
  
  progressBar.style.width = `${progressPercent}%`;
  
  stages.forEach(s => {
    const sStage = s.dataset.stage;
    const sIdx = stageOrder.indexOf(sStage);
    s.classList.remove('active', 'done');
    if (sIdx < currentIdx) {
      s.classList.add('done');
    } else if (sIdx === currentIdx) {
      s.classList.add('active');
    }
  });
}

function showDiscoverProgress() {
  const progressEl = document.getElementById('discoverProgress');
  const wrap = document.getElementById('discoverPreviewWrap');
  progressEl.style.display = 'block';
  wrap.style.display = 'none';
  setDiscoverStage('search', 5);
}

function hideDiscoverProgress() {
  const progressEl = document.getElementById('discoverProgress');
  progressEl.style.display = 'none';
  if (discoverProgressInterval) {
    clearInterval(discoverProgressInterval);
    discoverProgressInterval = null;
  }
}

function startDiscoverProgressSimulation(maxResults) {
  // Estimate time based on number of results
  // ~1s for search, ~0.5s per detail, ~2s per scrape, ~1s for sheet
  const estimatedTime = 2000 + (maxResults * 500) + (maxResults * 2000) + 1000;
  const stageTimings = [
    { stage: 'search', endPercent: 10, endTime: 2000 },
    { stage: 'details', endPercent: 30, endTime: 2000 + maxResults * 400 },
    { stage: 'scrape', endPercent: 85, endTime: 2000 + maxResults * 400 + maxResults * 1500 },
    { stage: 'sheet', endPercent: 95, endTime: estimatedTime - 500 },
  ];
  
  let startTime = Date.now();
  discoverProgressInterval = setInterval(() => {
    const elapsed = Date.now() - startTime;
    let currentStage = 'search';
    let progress = 5;
    
    for (let i = stageTimings.length - 1; i >= 0; i--) {
      if (elapsed >= stageTimings[i].endTime) {
        currentStage = stageTimings[i + 1]?.stage || 'sheet';
        progress = stageTimings[i].endPercent;
        break;
      } else if (i === 0) {
        currentStage = 'search';
        progress = Math.min(10, 5 + (elapsed / stageTimings[0].endTime) * 5);
      } else if (elapsed >= stageTimings[i - 1].endTime) {
        currentStage = stageTimings[i].stage;
        const stageStart = stageTimings[i - 1].endTime;
        const stageEnd = stageTimings[i].endTime;
        const stageDuration = stageEnd - stageStart;
        const stageElapsed = elapsed - stageStart;
        const prevPercent = stageTimings[i - 1].endPercent;
        const endPercent = stageTimings[i].endPercent;
        progress = prevPercent + (stageElapsed / stageDuration) * (endPercent - prevPercent);
        break;
      }
    }
    
    setDiscoverStage(currentStage, Math.min(progress, 95));
  }, 200);
}

function completeDiscoverProgress() {
  setDiscoverStage('sheet', 100);
  document.querySelectorAll('.progress-stage').forEach(s => {
    s.classList.remove('active');
    s.classList.add('done');
  });
  setTimeout(hideDiscoverProgress, 600);
}

function getDiscoverQuery() {
  const stateVal = (document.getElementById('discoverState').value || '').trim();
  const cityVal = (document.getElementById('discoverCity').value || '').trim();
  if (!stateVal) return '';
  if (cityVal) return `${cityVal}, ${stateVal}`;
  return stateVal;
}

async function runDiscover() {
  const btn = document.getElementById('discoverBtn');
  const wrap = document.getElementById('discoverPreviewWrap');
  const preview = document.getElementById('discoverPreview');
  const query = getDiscoverQuery();
  if (!query) {
    preview.innerHTML = '<p class="empty-state">Please select a state.</p>';
    wrap.style.display = 'block';
    return;
  }
  btn.disabled = true;
  btn.classList.add('loading');
  
  const maxResults = parseInt(document.getElementById('discoverMax').value, 10) || 20;
  showDiscoverProgress();
  startDiscoverProgressSimulation(maxResults);
  
  try {
    const res = await fetch(`${API}/discover`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query,
        target: document.getElementById('discoverTarget').value,
        max_results: maxResults,
        add_to_sheet: true,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      hideDiscoverProgress();
      const msg = Array.isArray(data.detail) ? data.detail.join(', ') : (data.detail || 'Discover failed');
      preview.innerHTML = `<p class="empty-state">${escapeHtml(msg)}</p>`;
      wrap.style.display = 'block';
      return;
    }
    completeDiscoverProgress();
    discoveredPlaces = data.places || [];
    const countEl = document.getElementById('discoverPreviewCount');
    const addErrWrap = document.getElementById('discoverAddToSheetError');
    addErrWrap.style.display = 'none';
    addErrWrap.innerHTML = '';
    const added = data.added ?? 0;
    const skipped = data.skipped_duplicates ?? 0;
    const addErr = data.add_to_sheet_error;
    const saEmail = data.service_account_email || '';
    if (addErr) {
      countEl.textContent = `${discoveredPlaces.length} places — Could not add to sheet`;
      addErrWrap.style.display = 'block';
      addErrWrap.innerHTML = `
        <p class="discover-permission-message">${escapeHtml(addErr)}</p>
        ${saEmail ? `
          <div class="discover-permission-actions">
            <span class="discover-permission-email">${escapeHtml(saEmail)}</span>
            <button type="button" class="btn btn-ghost btn-sm discover-copy-email">Copy email</button>
          </div>
          <p class="discover-permission-hint">Open your leads sheet → Share → paste the email above → set as Editor → Send.</p>
        ` : ''}
      `;
      if (saEmail) {
        addErrWrap.querySelector('.discover-copy-email')?.addEventListener('click', function () {
          navigator.clipboard.writeText(saEmail).then(() => {
            this.textContent = 'Copied!';
            setTimeout(() => { this.textContent = 'Copy email'; }, 2000);
          });
        });
      }
    } else if (discoveredPlaces.length && (added > 0 || skipped > 0)) {
      countEl.textContent = `${discoveredPlaces.length} places — Added ${added} to leads sheet${skipped ? ` (${skipped} duplicates skipped)` : ''}`;
      loadLeads();
      loadFunnel();
    } else {
      countEl.textContent = `${discoveredPlaces.length} places`;
    }
    if (!discoveredPlaces.length) {
      preview.innerHTML = '<p class="empty-state">No places found. Try a different query or location. Check the debug section below.</p>';
    } else {
      preview.innerHTML = `
        <table class="leads-table">
          <thead>
            <tr>
              <th>Company</th>
              <th>Email</th>
              <th>Website</th>
              <th>Phone</th>
              <th>Address</th>
            </tr>
          </thead>
          <tbody>
            ${discoveredPlaces.map(p => `
              <tr>
                <td>${escapeHtml(p.company || '')}</td>
                <td>${escapeHtml(p.email || '')}</td>
                <td>${p.website ? `<a href="${escapeHtml(p.website)}" target="_blank" rel="noopener">Link</a>` : ''}</td>
                <td>${escapeHtml(p.phone || '')}</td>
                <td>${escapeHtml(p.address || '')}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      `;
    }
    const debug = data.debug || {};
    const debugWrap = document.getElementById('discoverDebugWrap');
    const debugSummary = document.getElementById('discoverDebugSummary');
    const debugSteps = document.getElementById('discoverDebugSteps');
    if (debug.summary || (debug.steps && debug.steps.length)) {
      debugSummary.textContent = debug.summary || '';
      debugSteps.textContent = debug.steps ? JSON.stringify(debug.steps, null, 2) : '';
      debugWrap.style.display = 'block';
    } else {
      debugWrap.style.display = 'none';
    }
    wrap.style.display = 'block';
  } catch (e) {
    hideDiscoverProgress();
    preview.innerHTML = `<p class="empty-state">${escapeHtml(String(e.message))}</p>`;
    document.getElementById('discoverDebugSummary').textContent = String(e.message);
    document.getElementById('discoverDebugSteps').textContent = '';
    document.getElementById('discoverDebugWrap').style.display = 'block';
    wrap.style.display = 'block';
  } finally {
    btn.disabled = false;
    btn.classList.remove('loading');
  }
}

document.getElementById('discoverBtn').addEventListener('click', runDiscover);

document.getElementById('configureBtn').addEventListener('click', showSetupPage);
document.getElementById('backToDashboard').addEventListener('click', async () => {
  const config = await checkConfig();
  if (config.ok) {
    showPage('dashboard');
    initDashboard();
  }
});

document.getElementById('service_account_file').addEventListener('change', function() {
  const status = document.getElementById('saStatus');
  status.textContent = this.files?.length ? `Selected: ${this.files[0].name}` : 'Upload the JSON key from Google Cloud Console';
});

// Filter event listeners
document.getElementById('applyFiltersBtn').addEventListener('click', () => loadLeads(getFiltersFromUI()));
document.getElementById('clearFiltersBtn').addEventListener('click', () => { clearFiltersUI(); loadLeads(); });
document.getElementById('recomputeScoresBtn').addEventListener('click', recomputeScores);
initLogCallModal();

// ==================== TEMPLATES ====================

let templates = [];

async function loadTemplates() {
  const wrap = document.getElementById('templatesList');
  try {
    const res = await fetch(`${API}/templates`);
    templates = await res.json();
    if (!res.ok) {
      templates = [];
    }
    updateRunTemplateSelect();  // Update the run campaign dropdown
    if (!templates?.length) {
      wrap.innerHTML = '<p class="empty-state">No templates yet</p>';
      return;
    }
    wrap.innerHTML = templates.map(t => `
      <div class="template-item" data-id="${escapeHtml(t.TemplateId)}">
        <div class="template-info">
          <strong>${escapeHtml(t.Name)}</strong>
          <span class="template-id">${escapeHtml(t.TemplateId)}</span>
          <div class="template-subject">${escapeHtml(t.Subject)}</div>
        </div>
        <div class="template-actions">
          <button class="btn btn-ghost btn-sm edit-template-btn">Edit</button>
          <button class="btn btn-ghost btn-sm delete-template-btn">Delete</button>
        </div>
      </div>
    `).join('');
    // Add event listeners
    wrap.querySelectorAll('.edit-template-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const id = btn.closest('.template-item').dataset.id;
        editTemplate(id);
      });
    });
    wrap.querySelectorAll('.delete-template-btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        const id = btn.closest('.template-item').dataset.id;
        if (confirm(`Delete template ${id}?`)) {
          await fetch(`${API}/templates/${id}`, { method: 'DELETE' });
          loadTemplates();
        }
      });
    });
  } catch (e) {
    wrap.innerHTML = `<p class="empty-state">${escapeHtml(e.message)}</p>`;
  }
}

function editTemplate(templateId) {
  const t = templates.find(x => x.TemplateId === templateId);
  if (!t) return;
  document.getElementById('templateFormId').value = templateId;
  document.getElementById('templateId').value = t.TemplateId;
  document.getElementById('templateId').disabled = true;
  document.getElementById('templateName').value = t.Name;
  document.getElementById('templateSubject').value = t.Subject;
  document.getElementById('templateBody').value = t.Body;
  document.getElementById('templateFormWrap').style.display = 'block';
}

function showAddTemplateForm() {
  document.getElementById('templateFormId').value = '';
  document.getElementById('templateId').value = '';
  document.getElementById('templateId').disabled = false;
  document.getElementById('templateName').value = '';
  document.getElementById('templateSubject').value = '';
  document.getElementById('templateBody').value = '';
  document.getElementById('templateFormWrap').style.display = 'block';
}

async function saveTemplate(e) {
  e.preventDefault();
  const existingId = document.getElementById('templateFormId').value;
  const templateId = document.getElementById('templateId').value.trim();
  const name = document.getElementById('templateName').value.trim();
  const subject = document.getElementById('templateSubject').value.trim();
  const body = document.getElementById('templateBody').value;
  if (!templateId || !name || !subject) {
    alert('Please fill in required fields');
    return;
  }
  try {
    if (existingId) {
      await fetch(`${API}/templates/${existingId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, subject, body }),
      });
    } else {
      await fetch(`${API}/templates`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ template_id: templateId, name, subject, body }),
      });
    }
    document.getElementById('templateFormWrap').style.display = 'none';
    loadTemplates();
  } catch (e) {
    alert(e.message);
  }
}

document.getElementById('addTemplateBtn').addEventListener('click', showAddTemplateForm);
document.getElementById('cancelTemplateBtn').addEventListener('click', () => {
  document.getElementById('templateFormWrap').style.display = 'none';
});
document.getElementById('templateForm').addEventListener('submit', saveTemplate);

// ==================== SEQUENCES ====================

let sequences = [];
let sequenceStepCounter = 0;

async function loadSequences() {
  const wrap = document.getElementById('sequencesList');
  try {
    const res = await fetch(`${API}/sequences`);
    sequences = await res.json();
    if (!res.ok || !sequences?.length) {
      wrap.innerHTML = '<p class="empty-state">No sequences yet</p>';
      loadSequenceProgress();
      return;
    }
    wrap.innerHTML = sequences.map(s => `
      <div class="sequence-item" data-id="${escapeHtml(s.SequenceId)}">
        <div class="sequence-info">
          <strong>${escapeHtml(s.Name)}</strong>
          <span class="sequence-id">${escapeHtml(s.SequenceId)}</span>
          <div class="sequence-steps-count">${s.steps?.length || 0} steps</div>
        </div>
        <div class="sequence-actions">
          <button class="btn btn-ghost btn-sm enroll-sequence-btn">Enroll leads</button>
          <button class="btn btn-ghost btn-sm delete-sequence-btn">Delete</button>
        </div>
      </div>
    `).join('');
    // Add event listeners
    wrap.querySelectorAll('.delete-sequence-btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        const id = btn.closest('.sequence-item').dataset.id;
        if (confirm(`Delete sequence ${id}?`)) {
          await fetch(`${API}/sequences/${id}`, { method: 'DELETE' });
          loadSequences();
        }
      });
    });
    wrap.querySelectorAll('.enroll-sequence-btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        const id = btn.closest('.sequence-item').dataset.id;
        const count = prompt('How many leads to enroll? (from top of filtered list)');
        if (!count) return;
        await enrollLeadsInSequence(id, parseInt(count, 10));
      });
    });
    loadSequenceProgress();
  } catch (e) {
    wrap.innerHTML = `<p class="empty-state">${escapeHtml(e.message)}</p>`;
  }
}

async function enrollLeadsInSequence(sequenceId, count) {
  try {
    const filters = getFiltersFromUI();
    const res = await fetch(`${API}/leads/filtered`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(filters),
    });
    const data = await res.json();
    const leads = data.leads || [];
    const leadKeys = leads.slice(0, count).map(l => `${l.Company || ''}|${l.Address || ''}`);
    if (!leadKeys.length) {
      alert('No leads match the current filters');
      return;
    }
    const enrollRes = await fetch(`${API}/sequences/enroll`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lead_keys: leadKeys, sequence_id: sequenceId }),
    });
    const enrollData = await enrollRes.json();
    if (enrollRes.ok) {
      alert(`Enrolled ${enrollData.enrolled} leads in sequence`);
      loadSequenceProgress();
    } else {
      alert(enrollData.detail || 'Failed to enroll');
    }
  } catch (e) {
    alert(e.message);
  }
}

function addSequenceStep() {
  const list = document.getElementById('sequenceStepList');
  const idx = sequenceStepCounter++;
  const div = document.createElement('div');
  div.className = 'sequence-step-row';
  div.dataset.idx = idx;
  div.innerHTML = `
    <select class="step-type">
      <option value="email">Email</option>
      <option value="call">Call</option>
    </select>
    <select class="step-template">
      <option value="">Select template</option>
      ${templates.map(t => `<option value="${escapeHtml(t.TemplateId)}">${escapeHtml(t.Name)}</option>`).join('')}
    </select>
    <input type="number" class="step-delay" min="0" value="1" placeholder="Days">
    <span>days</span>
    <button type="button" class="btn btn-ghost btn-sm remove-step-btn">Remove</button>
  `;
  div.querySelector('.remove-step-btn').addEventListener('click', () => div.remove());
  list.appendChild(div);
}

function showAddSequenceForm() {
  document.getElementById('sequenceId').value = '';
  document.getElementById('sequenceName').value = '';
  document.getElementById('sequenceEntryRule').value = '';
  document.getElementById('sequenceStepList').innerHTML = '';
  sequenceStepCounter = 0;
  document.getElementById('sequenceFormWrap').style.display = 'block';
}

async function saveSequence(e) {
  e.preventDefault();
  const sequenceId = document.getElementById('sequenceId').value.trim();
  const name = document.getElementById('sequenceName').value.trim();
  const entryRule = document.getElementById('sequenceEntryRule').value.trim();
  if (!sequenceId || !name) {
    alert('Please fill in required fields');
    return;
  }
  const stepRows = document.querySelectorAll('.sequence-step-row');
  const steps = [];
  stepRows.forEach((row, i) => {
    steps.push({
      StepOrder: i,
      Type: row.querySelector('.step-type').value,
      TemplateId: row.querySelector('.step-template').value,
      DelayDays: parseInt(row.querySelector('.step-delay').value, 10) || 0,
      Condition: '',
    });
  });
  try {
    const res = await fetch(`${API}/sequences`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sequence_id: sequenceId, name, steps, entry_rule: entryRule }),
    });
    if (res.ok) {
      document.getElementById('sequenceFormWrap').style.display = 'none';
      loadSequences();
    } else {
      const data = await res.json();
      alert(data.detail || 'Failed to save sequence');
    }
  } catch (e) {
    alert(e.message);
  }
}

async function runSequences() {
  const btn = document.getElementById('runSequencesBtn');
  const status = document.getElementById('sequencesStatus');
  btn.disabled = true;
  btn.classList.add('loading');
  status.textContent = 'Running...';
  try {
    const res = await fetch(`${API}/sequences/run`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      status.textContent = `Processed ${data.processed} steps${data.errors?.length ? ` (${data.errors.length} errors)` : ''}`;
      loadSequenceProgress();
      loadLeads(getFiltersFromUI());
    } else {
      status.textContent = data.detail || 'Failed';
    }
  } catch (e) {
    status.textContent = e.message;
  } finally {
    btn.disabled = false;
    btn.classList.remove('loading');
  }
}

async function loadSequenceProgress() {
  const wrap = document.getElementById('sequenceProgressList');
  try {
    const res = await fetch(`${API}/sequences/progress`);
    const progress = await res.json();
    if (!res.ok || !progress?.length) {
      wrap.innerHTML = '<p class="empty-state">No leads enrolled in sequences</p>';
      return;
    }
    wrap.innerHTML = `
      <table class="progress-table">
        <thead>
          <tr>
            <th>Lead</th>
            <th>Sequence</th>
            <th>Step</th>
            <th>Next run</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          ${progress.map(p => `
            <tr>
              <td>${escapeHtml(p.LeadKey || '')}</td>
              <td>${escapeHtml(p.SequenceId || '')}</td>
              <td>${p.StepIndex}</td>
              <td>${escapeHtml(p.NextRunAt || '')}</td>
              <td class="status-${(p.Status || '').toLowerCase()}">${escapeHtml(p.Status || '')}</td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } catch (e) {
    wrap.innerHTML = `<p class="empty-state">${escapeHtml(e.message)}</p>`;
  }
}

document.getElementById('addSequenceBtn').addEventListener('click', showAddSequenceForm);
document.getElementById('cancelSequenceBtn').addEventListener('click', () => {
  document.getElementById('sequenceFormWrap').style.display = 'none';
});
document.getElementById('addStepBtn').addEventListener('click', addSequenceStep);
document.getElementById('sequenceForm').addEventListener('submit', saveSequence);
document.getElementById('runSequencesBtn').addEventListener('click', runSequences);

// ==================== INBOX ====================

let allInboxEmails = []; // Store all emails for filtering
let inboxSummary = null;

async function loadInbox() {
  const wrap = document.getElementById('inboxList');
  const summaryWrap = document.getElementById('inboxSummary');
  const notificationBadge = document.getElementById('inboxNotificationBadge');
  const notificationBanner = document.getElementById('inboxNotificationBanner');
  
  const days = parseInt(document.getElementById('inboxDays').value, 10) || 7;
  const filterOutreach = document.getElementById('filterOutreachOnly').checked;
  
  wrap.innerHTML = '<p class="empty-state">Loading replies with AI classification...</p>';
  
  try {
    const res = await fetch(`${API}/inbox/replies?days=${days}&max_results=50&filter_outreach=${filterOutreach}&use_ai=true`);
    const data = await res.json();
    
    if (!res.ok) {
      wrap.innerHTML = `<p class="empty-state">${escapeHtml(data.detail || 'Failed to load')}</p>`;
      return;
    }
    
    const emails = data.emails || [];
    allInboxEmails = emails;
    inboxSummary = data.summary || {};
    
    // Update summary stats
    updateInboxSummary(inboxSummary);
    
    // Update notification badge
    updateInboxNotifications(inboxSummary);
    
    // Apply classification filter if set
    const classificationFilter = document.getElementById('filterClassification').value;
    let filteredEmails = emails;
    if (classificationFilter) {
      filteredEmails = emails.filter(e => 
        e.classification?.classification === classificationFilter
      );
    }
    
    if (!filteredEmails.length) {
      const message = filterOutreach 
        ? `No outreach-related emails found in the last ${days} days` 
        : `No emails found in the last ${days} days`;
      wrap.innerHTML = `<p class="empty-state">${message}</p>`;
      return;
    }
    
    renderInboxEmails(filteredEmails);
    
  } catch (e) {
    wrap.innerHTML = `<p class="empty-state">${escapeHtml(e.message)}</p>`;
  }
}

function updateInboxSummary(summary) {
  const summaryWrap = document.getElementById('inboxSummary');
  if (!summary || summary.total_emails === 0) {
    summaryWrap.style.display = 'none';
    return;
  }
  
  summaryWrap.style.display = 'flex';
  document.getElementById('summaryOutreachCount').textContent = summary.outreach_related || 0;
  document.getElementById('summaryInterestedCount').textContent = summary.interested_count || 0;
  document.getElementById('summaryQuestionCount').textContent = summary.question_count || 0;
  document.getElementById('summaryImportantCount').textContent = summary.important_count || 0;
}

function updateInboxNotifications(summary) {
  const badge = document.getElementById('inboxNotificationBadge');
  const banner = document.getElementById('inboxNotificationBanner');
  const notificationCount = document.getElementById('notificationCount');
  const notificationText = document.getElementById('notificationText');
  
  const importantCount = summary.important_count || 0;
  
  if (importantCount > 0) {
    // Show badge
    badge.style.display = 'inline-flex';
    notificationCount.textContent = importantCount;
    
    // Show banner with details
    banner.style.display = 'flex';
    const interested = summary.interested_count || 0;
    const questions = summary.question_count || 0;
    
    let details = [];
    if (interested > 0) details.push(`${interested} interested`);
    if (questions > 0) details.push(`${questions} with questions`);
    
    notificationText.textContent = details.length 
      ? details.join(', ') 
      : `${importantCount} email${importantCount > 1 ? 's' : ''} need${importantCount === 1 ? 's' : ''} your attention`;
  } else {
    badge.style.display = 'none';
    banner.style.display = 'none';
  }
}

function renderInboxEmails(emails) {
  const wrap = document.getElementById('inboxList');
  
  wrap.innerHTML = emails.map(r => {
    const cls = r.classification || {};
    const importance = cls.importance || 'low';
    const classification = cls.classification || 'unknown';
    const reason = cls.reason || '';
    const aiUsed = cls.ai_used !== false;
    
    // Build CSS classes
    const itemClasses = ['inbox-item'];
    if (importance === 'high') itemClasses.push('importance-high');
    if (importance === 'medium') itemClasses.push('importance-medium');
    itemClasses.push(`classification-${classification}`);
    
    // Classification tag
    const tagClass = `tag-${classification}`;
    const tagLabels = {
      'interested': 'Interested',
      'question': 'Question',
      'not_interested': 'Not Interested',
      'reply': 'Reply',
      'bounce': 'Bounce',
      'spam': 'Spam',
      'other': 'Other'
    };
    const tagLabel = tagLabels[classification] || classification;
    
    return `
      <div class="${itemClasses.join(' ')}" data-id="${escapeHtml(r.id)}" data-from="${escapeHtml(r.from_email || '')}">
        <div class="inbox-item-header">
          <div class="inbox-from">
            ${importance === 'high' ? '<span class="inbox-importance-badge importance-high">!</span>' : ''}
            ${importance === 'medium' ? '<span class="inbox-importance-badge importance-medium">!</span>' : ''}
            <strong>${escapeHtml(r.from_name || r.from_email || 'Unknown')}</strong>
            <span class="inbox-classification-tag ${tagClass}">${tagLabel}</span>
            <span class="inbox-email">${escapeHtml(r.from_email || '')}</span>
          </div>
          <span class="inbox-date">${escapeHtml(r.date || '')}</span>
        </div>
        <div class="inbox-subject">${escapeHtml(r.subject || '(no subject)')}</div>
        <div class="inbox-snippet">${escapeHtml(r.snippet || '')}</div>
        ${reason ? `<div class="inbox-ai-reason">${aiUsed ? 'AI: ' : ''}${escapeHtml(reason)}</div>` : ''}
        <div class="inbox-match">
          ${r.matched_lead 
            ? `<span class="inbox-matched">Matched: ${escapeHtml(r.matched_lead.Company || '')} (${escapeHtml(r.matched_lead.Email || '')})</span>`
            : '<span class="inbox-unmatched">No lead match</span>'
          }
        </div>
        <div class="inbox-actions">
          <button class="btn btn-sm btn-primary triage-interested-btn">Interested</button>
          <button class="btn btn-sm btn-ghost triage-replied-btn">Replied</button>
          <button class="btn btn-sm btn-ghost triage-not-interested-btn">Not Interested</button>
        </div>
      </div>
    `;
  }).join('');

  // Add event listeners for triage buttons
  wrap.querySelectorAll('.triage-interested-btn').forEach(btn => {
    btn.addEventListener('click', () => triageReply(btn, 'Interested'));
  });
  wrap.querySelectorAll('.triage-replied-btn').forEach(btn => {
    btn.addEventListener('click', () => triageReply(btn, 'Replied'));
  });
  wrap.querySelectorAll('.triage-not-interested-btn').forEach(btn => {
    btn.addEventListener('click', () => triageReply(btn, 'Not Interested'));
  });
}

function filterInboxByClassification() {
  const classificationFilter = document.getElementById('filterClassification').value;
  let filteredEmails = allInboxEmails;
  
  if (classificationFilter) {
    filteredEmails = allInboxEmails.filter(e => 
      e.classification?.classification === classificationFilter
    );
  }
  
  if (!filteredEmails.length) {
    document.getElementById('inboxList').innerHTML = '<p class="empty-state">No emails match the filter</p>';
    return;
  }
  
  renderInboxEmails(filteredEmails);
}

function viewImportantEmails() {
  document.getElementById('filterClassification').value = '';
  document.getElementById('filterOutreachOnly').checked = true;
  
  // Filter to only important emails
  const importantEmails = allInboxEmails.filter(e => 
    e.classification?.importance === 'high'
  );
  
  if (importantEmails.length) {
    renderInboxEmails(importantEmails);
  } else {
    loadInbox();
  }
}

function dismissNotificationBanner() {
  document.getElementById('inboxNotificationBanner').style.display = 'none';
}

async function triageReply(btn, status) {
  const item = btn.closest('.inbox-item');
  const replyId = item.dataset.id;
  const fromEmail = item.dataset.from;

  // Check if matched
  const matchedSpan = item.querySelector('.inbox-matched');
  let leadEmail = null;
  if (matchedSpan) {
    // Extract email from the match text
    const match = matchedSpan.textContent.match(/\(([^)]+)\)/);
    if (match) leadEmail = match[1];
  }
  
  if (!leadEmail) {
    leadEmail = prompt('No lead match found. Enter lead email to update:', fromEmail);
    if (!leadEmail) return;
  }

  btn.disabled = true;
  try {
    const res = await fetch(`${API}/inbox/replies/${replyId}/triage`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reply_status: status, lead_email: leadEmail }),
    });
    const data = await res.json();
    if (res.ok) {
      item.classList.add('triaged');
      item.querySelector('.inbox-actions').innerHTML = `<span class="triaged-status">Marked as ${status}</span>`;
      // Refresh leads to show updated status
      loadLeads(getFiltersFromUI());
    } else {
      alert(data.detail || 'Failed to triage');
    }
  } catch (e) {
    alert(e.message);
  } finally {
    btn.disabled = false;
  }
}

document.getElementById('refreshInboxBtn').addEventListener('click', loadInbox);
document.getElementById('inboxDays').addEventListener('change', loadInbox);
document.getElementById('filterOutreachOnly').addEventListener('change', loadInbox);
document.getElementById('filterClassification').addEventListener('change', filterInboxByClassification);
document.getElementById('viewImportantBtn').addEventListener('click', viewImportantEmails);
document.getElementById('dismissNotificationBtn').addEventListener('click', dismissNotificationBanner);

// ===== Email Customization =====

const DEFAULT_TEMPLATES = {
  'first-touch': {
    subject: "{name}, quick tip for {company}",
    opening: "Hi {name},",
    body: "I noticed lots of Ohio SMBs like {company} are dealing with {pain_point} in 2026.\n\nAt Nexgentics (Cincinnati, OH), we help fix that fast—proactive monitoring, security basics, no big contracts.",
    cta: "Quick win: Here's a 1-page checklist to spot your biggest risks (no strings). Open to a 10-min chat if it fits?",
    closing: "Best,"
  },
  'follow-up-1': {
    subject: "Following up - {company}",
    opening: "Hi {name},",
    body: "I wanted to follow up on my previous email about helping {company} with IT security and support.\n\nI know you're busy, so I'll keep this brief.",
    cta: "Would a quick 10-minute call work this week to see if we're a fit?",
    closing: "Thanks,"
  },
  'follow-up-2': {
    subject: "One more try - {company}",
    opening: "Hi {name},",
    body: "I've reached out a couple times about IT support for {company}.\n\nI don't want to be a pest, but I genuinely think we could help with {pain_point}.",
    cta: "If you're interested, just reply 'yes' and I'll send over some times. If not, no worries at all!",
    closing: "Cheers,"
  },
  'breakup': {
    subject: "Should I close your file?",
    opening: "Hi {name},",
    body: "I've tried reaching out a few times but haven't heard back. I totally understand—everyone's busy.\n\nI'll assume the timing isn't right for {company} right now.",
    cta: "If things change and you want to chat about IT support, just reply to this email. I'll be here!",
    closing: "Talk soon,"
  }
};

const DEFAULT_SIGNATURE = {
  name: '',
  title: '',
  company: 'Nexgentics',
  phone: '',
  email: '',
  website: '',
  address: '',
  calendar: '',
  style: 'professional',
  includeCalendar: false
};

let emailSignature = { ...DEFAULT_SIGNATURE };
let savedTemplates = [];
let currentTemplateId = 'first-touch';

let sampleLead = {
  name: "John",
  company: "First Community Church",
  pain_point: "rising cyber threats and Windows downtime costs",
  address: "3777 Dublin Rd, Columbus, OH",
  phone: "(614) 488-0681",
  email: "info@fcchurch.com",
  website: "https://fcchurch.com"
};

// Tab switching
document.querySelectorAll('.email-tab').forEach(tab => {
  tab.addEventListener('click', () => {
    document.querySelectorAll('.email-tab').forEach(t => t.classList.remove('active'));
    document.querySelectorAll('.email-tab-content').forEach(c => c.classList.remove('active'));
    tab.classList.add('active');
    document.getElementById('tab-' + tab.dataset.tab).classList.add('active');
  });
});

function loadEmailTemplate() {
  // Load signature
  const savedSig = localStorage.getItem('emailSignature');
  if (savedSig) {
    try {
      emailSignature = { ...DEFAULT_SIGNATURE, ...JSON.parse(savedSig) };
    } catch (e) {}
  }
  loadSignatureToForm();
  updateSignaturePreview();
  
  // Load saved templates
  const savedTpls = localStorage.getItem('savedEmailTemplates');
  if (savedTpls) {
    try {
      savedTemplates = JSON.parse(savedTpls);
    } catch (e) {}
  }
  renderSavedTemplates();
  
  // Load current template
  const currentTpl = localStorage.getItem('currentEmailTemplate');
  if (currentTpl) {
    try {
      const tpl = JSON.parse(currentTpl);
      document.getElementById('customEmailSubject').value = tpl.subject || '';
      document.getElementById('customEmailOpening').value = tpl.opening || '';
      document.getElementById('customEmailBody').value = tpl.body || '';
      document.getElementById('customEmailCTA').value = tpl.cta || '';
      document.getElementById('customEmailClosing').value = tpl.closing || 'Best,';
      currentTemplateId = tpl.id || 'custom';
      document.getElementById('emailTemplateType').value = currentTemplateId;
    } catch (e) {
      loadTemplateType('first-touch');
    }
  } else {
    loadTemplateType('first-touch');
  }
  
  updateCharCounts();
  updateEmailPreview();
}

function loadTemplateType(type) {
  const tpl = DEFAULT_TEMPLATES[type] || DEFAULT_TEMPLATES['first-touch'];
  document.getElementById('customEmailSubject').value = tpl.subject;
  document.getElementById('customEmailOpening').value = tpl.opening;
  document.getElementById('customEmailBody').value = tpl.body;
  document.getElementById('customEmailCTA').value = tpl.cta;
  document.getElementById('customEmailClosing').value = tpl.closing;
  currentTemplateId = type;
  updateCharCounts();
  updateEmailPreview();
}

function getCurrentTemplate() {
  return {
    id: currentTemplateId,
    subject: document.getElementById('customEmailSubject').value,
    opening: document.getElementById('customEmailOpening').value,
    body: document.getElementById('customEmailBody').value,
    cta: document.getElementById('customEmailCTA').value,
    closing: document.getElementById('customEmailClosing').value
  };
}

function getFullEmailBody() {
  const tpl = getCurrentTemplate();
  return `${tpl.opening}\n\n${tpl.body}\n\n${tpl.cta}\n\n${tpl.closing}`;
}

function saveEmailTemplate() {
  const tpl = getCurrentTemplate();
  localStorage.setItem('currentEmailTemplate', JSON.stringify(tpl));
  showStatus('emailSaveStatus', 'Saved!');
}

function saveAsNewTemplate() {
  const name = prompt('Enter a name for this template:', 'My Template');
  if (!name) return;
  
  const tpl = getCurrentTemplate();
  tpl.id = 'custom-' + Date.now();
  tpl.name = name;
  savedTemplates.push(tpl);
  localStorage.setItem('savedEmailTemplates', JSON.stringify(savedTemplates));
  renderSavedTemplates();
  showStatus('emailSaveStatus', 'Saved as "' + name + '"');
}

function resetEmailTemplate() {
  loadTemplateType('first-touch');
  localStorage.removeItem('currentEmailTemplate');
  showStatus('emailSaveStatus', 'Reset to default');
}

function renderSavedTemplates() {
  const list = document.getElementById('savedTemplatesList');
  if (!savedTemplates.length) {
    list.innerHTML = '<p class="empty-templates">No saved templates yet. Create one using "Save as new..."</p>';
    return;
  }
  
  list.innerHTML = savedTemplates.map((tpl, idx) => `
    <div class="saved-template-item" data-idx="${idx}">
      <div class="saved-template-info">
        <div class="saved-template-name">${escapeHtml(tpl.name || 'Untitled')}</div>
        <div class="saved-template-subject">${escapeHtml(tpl.subject || '')}</div>
      </div>
      <div class="saved-template-actions">
        <button class="btn btn-ghost btn-sm load-template-btn" data-idx="${idx}">Load</button>
        <button class="btn btn-ghost btn-sm delete-template-btn" data-idx="${idx}">Delete</button>
      </div>
    </div>
  `).join('');
  
  list.querySelectorAll('.load-template-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const tpl = savedTemplates[btn.dataset.idx];
      document.getElementById('customEmailSubject').value = tpl.subject || '';
      document.getElementById('customEmailOpening').value = tpl.opening || '';
      document.getElementById('customEmailBody').value = tpl.body || '';
      document.getElementById('customEmailCTA').value = tpl.cta || '';
      document.getElementById('customEmailClosing').value = tpl.closing || 'Best,';
      document.getElementById('emailTemplateType').value = 'custom';
      currentTemplateId = tpl.id;
      updateCharCounts();
      updateEmailPreview();
      document.querySelector('.email-tab[data-tab="compose"]').click();
    });
  });
  
  list.querySelectorAll('.delete-template-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (confirm('Delete this template?')) {
        savedTemplates.splice(btn.dataset.idx, 1);
        localStorage.setItem('savedEmailTemplates', JSON.stringify(savedTemplates));
        renderSavedTemplates();
      }
    });
  });
}

function showStatus(id, msg) {
  const el = document.getElementById(id);
  el.textContent = msg;
  setTimeout(() => { el.textContent = ''; }, 2500);
}

function updateCharCounts() {
  const subject = document.getElementById('customEmailSubject').value;
  const body = document.getElementById('customEmailBody').value;
  document.getElementById('subjectCharCount').textContent = subject.length;
  document.getElementById('bodyCharCount').textContent = body.length;
  document.getElementById('bodyWordCount').textContent = body.trim() ? body.trim().split(/\s+/).length : 0;
}

function renderTemplate(template, lead) {
  return template
    .replace(/\{name\}/gi, lead.name || '')
    .replace(/\{company\}/gi, lead.company || '')
    .replace(/\{pain_point\}/gi, lead.pain_point || 'rising cyber threats and Windows downtime costs')
    .replace(/\{address\}/gi, lead.address || '')
    .replace(/\{phone\}/gi, lead.phone || '')
    .replace(/\{email\}/gi, lead.email || '')
    .replace(/\{website\}/gi, lead.website || '');
}

function updateEmailPreview() {
  const tpl = getCurrentTemplate();
  const previewLead = getPreviewLead();
  
  // Update envelope
  document.getElementById('previewFrom').textContent = `${emailSignature.name || 'Your Name'} <${emailSignature.email || 'you@gmail.com'}>`;
  document.getElementById('previewTo').textContent = previewLead.email || 'lead@company.com';
  document.getElementById('previewSubject').textContent = renderTemplate(tpl.subject, previewLead);
  
  // Build full body
  const fullBody = `${tpl.opening}\n\n${tpl.body}\n\n${tpl.cta}\n\n${tpl.closing}`;
  document.getElementById('previewBody').textContent = renderTemplate(fullBody, previewLead);
  
  // Signature
  updateSignatureInPreview();
}

function getPreviewLead() {
  const previewLead = { ...sampleLead };
  const selectEl = document.getElementById('previewLeadSelect');
  if (selectEl && selectEl.value) {
    try {
      const lead = JSON.parse(selectEl.value);
      previewLead.name = lead.Name || lead.name || sampleLead.name;
      previewLead.company = lead.Company || lead.company || sampleLead.company;
      previewLead.pain_point = lead.PainPoint || lead.pain_point || sampleLead.pain_point;
      previewLead.address = lead.Address || lead.address || sampleLead.address;
      previewLead.phone = lead.Phone || lead.phone || sampleLead.phone;
      previewLead.email = lead.Email || lead.email || sampleLead.email;
      previewLead.website = lead.Website || lead.website || sampleLead.website;
    } catch (e) {}
  }
  return previewLead;
}

// Signature functions
function loadSignatureToForm() {
  document.getElementById('sigName').value = emailSignature.name || '';
  document.getElementById('sigTitle').value = emailSignature.title || '';
  document.getElementById('sigCompany').value = emailSignature.company || '';
  document.getElementById('sigPhone').value = emailSignature.phone || '';
  document.getElementById('sigEmail').value = emailSignature.email || '';
  document.getElementById('sigWebsite').value = emailSignature.website || '';
  document.getElementById('sigAddress').value = emailSignature.address || '';
  document.getElementById('sigCalendar').value = emailSignature.calendar || '';
  document.getElementById('sigStyle').value = emailSignature.style || 'professional';
  document.getElementById('sigIncludeCalendar').checked = emailSignature.includeCalendar || false;
}

function getSignatureFromForm() {
  return {
    name: document.getElementById('sigName').value.trim(),
    title: document.getElementById('sigTitle').value.trim(),
    company: document.getElementById('sigCompany').value.trim(),
    phone: document.getElementById('sigPhone').value.trim(),
    email: document.getElementById('sigEmail').value.trim(),
    website: document.getElementById('sigWebsite').value.trim(),
    address: document.getElementById('sigAddress').value.trim(),
    calendar: document.getElementById('sigCalendar').value.trim(),
    style: document.getElementById('sigStyle').value,
    includeCalendar: document.getElementById('sigIncludeCalendar').checked
  };
}

function saveSignature() {
  emailSignature = getSignatureFromForm();
  localStorage.setItem('emailSignature', JSON.stringify(emailSignature));
  updateSignaturePreview();
  updateEmailPreview();
  showStatus('signatureSaveStatus', 'Signature saved!');
}

function renderSignatureHtml(sig) {
  if (!sig.name && !sig.company) {
    return '<span class="text-muted">Fill in your details to see the signature preview</span>';
  }
  
  let html = '';
  
  if (sig.style === 'minimal') {
    html = `<span class="sig-name">${escapeHtml(sig.name)}</span>`;
    if (sig.company) html += `<br>${escapeHtml(sig.company)}`;
    if (sig.phone) html += ` · ${escapeHtml(sig.phone)}`;
  } else if (sig.style === 'professional') {
    html = `<span class="sig-name">${escapeHtml(sig.name)}</span>`;
    if (sig.title) html += `<br><span class="sig-title">${escapeHtml(sig.title)}</span>`;
    if (sig.company) html += `<br><span class="sig-company">${escapeHtml(sig.company)}</span>`;
    html += '<div class="sig-contact">';
    if (sig.phone) html += `${escapeHtml(sig.phone)}`;
    if (sig.phone && sig.email) html += ' · ';
    if (sig.email) html += `<a href="mailto:${escapeHtml(sig.email)}">${escapeHtml(sig.email)}</a>`;
    html += '</div>';
    if (sig.website) html += `<div class="sig-contact"><a href="${escapeHtml(sig.website)}" target="_blank">${escapeHtml(sig.website.replace(/^https?:\/\//, ''))}</a></div>`;
  } else { // detailed
    html = `<span class="sig-name">${escapeHtml(sig.name)}</span>`;
    if (sig.title) html += `<br><span class="sig-title">${escapeHtml(sig.title)}</span>`;
    if (sig.company) html += `<br><span class="sig-company">${escapeHtml(sig.company)}</span>`;
    html += '<div class="sig-contact">';
    if (sig.phone) html += `📞 ${escapeHtml(sig.phone)}<br>`;
    if (sig.email) html += `✉️ <a href="mailto:${escapeHtml(sig.email)}">${escapeHtml(sig.email)}</a><br>`;
    if (sig.website) html += `🌐 <a href="${escapeHtml(sig.website)}" target="_blank">${escapeHtml(sig.website.replace(/^https?:\/\//, ''))}</a><br>`;
    if (sig.address) html += `📍 ${escapeHtml(sig.address)}`;
    html += '</div>';
  }
  
  if (sig.includeCalendar && sig.calendar) {
    html += `<div class="sig-calendar"><a href="${escapeHtml(sig.calendar)}" target="_blank">📅 Book a meeting</a></div>`;
  }
  
  return html;
}

function updateSignaturePreview() {
  const sig = getSignatureFromForm();
  document.getElementById('signaturePreview').innerHTML = renderSignatureHtml(sig);
}

function updateSignatureInPreview() {
  document.getElementById('previewSignature').innerHTML = renderSignatureHtml(emailSignature);
}

function populatePreviewLeadSelect(leads) {
  const select = document.getElementById('previewLeadSelect');
  if (!select) return;
  const currentValue = select.value;
  
  select.innerHTML = '<option value="">Sample lead</option>';
  
  if (leads && leads.length) {
    const leadsWithEmail = leads.filter(l => (l.Email || l.email || '').trim());
    leadsWithEmail.slice(0, 15).forEach(lead => {
      const name = lead.Company || lead.company || lead.Name || lead.name || 'Unknown';
      const opt = document.createElement('option');
      opt.value = JSON.stringify(lead);
      opt.textContent = name;
      select.appendChild(opt);
    });
  }
  
  if (currentValue) select.value = currentValue;
}

// Placeholder click to insert
document.querySelectorAll('.placeholder-tag').forEach(tag => {
  tag.addEventListener('click', () => {
    const placeholder = tag.dataset.placeholder;
    const bodyEl = document.getElementById('customEmailBody');
    const start = bodyEl.selectionStart;
    const end = bodyEl.selectionEnd;
    const text = bodyEl.value;
    bodyEl.value = text.substring(0, start) + placeholder + text.substring(end);
    bodyEl.focus();
    bodyEl.setSelectionRange(start + placeholder.length, start + placeholder.length);
    updateCharCounts();
    updateEmailPreview();
  });
});

// Test email
async function sendTestEmail() {
  const email = prompt('Send test email to:', emailSignature.email || '');
  if (!email) return;
  
  const btn = document.getElementById('sendTestEmailBtn');
  btn.disabled = true;
  btn.textContent = 'Sending...';
  
  const tpl = getCurrentTemplate();
  const fullBody = `${tpl.opening}\n\n${tpl.body}\n\n${tpl.cta}\n\n${tpl.closing}\n\n---\n${emailSignature.name || ''}\n${emailSignature.title || ''}\n${emailSignature.company || ''}\n${emailSignature.phone || ''}\n${emailSignature.email || ''}`;
  
  // Replace placeholders with sample data
  const previewLead = getPreviewLead();
  const subject = renderTemplate(tpl.subject, previewLead);
  const body = renderTemplate(fullBody, previewLead);
  
  try {
    const res = await fetch(`${API}/test-email`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ to_email: email, subject, body })
    });
    const data = await res.json();
    if (res.ok) {
      alert('Test email sent successfully!');
    } else {
      alert('Failed to send: ' + (data.detail || 'Unknown error'));
    }
  } catch (e) {
    alert('Error: ' + e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Send test email';
  }
}

// Event listeners for email customization
document.getElementById('emailTemplateType').addEventListener('change', (e) => {
  if (e.target.value !== 'custom') {
    loadTemplateType(e.target.value);
  }
});
document.getElementById('customEmailSubject').addEventListener('input', () => { updateCharCounts(); updateEmailPreview(); });
document.getElementById('customEmailOpening').addEventListener('input', updateEmailPreview);
document.getElementById('customEmailBody').addEventListener('input', () => { updateCharCounts(); updateEmailPreview(); });
document.getElementById('customEmailCTA').addEventListener('input', updateEmailPreview);
document.getElementById('customEmailClosing').addEventListener('change', updateEmailPreview);
document.getElementById('previewLeadSelect').addEventListener('change', updateEmailPreview);
document.getElementById('saveEmailTemplateBtn').addEventListener('click', saveEmailTemplate);
document.getElementById('saveAsNewTemplateBtn').addEventListener('click', saveAsNewTemplate);
document.getElementById('resetEmailTemplateBtn').addEventListener('click', resetEmailTemplate);
document.getElementById('sendTestEmailBtn').addEventListener('click', sendTestEmail);

// Signature event listeners
document.querySelectorAll('#tab-signature input, #tab-signature select').forEach(el => {
  el.addEventListener('input', updateSignaturePreview);
  el.addEventListener('change', updateSignaturePreview);
});
document.getElementById('saveSignatureBtn').addEventListener('click', saveSignature);

// ===== End Email Customization =====

(async () => {
  const config = await checkConfig();
  const statusEl = document.getElementById('configStatus');
  updateConfigStatus(statusEl, config);

  if (config.ok) {
    showPage('dashboard');
    document.getElementById('configureBtn').style.display = 'inline-flex';
    document.getElementById('backToDashboard').style.display = 'inline-flex';
    initDashboard();
  } else {
    showPage('setup');
    document.getElementById('backToDashboard').style.display = 'none';
    showSetupPage();
  }
})();
