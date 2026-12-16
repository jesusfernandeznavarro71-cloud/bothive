/* BotHive Support — AI-managed ticket desk (static, local-first) */
(() => {
  'use strict';

  const KEYS = {
    tickets: 'bothive.support.tickets.v1',
    settings: 'bothive.support.settings.v1',
    log: 'bothive.support.ailog.v1'
  };

  const CATS = {
    billing: 'Billing',
    technical: 'Technical',
    account: 'Account',
    abuse: 'Abuse',
    other: 'Other'
  };

  const PRIOS = {
    low: { label: 'Low', sla: 72 },
    normal: { label: 'Normal', sla: 24 },
    high: { label: 'High', sla: 4 },
    urgent: { label: 'Urgent', sla: 1 }
  };

  const STATUSES = { open: 'Open', pending: 'Pending', resolved: 'Resolved' };
  const SENTIMENTS = ['positive', 'neutral', 'negative'];

  const KB = [
    {
      id: 'kb-start',
      title: 'Starting your first bot',
      tags: ['startup', 'deploy', 'node', 'python'],
      body: 'Create a server, pick Node.js or Python, upload your project to the server root, set the entry file in the Startup tab, install dependencies, then press Start. The console shows the live process output.'
    },
    {
      id: 'kb-offline',
      title: 'Bot shows offline or keeps restarting',
      tags: ['offline', 'crash', 'restart', 'console'],
      body: 'Open the Console and read the last lines. Common causes: a missing token in .env, a missing package, an invalid entry file, or exceeding the plan memory limit. Fix the error, run Install dependencies, then Restart.'
    },
    {
      id: 'kb-token',
      title: 'Where to put the Discord token',
      tags: ['token', 'env', 'secrets', 'discord'],
      body: 'Put secrets in a .env file in the server root (for example DISCORD_TOKEN=...). Load it with dotenv in Node.js or python-dotenv in Python. Never commit the token to a public repository.'
    },
    {
      id: 'kb-deps',
      title: 'Installing dependencies and extra packages',
      tags: ['npm', 'pip', 'packages', 'install'],
      body: 'Node.js projects use package.json and npm install. Python projects use requirements.txt and pip install -r. You can add one-off packages in the Startup tab under Additional packages, then run Install dependencies.'
    },
    {
      id: 'kb-billing',
      title: 'Plans, credits and renewals',
      tags: ['billing', 'credits', 'plan', 'renewal'],
      body: 'Free servers renew every 4 days. Paid plans renew monthly and are paid with credits. Upgrades charge the price difference. Referrals earn credits. Billing disputes are reviewed by a human before any refund.'
    },
    {
      id: 'kb-limits',
      title: 'Memory and CPU limits',
      tags: ['limits', 'memory', 'cpu', 'oom'],
      body: 'Each plan has a RAM, disk and CPU allowance. The supervisor stops a process that exceeds its RAM limit. If a bot is killed for memory, reduce caching or upgrade the plan.'
    },
    {
      id: 'kb-backups',
      title: 'Backups and restores',
      tags: ['backup', 'restore', 'zip'],
      body: 'Create a backup from the Backups tab before large changes. Restoring replaces the current files with the snapshot. Plan limits control how many backup slots you have.'
    },
    {
      id: 'kb-files',
      title: 'Uploading and compressing files',
      tags: ['files', 'upload', 'zip', 'unzip'],
      body: 'Use the Files tab to upload a ZIP, then choose Decompress to unpack it in place. Compress turns a folder into a ZIP for download. Keep package.json or requirements.txt at the server root.'
    }
  ];

  const DEFAULT_SETTINGS = {
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
    apiKey: '',
    agentName: 'Hive Assist',
    autoTriage: true,
    autoDraft: true,
    kbContext: true
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const esc = (value = '') =>
    String(value).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const uid = () => 't_' + Math.random().toString(36).slice(2, 9) + Date.now().toString(36).slice(-4);
  const now = () => Date.now();
  const clamp = (n, a, b) => Math.max(a, Math.min(b, n));
  const mean = (list) => (list.length ? list.reduce((a, b) => a + b, 0) / list.length : 0);

  function rel(ts) {
    if (!ts) return '—';
    const diff = now() - ts;
    const mins = Math.round(diff / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hours = Math.round(mins / 60);
    if (hours < 24) return `${hours}h ago`;
    const days = Math.round(hours / 24);
    if (days < 7) return `${days}d ago`;
    return new Date(ts).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  function initials(name = '?') {
    return name
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((part) => part[0] || '')
      .join('')
      .toUpperCase() || '?';
  }

  function shortId(t) {
    return t.id.slice(-4).toUpperCase();
  }

  function readJSON(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  }

  function writeJSON(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      toast('Browser storage is full or blocked.', 'err');
    }
  }

  const state = {
    tickets: readJSON(KEYS.tickets, null),
    settings: { ...DEFAULT_SETTINGS, ...readJSON(KEYS.settings, {}) },
    log: readJSON(KEYS.log, []),
    q: '',
    status: 'all',
    priority: 'all',
    busy: null
  };

  if (!state.tickets) {
    state.tickets = seedTickets();
    writeJSON(KEYS.tickets, state.tickets);
  }

  if (!state.log.length) {
    state.log = seedLog(state.tickets);
    writeJSON(KEYS.log, state.log);
  }

  function persist() {
    writeJSON(KEYS.tickets, state.tickets);
  }

  function emitSupport(type, detail) {
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage({ source: 'bothive-support', type, detail }, location.origin);
      }
    } catch {}
  }

  function logAI(action, ticket, detail, provider) {
    state.log.unshift({
      at: now(),
      action,
      detail,
      provider,
      ticketId: ticket ? ticket.id : null,
      subject: ticket ? ticket.subject : ''
    });
    state.log = state.log.slice(0, 60);
    writeJSON(KEYS.log, state.log);
  }

  /* ------------------------------------------------------------------ AI */
  function aiReady() {
    const s = state.settings;
    if (!s.baseUrl) return false;
    return Boolean(s.apiKey) || /localhost|127\.0\.0\.1/.test(s.baseUrl);
  }

  async function aiChat(messages, temperature = 0.3) {
    const s = state.settings;
    if (!aiReady()) throw new Error('AI is not configured. Add a provider in AI settings.');
    const url = s.baseUrl.replace(/\/+$/, '') + '/chat/completions';
    const headers = { 'Content-Type': 'application/json' };
    if (s.apiKey) headers.Authorization = `Bearer ${s.apiKey}`;

    let res;
    try {
      res = await fetch(url, {
        method: 'POST',
        headers,
        body: JSON.stringify({ model: s.model, temperature, messages })
      });
    } catch {
      throw new Error('Could not reach the AI provider. Check the base URL, network and CORS settings.');
    }

    if (!res.ok) {
      const text = await res.text().catch(() => '');
      throw new Error(`AI provider returned ${res.status}. ${text.slice(0, 160)}`);
    }

    const data = await res.json();
    const content = data?.choices?.[0]?.message?.content;
    if (!content) throw new Error('The AI provider returned an empty response.');
    return content;
  }

  function extractJson(text) {
    const start = text.indexOf('{');
    const end = text.lastIndexOf('}');
    if (start < 0 || end <= start) throw new Error('The AI response did not contain JSON.');
    return JSON.parse(text.slice(start, end + 1));
  }

  function relevantKB(text) {
    if (!state.settings.kbContext) return '';
    const hay = text.toLowerCase();
    const scored = KB.map((article) => {
      let score = 0;
      article.tags.forEach((tag) => {
        if (hay.includes(tag)) score += 3;
      });
      if (hay.includes(article.title.toLowerCase().split(' ')[0])) score += 1;
      return { article, score };
    })
      .filter((row) => row.score > 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, 2);
    if (!scored.length) return '';
    return scored.map((row) => `- ${row.article.title}: ${row.article.body}`).join('\n');
  }

  function systemPrompt() {
    return [
      `You are ${state.settings.agentName}, the AI support agent for BotHive, a Discord bot hosting panel.`,
      'You help customers with servers, startups, files, dependencies, plans and billing.',
      'Be concise, friendly and practical. Never promise a refund; say a human will review billing disputes.',
      'Never ask for passwords, tokens or full card numbers.',
      'Return STRICT JSON only, with no markdown fences.'
    ].join(' ');
  }

  function ticketText(t) {
    return [t.subject, ...t.messages.filter((m) => m.role === 'customer').map((m) => m.body)].join('\n');
  }

  async function aiTriage(t) {
    const kb = relevantKB(ticketText(t));
    const prompt = [
      `Subject: ${t.subject}`,
      `Requester: ${t.name} <${t.email}>`,
      `Message:\n${ticketText(t)}`,
      kb ? `Relevant knowledge base:\n${kb}` : '',
      '',
      'Return JSON with exactly these keys:',
      'category: one of billing|technical|account|abuse|other',
      'priority: one of low|normal|high|urgent',
      'sentiment: one of positive|neutral|negative',
      'tags: array of 2-4 short lowercase tags',
      'summary: one sentence for the agent',
      'reply: a helpful customer-facing reply, max 120 words',
      'confidence: number between 0 and 1'
    ]
      .filter(Boolean)
      .join('\n');

    const raw = await aiChat(
      [
        { role: 'system', content: systemPrompt() },
        { role: 'user', content: prompt }
      ],
      0.2
    );
    return extractJson(raw);
  }

  function normalizeTriage(raw, fallback) {
    const category = CATS[raw.category] ? raw.category : fallback.category;
    const priority = PRIOS[raw.priority] ? raw.priority : fallback.priority;
    const sentiment = SENTIMENTS.includes(raw.sentiment) ? raw.sentiment : fallback.sentiment;
    const tags = Array.isArray(raw.tags)
      ? raw.tags.map((tag) => String(tag).toLowerCase().slice(0, 24)).slice(0, 4)
      : fallback.tags;
    return {
      category,
      priority,
      sentiment,
      tags,
      summary: String(raw.summary || fallback.summary).slice(0, 240),
      reply: String(raw.reply || fallback.reply || '').slice(0, 1200),
      confidence: clamp(Number(raw.confidence) || fallback.confidence, 0, 1)
    };
  }

  function localTriage(t) {
    const text = ticketText(t).toLowerCase();
    const scores = { billing: 0, technical: 0, account: 0, abuse: 0, other: 0 };
    const keywords = {
      billing: ['refund', 'charge', 'charged', 'payment', 'invoice', 'billing', 'price', 'plan', 'credit', 'subscription', 'receipt'],
      technical: ['error', 'crash', 'offline', 'down', 'not working', 'deploy', 'build', 'install', 'api', 'timeout', '500', 'npm', 'pip', 'console', 'restart', 'memory', 'oom'],
      account: ['login', 'log in', 'password', 'email', '2fa', 'verify', 'access', 'suspended', 'ban', 'account'],
      abuse: ['spam', 'scam', 'harass', 'abuse', 'report', 'threat']
    };

    const hits = [];
    Object.entries(keywords).forEach(([cat, words]) => {
      words.forEach((word) => {
        if (text.includes(word)) {
          scores[cat] += 2;
          hits.push(word);
        }
      });
    });

    let category = 'other';
    let best = 0;
    Object.entries(scores).forEach(([cat, score]) => {
      if (score > best) {
        best = score;
        category = cat;
      }
    });

    let priority = 'normal';
    if (/urgent|asap|outage|production|losing (customers|money)|completely down/.test(text)) priority = 'urgent';
    else if (/refund|charged twice|error|failed|broken|can't|cannot|unable|offline|not working/.test(text)) priority = 'high';
    else if (/feature|suggestion|question|when you can|no rush/.test(text)) priority = 'low';

    let sentiment = 'neutral';
    if (/angry|terrible|worst|unacceptable|frustrat|ridiculous|furious/.test(text)) sentiment = 'negative';
    else if (/thanks|thank you|great|love|appreciate/.test(text)) sentiment = 'positive';

    const tags = [...new Set(hits)].slice(0, 3);
    const summary = `${CATS[category]} request from ${t.name}: ${t.subject}`.slice(0, 200);

    return {
      category,
      priority,
      sentiment,
      tags,
      summary,
      reply: localReply(category, t),
      confidence: 0.55
    };
  }

  function localReply(category, t) {
    const first = t.name.split(' ')[0] || 'there';
    if (category === 'billing') {
      return `Hi ${first},\n\nThanks for flagging this. I have logged the billing issue and a teammate will review the charge before any adjustment is made. Could you reply with the invoice ID or the last four digits of the card so we can match it faster?\n\n— ${state.settings.agentName}`;
    }
    if (category === 'technical') {
      return `Hi ${first},\n\nSorry about the trouble. Please open the Console and send the last 20 lines of output. The most common causes are a missing package, a wrong entry file in the Startup tab, or an expired token in .env. Once we see the log we can fix it quickly.\n\n— ${state.settings.agentName}`;
    }
    if (category === 'account') {
      return `Hi ${first},\n\nI can help with access. Try the password reset link on the login page first. If the email does not arrive within a few minutes, reply here and confirm the account email so we can check it manually.\n\n— ${state.settings.agentName}`;
    }
    if (category === 'abuse') {
      return `Hi ${first},\n\nThanks for the report. I have forwarded it for review. Please include any usernames, server IDs or screenshots that help us investigate, and we will follow up.\n\n— ${state.settings.agentName}`;
    }
    return `Hi ${first},\n\nThanks for reaching out. I have logged your request and will follow up with the next step shortly. If you can share any extra detail, reply here and it will be added to the ticket.\n\n— ${state.settings.agentName}`;
  }

  function applyTriage(t, result, provider) {
    t.category = result.category;
    t.priority = result.priority;
    t.tags = result.tags;
    t.summary = result.summary;
    t.triage = { ...result, provider, at: now() };
    if (state.settings.autoDraft && result.reply) t.draft = result.reply;
    if (t.status !== 'resolved') {
      t.slaDue = t.createdAt + PRIOS[t.priority].sla * 3600 * 1000;
    }
    t.updatedAt = now();
    logAI('Triage', t, `${CATS[t.category]} · ${PRIOS[t.priority].label}`, provider);
    emitSupport('triage', `${CATS[t.category]} · ${PRIOS[t.priority].label} — ${t.subject}`);
    persist();
  }

  async function triageTicket(t) {
    setBusy('triage-' + t.id, true);
    render();
    const fallback = localTriage(t);
    let result = fallback;
    let provider = 'local';

    if (aiReady()) {
      try {
        result = normalizeTriage(await aiTriage(t), fallback);
        provider = 'ai';
      } catch (err) {
        toast(err.message, 'err');
      }
    }

    applyTriage(t, result, provider);
    setBusy(null);
    render();
    toast(provider === 'ai' ? 'AI triage complete.' : 'Triaged locally. Add an AI key for tailored replies.');
  }

  async function generateReply(t) {
    setBusy('reply-' + t.id, true);
    render();
    try {
      if (!aiReady()) {
        t.draft = localReply(t.category, t);
        toast('Local draft generated. Add an AI key for tailored replies.');
      } else {
        const kb = relevantKB(ticketText(t));
        const thread = t.messages.map((m) => `${m.role.toUpperCase()}: ${m.body}`).join('\n\n');
        const prompt = [
          `Ticket subject: ${t.subject}`,
          `Requester: ${t.name} <${t.email}>`,
          `Category: ${CATS[t.category]} · Priority: ${PRIOS[t.priority].label}`,
          kb ? `Knowledge base:\n${kb}` : '',
          `Conversation:\n${thread}`,
          '',
          `Write the next reply from ${state.settings.agentName}. Be concise, friendly and specific. Do not promise refunds. Plain text only.`
        ]
          .filter(Boolean)
          .join('\n');
        t.draft = (
          await aiChat([
            { role: 'system', content: systemPrompt() },
            { role: 'user', content: prompt }
          ])
        ).trim();
        logAI('Draft reply', t, 'Generated a reply', 'ai');
        toast('AI draft ready.');
      }
      t.updatedAt = now();
      persist();
    } catch (err) {
      toast(err.message, 'err');
    } finally {
      setBusy(null);
      render();
    }
  }

  async function summarizeTicket(t) {
    setBusy('summary-' + t.id, true);
    render();
    try {
      if (!aiReady()) {
        t.summary = localTriage(t).summary;
        toast('Local summary generated.');
      } else {
        const thread = t.messages.map((m) => `${m.role.toUpperCase()}: ${m.body}`).join('\n\n');
        t.summary = (
          await aiChat([
            { role: 'system', content: systemPrompt() },
            {
              role: 'user',
              content: `Summarize this support ticket for the agent in 2 short sentences. Include the customer goal and the next action.\n\nSubject: ${t.subject}\n${thread}`
            }
          ])
        ).trim();
        logAI('Summary', t, 'Summarized the thread', 'ai');
        toast('Summary updated.');
      }
      t.updatedAt = now();
      persist();
    } catch (err) {
      toast(err.message, 'err');
    } finally {
      setBusy(null);
      render();
    }
  }

  async function queueSummary() {
    const open = state.tickets.filter((t) => t.status !== 'resolved');
    if (!open.length) {
      toast('No open tickets to summarize.');
      return;
    }
    let text;
    if (!aiReady()) {
      const urgent = open.filter((t) => t.priority === 'urgent').length;
      const high = open.filter((t) => t.priority === 'high').length;
      text = `${open.length} open ticket${open.length === 1 ? '' : 's'}: ${urgent} urgent, ${high} high priority. Oldest: "${open[open.length - 1].subject}" (${rel(open[open.length - 1].createdAt)}). Add an AI key for a written briefing.`;
    } else {
      const list = open
        .slice(0, 12)
        .map((t) => `- [${PRIOS[t.priority].label}/${CATS[t.category]}] ${t.subject} — ${t.summary || 'no summary'}`)
        .join('\n');
      try {
        text = (
          await aiChat([
            { role: 'system', content: systemPrompt() },
            {
              role: 'user',
              content: `Brief the support agent on this queue in under 120 words. Group by theme, call out anything urgent, and end with the top 3 actions.\n\n${list}`
            }
          ])
        ).trim();
        logAI('Queue summary', null, `${open.length} open tickets`, 'ai');
        writeJSON(KEYS.log, state.log);
      } catch (err) {
        toast(err.message, 'err');
        return;
      }
    }
    showModal('AI queue summary', `<p style="white-space:pre-wrap;color:var(--text)">${esc(text)}</p>`);
  }

  async function triageAll() {
    const open = state.tickets.filter((t) => t.status !== 'resolved');
    if (!open.length) {
      toast('No open tickets.');
      return;
    }
    setBusy('triage-all', true);
    render();
    let done = 0;
    for (const t of open) {
      const fallback = localTriage(t);
      let result = fallback;
      let provider = 'local';
      if (aiReady()) {
        try {
          result = normalizeTriage(await aiTriage(t), fallback);
          provider = 'ai';
        } catch (err) {
          toast(err.message, 'err');
        }
      }
      applyTriage(t, result, provider);
      done += 1;
    }
    setBusy(null);
    render();
    toast(`Triaged ${done} ticket${done === 1 ? '' : 's'}.`);
  }

  function setBusy(key, on) {
    state.busy = on ? key : null;
  }

  function busy(key) {
    return state.busy === key;
  }

  /* --------------------------------------------------------------- seeding */
  function seedLog(tickets) {
    return tickets
      .filter((t) => t.triage)
      .map((t) => ({
        at: t.triage.at,
        action: 'Triage',
        detail: `${CATS[t.category]} · ${PRIOS[t.priority].label}`,
        provider: t.triage.provider,
        ticketId: t.id,
        subject: t.subject
      }));
  }

  function seedTickets() {
    const t = now();
    return [
      {
        id: 't_demo0001',
        subject: 'Bot went offline after I restarted the server',
        name: 'Maya Chen',
        email: 'maya@example.com',
        category: 'technical',
        priority: 'urgent',
        status: 'open',
        createdAt: t - 52 * 60000,
        updatedAt: t - 12 * 60000,
        slaDue: t + 8 * 60000,
        tags: ['offline', 'console'],
        summary: 'Technical request from Maya Chen: bot offline after restart. Needs console output.',
        messages: [
          {
            role: 'customer',
            name: 'Maya Chen',
            body: 'My bot was online, I pressed restart, and now the status says stopped. The console only shows "Error: Cannot find module discord.js". Can you help?',
            at: t - 52 * 60000
          },
          {
            role: 'ai',
            name: 'Hive Assist',
            body: 'Hi Maya, that error means the dependencies were not installed in the server root. Open the Startup tab, confirm index.js is the entry file, then run Install dependencies and start the server again. If it still fails, send the last 20 console lines.',
            at: t - 50 * 60000
          }
        ],
        triage: {
          category: 'technical',
          priority: 'urgent',
          sentiment: 'negative',
          tags: ['offline', 'console'],
          summary: 'Technical request from Maya Chen: bot offline after restart. Needs console output.',
          reply: '',
          confidence: 0.88,
          provider: 'ai',
          at: t - 50 * 60000
        }
      },
      {
        id: 't_demo0002',
        subject: 'Charged twice for the Pro plan',
        name: 'Liam O’Connor',
        email: 'liam@example.com',
        category: 'billing',
        priority: 'high',
        status: 'pending',
        createdAt: t - 5 * 3600000,
        updatedAt: t - 3 * 3600000,
        slaDue: t - 3600000,
        tags: ['refund', 'pro'],
        summary: 'Billing dispute: duplicate Pro charge. A human must confirm before any refund.',
        messages: [
          {
            role: 'customer',
            name: 'Liam O’Connor',
            body: 'I upgraded to Pro yesterday and my card shows two charges of 12 credits. I only wanted one. Please refund the duplicate.',
            at: t - 5 * 3600000
          },
          {
            role: 'agent',
            name: 'Hive Assist',
            body: 'Hi Liam, thanks for flagging this. I have logged the duplicate charge for review and a teammate will confirm the adjustment within one business day. Could you share the invoice ID or the last four digits of the card?',
            at: t - 3 * 3600000
          }
        ],
        triage: {
          category: 'billing',
          priority: 'high',
          sentiment: 'negative',
          tags: ['refund', 'pro'],
          summary: 'Billing dispute: duplicate Pro charge. A human must confirm before any refund.',
          reply: '',
          confidence: 0.93,
          provider: 'ai',
          at: t - 4.8 * 3600000
        }
      },
      {
        id: 't_demo0003',
        subject: 'Cannot log in after changing my email',
        name: 'Sofia Reyes',
        email: 'sofia@example.com',
        category: 'account',
        priority: 'normal',
        status: 'open',
        createdAt: t - 26 * 3600000,
        updatedAt: t - 26 * 3600000,
        slaDue: t + 22 * 3600000,
        tags: ['login', 'email'],
        summary: 'Account access issue after email change; password reset suggested.',
        messages: [
          {
            role: 'customer',
            name: 'Sofia Reyes',
            body: 'I changed my email this morning and now the dashboard says invalid credentials. I never got a reset link.',
            at: t - 26 * 3600000
          }
        ],
        triage: {
          category: 'account',
          priority: 'normal',
          sentiment: 'neutral',
          tags: ['login', 'email'],
          summary: 'Account access issue after email change; password reset suggested.',
          reply: '',
          confidence: 0.81,
          provider: 'ai',
          at: t - 25.9 * 3600000
        }
      },
      {
        id: 't_demo0004',
        subject: 'Feature request: scheduled restarts',
        name: 'Noah Patel',
        email: 'noah@example.com',
        category: 'other',
        priority: 'low',
        status: 'resolved',
        createdAt: t - 6 * 86400000,
        updatedAt: t - 5 * 86400000,
        slaDue: null,
        tags: ['feature', 'scheduler'],
        summary: 'Feature request for scheduled restarts; logged for the roadmap.',
        messages: [
          {
            role: 'customer',
            name: 'Noah Patel',
            body: 'Could you add a daily scheduled restart option? My bot leaks memory slowly and a nightly restart would help.',
            at: t - 6 * 86400000
          },
          {
            role: 'agent',
            name: 'Hive Assist',
            body: 'Thanks Noah, that is a good suggestion. I have logged it for the roadmap. For now, a daily restart can be triggered from the Console or by lowering your cache size.',
            at: t - 5.8 * 86400000
          }
        ],
        triage: {
          category: 'other',
          priority: 'low',
          sentiment: 'positive',
          tags: ['feature', 'scheduler'],
          summary: 'Feature request for scheduled restarts; logged for the roadmap.',
          reply: '',
          confidence: 0.76,
          provider: 'ai',
          at: t - 5.9 * 86400000
        }
      }
    ];
  }

  /* -------------------------------------------------------------- rendering */
  function parseRoute() {
    const raw = location.hash.replace(/^#\/?/, '');
    const [head, id] = raw.split('/');
    if (head === 'new') return { name: 'new' };
    if (head === 'kb') return { name: 'kb' };
    if (head === 'settings') return { name: 'settings' };
    if (head === 't' && id) return { name: 'ticket', id };
    return { name: 'inbox' };
  }

  function openCount() {
    return state.tickets.filter((t) => t.status !== 'resolved').length;
  }

  function filteredTickets() {
    const q = state.q.trim().toLowerCase();
    return state.tickets
      .filter((t) => state.status === 'all' || t.status === state.status)
      .filter((t) => state.priority === 'all' || t.priority === state.priority)
      .filter((t) => {
        if (!q) return true;
        return [t.subject, t.name, t.email, t.category, ...(t.tags || []), ...t.messages.map((m) => m.body)]
          .join(' ')
          .toLowerCase()
          .includes(q);
      })
      .sort((a, b) => b.updatedAt - a.updatedAt);
  }

  function statusBadge(status) {
    return `<span class="badge badge-${status}"><span class="dot"></span>${STATUSES[status]}</span>`;
  }

  function priorityBadge(priority) {
    return `<span class="badge badge-${priority}"><span class="dot"></span>${PRIOS[priority].label}</span>`;
  }

  function dueLabel(t) {
    if (t.status === 'resolved') return '—';
    if (!t.slaDue) return '—';
    const diff = t.slaDue - now();
    const hours = Math.round(Math.abs(diff) / 3600000);
    if (diff < 0) return `<span class="sla overdue">Overdue ${hours || 1}h</span>`;
    if (diff < 3600000) return `<span class="sla">${Math.max(1, Math.round(diff / 60000))}m left</span>`;
    return `<span class="sla">${hours}h left</span>`;
  }

  function statsHTML() {
    const open = state.tickets.filter((t) => t.status !== 'resolved');
    const urgent = open.filter((t) => t.priority === 'urgent').length;
    const resolved = state.tickets.filter((t) => t.status === 'resolved').length;
    const responded = state.tickets
      .map((t) => {
        const first = t.messages.find((m) => m.role !== 'customer');
        return first ? (first.at - t.createdAt) / 3600000 : null;
      })
      .filter((v) => v !== null);
    const avg = responded.length ? mean(responded) : 0;
    const aiCount = state.tickets.filter((t) => t.triage && t.triage.provider === 'ai').length;

    return `
      <div class="stats">
        <div class="stat">
          <div class="stat-label">Open</div>
          <div class="stat-value">${open.length}</div>
          <div class="stat-sub">${state.tickets.length} total tickets</div>
        </div>
        <div class="stat urgent">
          <div class="stat-label">Urgent</div>
          <div class="stat-value">${urgent}</div>
          <div class="stat-sub">${open.filter((t) => t.priority === 'high').length} high priority</div>
        </div>
        <div class="stat good">
          <div class="stat-label">Resolved</div>
          <div class="stat-value">${resolved}</div>
          <div class="stat-sub">all time</div>
        </div>
        <div class="stat">
          <div class="stat-label">First response</div>
          <div class="stat-value">${avg ? avg.toFixed(1) + 'h' : '—'}</div>
          <div class="stat-sub">${aiCount}/${state.tickets.length} triaged by AI</div>
        </div>
      </div>`;
  }

  function tableHTML(list) {
    const rows = list
      .map((t) => {
        const triage = t.triage
          ? `<span class="badge badge-${t.triage.provider === 'ai' ? 'ai' : 'local'}">${t.triage.provider === 'ai' ? 'AI' : 'Local'}</span>`
          : '';
        return `
        <tr class="ticket-row" data-id="${t.id}">
          <td>
            <div class="ticket-subject">${esc(t.subject)}
              <small>#${shortId(t)} · ${t.messages.length} message${t.messages.length === 1 ? '' : 's'} ${triage}</small>
            </div>
          </td>
          <td>
            <div class="ticket-person">
              <span class="avatar">${esc(initials(t.name))}</span>
              <div class="who"><strong>${esc(t.name)}</strong><small>${esc(t.email)}</small></div>
            </div>
          </td>
          <td class="hide-sm"><span class="badge badge-cat">${CATS[t.category]}</span></td>
          <td>${priorityBadge(t.priority)}</td>
          <td>${statusBadge(t.status)}</td>
          <td class="hide-sm">${dueLabel(t)}</td>
          <td class="ticket-time">${rel(t.updatedAt)}</td>
        </tr>`;
      })
      .join('');
    return `
      <div style="overflow-x:auto">
        <table class="ticket-table">
          <thead><tr><th>Ticket</th><th>Requester</th><th class="hide-sm">Category</th><th>Priority</th><th>Status</th><th class="hide-sm">SLA</th><th>Updated</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
  }

  function emptyHTML() {
    return `
      <div class="empty">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 5h16v14H4z"/><path d="M4 7l8 6 8-6"/></svg>
        <h3>No tickets match</h3>
        <p>Clear the filters or open a new ticket to see AI triage in action.</p>
        <a class="btn btn-primary" href="#/new">New ticket</a>
      </div>`;
  }

  function aiActivityHTML() {
    const items = state.log.slice(0, 6);
    return `
      <div class="card mt-16">
        <div class="card-head">
          <h3>AI activity</h3>
          <span class="spacer"></span>
          <span class="badge badge-${aiReady() ? 'ai' : 'local'}">${aiReady() ? 'AI online' : 'Local triage'}</span>
        </div>
        ${
          items.length
            ? `<div class="ai-log">${items
                .map(
                  (item) => `<div class="ai-log-item"><span class="t">${rel(item.at)}</span><span><strong>${esc(item.action)}</strong> · ${esc(item.detail)}${item.subject ? ` · <a href="#/t/${item.ticketId}">${esc(item.subject)}</a>` : ''}</span></div>`
                )
                .join('')}</div>`
            : '<p class="muted small mb-0">Triage a ticket to see the agent activity here.</p>'
        }
      </div>`;
  }

  function viewInbox() {
    const list = filteredTickets();
    return `
      <div class="page-head">
        <div>
          <h1>Inbox</h1>
          <p>Every ticket is triaged, summarized and drafted by ${esc(state.settings.agentName)}. Review before sending.</p>
        </div>
        <div class="spacer"></div>
        <button class="btn" data-action="queue-summary">Queue summary</button>
        <button class="btn" data-action="triage-all" ${busy('triage-all') ? 'disabled' : ''}>${busy('triage-all') ? 'Triaging…' : 'Triage open'}</button>
        <a class="btn btn-primary" href="#/new">New ticket</a>
      </div>
      ${statsHTML()}
      <div class="card">
        <div class="toolbar">
          <select class="select" id="filter-status">
            <option value="all" ${state.status === 'all' ? 'selected' : ''}>All statuses</option>
            ${Object.entries(STATUSES).map(([key, label]) => `<option value="${key}" ${state.status === key ? 'selected' : ''}>${label}</option>`).join('')}
          </select>
          <select class="select" id="filter-priority">
            <option value="all" ${state.priority === 'all' ? 'selected' : ''}>All priorities</option>
            ${Object.entries(PRIOS).map(([key, p]) => `<option value="${key}" ${state.priority === key ? 'selected' : ''}>${p.label}</option>`).join('')}
          </select>
          <span class="spacer"></span>
          <span class="muted small">${list.length} shown</span>
        </div>
        ${list.length ? tableHTML(list) : emptyHTML()}
      </div>
      ${aiActivityHTML()}`;
  }

  function messageHTML(m, t) {
    const role = m.role === 'customer' ? 'customer' : m.role === 'ai' ? 'ai' : 'agent';
    const roleLabel = role === 'customer' ? 'Customer' : role === 'ai' ? 'AI agent' : 'Agent';
    return `
      <div class="message ${role}">
        <span class="avatar">${esc(initials(m.name || (role === 'customer' ? t.name : state.settings.agentName)))}</span>
        <div class="bubble">
          <div class="msg-head">
            <strong>${esc(m.name || (role === 'customer' ? t.name : state.settings.agentName))}</strong>
            <span class="msg-role">${roleLabel}</span>
            <span class="when">${rel(m.at)}</span>
          </div>
          <div class="body">${esc(m.body)}</div>
        </div>
      </div>`;
  }

  function aiPanel(t) {
    const triage = t.triage;
    const provider = triage ? triage.provider : null;
    return `
      <div class="card ai-panel mb-16">
        <div class="card-head">
          <h3><svg class="ai-spark" viewBox="0 0 24 24" fill="currentColor" width="16" height="16"><path d="M12 2l1.8 5.4L19 9l-5.2 1.6L12 16l-1.8-5.4L5 9l5.2-1.6z"/><path d="M19 14l.9 2.6L22 17.5l-2.1.9L19 21l-.9-2.6L16 17.5l2.1-.9z"/></svg> AI triage</h3>
          <span class="spacer"></span>
          <span class="badge badge-${provider === 'ai' ? 'ai' : 'local'}">${provider === 'ai' ? 'AI' : 'Local'}</span>
        </div>
        <div class="triage-chips">
          <span class="badge badge-cat">${CATS[t.category]}</span>
          ${priorityBadge(t.priority)}
          <span class="badge">${triage ? esc(triage.sentiment) : 'neutral'}</span>
          ${(t.tags || []).map((tag) => `<span class="tag">${esc(tag)}</span>`).join('')}
        </div>
        <p class="small muted">${esc(t.summary || 'No summary yet. Run triage to classify this ticket.')}</p>
        <div class="confidence">${triage ? `Confidence ${Math.round((triage.confidence || 0) * 100)}% · ${rel(triage.at)}` : 'Not triaged yet'}</div>
        <div class="mt-16 ai-actions">
          <button class="btn btn-sm" data-action="retriage" data-id="${t.id}" ${busy('triage-' + t.id) ? 'disabled' : ''}>${busy('triage-' + t.id) ? 'Thinking…' : 'Re-triage'}</button>
          <button class="btn btn-sm" data-action="generate-reply" data-id="${t.id}" ${busy('reply-' + t.id) ? 'disabled' : ''}>${busy('reply-' + t.id) ? 'Drafting…' : t.draft ? 'Regenerate draft' : 'Generate reply'}</button>
          <button class="btn btn-sm" data-action="summarize" data-id="${t.id}" ${busy('summary-' + t.id) ? 'disabled' : ''}>Summarize</button>
        </div>
        ${
          t.draft
            ? `<div class="draft mt-16">${esc(t.draft)}</div>
               <div class="ai-actions"><button class="btn btn-sm" data-action="use-draft" data-id="${t.id}">Use draft</button></div>`
            : ''
        }
      </div>`;
  }

  function metaPanel(t) {
    return `
      <div class="card">
        <div class="card-head"><h3>Details</h3></div>
        <div class="meta-list">
          <div class="meta-row"><span class="k">Requester</span><span class="v">${esc(t.name)}</span></div>
          <div class="meta-row"><span class="k">Email</span><span class="v mono small">${esc(t.email)}</span></div>
          <div class="meta-row"><span class="k">Created</span><span class="v">${new Date(t.createdAt).toLocaleString()}</span></div>
          <div class="meta-row"><span class="k">Updated</span><span class="v">${rel(t.updatedAt)}</span></div>
          <div class="meta-row"><span class="k">SLA</span><span class="v">${dueLabel(t)}</span></div>
          <div class="meta-row"><span class="k">Messages</span><span class="v">${t.messages.length}</span></div>
          <div class="meta-row"><span class="k">Tags</span><span class="v">${(t.tags || []).length ? t.tags.map((tag) => `<span class="tag">${esc(tag)}</span>`).join('') : '—'}</span></div>
        </div>
      </div>`;
  }

  function viewTicket(id) {
    const t = state.tickets.find((ticket) => ticket.id === id);
    if (!t) {
      return `<div class="empty"><h3>Ticket not found</h3><p>It may have been deleted.</p><a class="btn btn-primary" href="#/">Back to inbox</a></div>`;
    }
    return `
      <a class="back" href="#/"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg> Back to inbox</a>
      <div class="page-head">
        <div>
          <h1>${esc(t.subject)}</h1>
          <p>#${shortId(t)} · opened ${rel(t.createdAt)} by ${esc(t.name)}</p>
        </div>
        <div class="spacer"></div>
        ${statusBadge(t.status)}
        ${priorityBadge(t.priority)}
      </div>
      <div class="detail-grid">
        <div>
          <div class="card">
            <div class="thread">${t.messages.map((m) => messageHTML(m, t)).join('')}</div>
            <form id="reply-form" data-id="${t.id}" class="composer">
              <div class="field">
                <label for="reply-body">Reply as ${esc(state.settings.agentName)}</label>
                <textarea class="textarea" id="reply-body" name="body" placeholder="Write a reply…" required>${esc(t.draft || '')}</textarea>
              </div>
              <div class="row">
                <button class="btn btn-primary" type="submit">Send reply</button>
                <button class="btn" type="button" data-action="generate-reply" data-id="${t.id}" ${busy('reply-' + t.id) ? 'disabled' : ''}>${busy('reply-' + t.id) ? 'Drafting…' : 'Draft with AI'}</button>
                <span class="spacer"></span>
                <select class="select" data-action="status-select" data-id="${t.id}">
                  ${Object.entries(STATUSES).map(([key, label]) => `<option value="${key}" ${t.status === key ? 'selected' : ''}>${label}</option>`).join('')}
                </select>
                <button class="btn btn-danger btn-sm" type="button" data-action="delete-ticket" data-id="${t.id}">Delete</button>
              </div>
            </form>
          </div>
        </div>
        <aside>
          ${aiPanel(t)}
          ${metaPanel(t)}
        </aside>
      </div>`;
  }

  function viewNew() {
    return `
      <a class="back" href="#/"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg> Back to inbox</a>
      <div class="page-head">
        <div><h1>New ticket</h1><p>Create a ticket and ${esc(state.settings.agentName)} will triage it, set the priority and prepare a reply.</p></div>
      </div>
      <div class="new-grid">
        <div class="card">
          <form id="new-ticket-form">
            <div class="form-row">
              <div class="field"><label for="nt-name">Your name</label><input class="input" id="nt-name" name="name" required maxlength="80" placeholder="Alex Rivera"></div>
              <div class="field"><label for="nt-email">Email</label><input class="input" id="nt-email" name="email" type="email" required maxlength="120" placeholder="alex@example.com"></div>
            </div>
            <div class="field"><label for="nt-subject">Subject</label><input class="input" id="nt-subject" name="subject" required maxlength="120" placeholder="Short summary of the issue"></div>
            <div class="field">
              <label for="nt-category">Category</label>
              <select class="select" id="nt-category" name="category" style="width:100%">
                <option value="auto">Let AI decide</option>
                ${Object.entries(CATS).map(([key, label]) => `<option value="${key}">${label}</option>`).join('')}
              </select>
            </div>
            <div class="field"><label for="nt-body">Message</label><textarea class="textarea" id="nt-body" name="body" required placeholder="What happened, what you expected, and any error output…"></textarea></div>
            <button class="btn btn-primary" type="submit">Create ticket</button>
          </form>
        </div>
        <div>
          <div class="card mb-16">
            <div class="card-head"><h3>What happens next</h3></div>
            <ul class="tip-list">
              <li>The ticket is classified into billing, technical, account or abuse.</li>
              <li>Priority and an SLA deadline are set automatically.</li>
              <li>A reply draft is prepared for the agent to review.</li>
              <li>Nothing is sent to the customer until you press Send.</li>
            </ul>
          </div>
          <div class="card">
            <div class="card-head"><h3>Agent mode</h3></div>
            <p class="small muted mb-0">${aiReady() ? `Connected to <span class="mono">${esc(state.settings.model)}</span>. Triage and drafts use your AI provider.` : 'No AI provider connected yet. The desk falls back to local keyword triage and template replies. Add a key in AI settings for tailored answers.'}</p>
          </div>
        </div>
      </div>`;
  }

  function viewKB() {
    const q = state.q.trim().toLowerCase();
    const list = KB.filter((article) => {
      if (!q) return true;
      return (article.title + ' ' + article.tags.join(' ') + ' ' + article.body).toLowerCase().includes(q);
    });
    return `
      <div class="page-head">
        <div><h1>Knowledge base</h1><p>Articles are injected into AI prompts when they match a ticket. Keep answers consistent.</p></div>
        <div class="spacer"></div>
        <span class="chip">${KB.length} articles</span>
      </div>
      <div class="kb-grid">
        ${list
          .map(
            (article) => `
          <div class="card kb-card">
            <h3>${esc(article.title)}</h3>
            <p>${esc(article.body)}</p>
            <div class="tags">${article.tags.map((tag) => `<span class="tag">${esc(tag)}</span>`).join('')}</div>
          </div>`
          )
          .join('')}
      </div>`;
  }

  function viewSettings() {
    const s = state.settings;
    return `
      <div class="page-head">
        <div><h1>AI settings</h1><p>Connect an OpenAI-compatible provider. Without one, the desk uses local triage and template replies.</p></div>
        <div class="spacer"></div>
        <span class="chip ${aiReady() ? 'on' : 'local'}">${aiReady() ? 'Provider connected' : 'Local mode'}</span>
      </div>
      <div class="settings-grid">
        <div class="card">
          <form id="settings-form">
            <div class="form-row">
              <div class="field"><label for="st-base">Base URL</label><input class="input mono" id="st-base" name="baseUrl" value="${esc(s.baseUrl)}" placeholder="https://api.openai.com/v1"><span class="hint">Any OpenAI-compatible endpoint, e.g. OpenRouter, Groq or Ollama.</span></div>
              <div class="field"><label for="st-model">Model</label><input class="input mono" id="st-model" name="model" value="${esc(s.model)}" placeholder="gpt-4o-mini"></div>
            </div>
            <div class="field"><label for="st-key">API key</label><input class="input mono" id="st-key" name="apiKey" type="password" value="${esc(s.apiKey)}" placeholder="sk-…" autocomplete="off"><span class="hint">Stored only in this browser's localStorage. Leave empty for a local Ollama server.</span></div>
            <div class="field"><label for="st-agent">Agent name</label><input class="input" id="st-agent" name="agentName" value="${esc(s.agentName)}" maxlength="40"></div>
            <label class="checkbox mb-0" style="margin-bottom:10px"><input type="checkbox" name="autoTriage" ${s.autoTriage ? 'checked' : ''}> Triage new tickets automatically</label>
            <label class="checkbox mb-0" style="margin-bottom:10px"><input type="checkbox" name="autoDraft" ${s.autoDraft ? 'checked' : ''}> Prepare a reply draft after triage</label>
            <label class="checkbox" style="margin-bottom:16px"><input type="checkbox" name="kbContext" ${s.kbContext ? 'checked' : ''}> Include matching knowledge base articles in AI prompts</label>
            <div class="flex" style="display:flex;gap:10px;flex-wrap:wrap">
              <button class="btn btn-primary" type="submit">Save settings</button>
              <button class="btn" type="button" data-action="test-ai">Test connection</button>
            </div>
            <div class="provider-state" id="provider-state">
              <span class="pulse ${aiReady() ? 'online' : ''}"></span>
              ${aiReady() ? `Ready to call ${esc(s.model)}` : 'Local mode — add a key or point the base URL at localhost'}
            </div>
          </form>
        </div>
        <div>
          <div class="warn mb-16">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L2.5 18a2 2 0 0 0 1.7 3h15.6a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>
            <div>This is a static GitHub Pages app. The key is saved in your browser only, but any script on this page could read it. Use a limited key and revoke it when done. For production, put the provider behind your own server.</div>
          </div>
          <div class="card mb-16">
            <div class="card-head"><h3>Data</h3></div>
            <p class="small muted">Tickets and settings live in this browser. Export before clearing site data.</p>
            <div style="display:flex;flex-direction:column;gap:8px">
              <button class="btn btn-block" data-action="export">Export tickets (JSON)</button>
              <button class="btn btn-block" data-action="import">Import tickets</button>
              <button class="btn btn-block btn-danger" data-action="reset-demo">Reset demo data</button>
            </div>
            <input type="file" id="import-file" accept="application/json" class="hidden">
          </div>
          <div class="card">
            <div class="card-head"><h3>How it works</h3></div>
            <ul class="tip-list">
              <li>Triage asks the model for strict JSON: category, priority, sentiment, tags, summary, reply.</li>
              <li>Replies are drafts. A human presses Send.</li>
              <li>Billing disputes are routed to a human before any refund.</li>
              <li>Local mode uses keyword rules and templates, so the demo works offline.</li>
            </ul>
          </div>
        </div>
      </div>`;
  }

  /* ----------------------------------------------------------------- router */
  function render() {
    const route = parseRoute();
    let html = '';
    if (route.name === 'new') html = viewNew();
    else if (route.name === 'kb') html = viewKB();
    else if (route.name === 'settings') html = viewSettings();
    else if (route.name === 'ticket') html = viewTicket(route.id);
    else html = viewInbox();

    $('#view').innerHTML = html;

    const navKey = route.name === 'ticket' ? 'inbox' : route.name;
    $$('.nav a').forEach((link) => link.classList.toggle('active', link.dataset.nav === navKey));

    $('#nav-open-count').textContent = String(openCount());

    const ready = aiReady();
    const chip = $('#ai-chip');
    chip.textContent = ready ? 'AI online' : 'Local triage';
    chip.className = 'chip ' + (ready ? 'on' : 'local');
    $('#agent-name').textContent = state.settings.agentName;
    $('#agent-mode').textContent = ready ? `AI · ${state.settings.model}` : 'Local triage';
    $('#agent-pulse').className = 'pulse' + (ready ? ' online' : '');

    document.title =
      route.name === 'ticket'
        ? `${state.tickets.find((t) => t.id === route.id)?.subject || 'Ticket'} — BotHive Support`
        : route.name === 'new'
        ? 'New ticket — BotHive Support'
        : route.name === 'settings'
        ? 'AI settings — BotHive Support'
        : route.name === 'kb'
        ? 'Knowledge base — BotHive Support'
        : 'BotHive Support — AI ticket desk';

    window.scrollTo({ top: 0, behavior: 'instant' });
  }

  /* ---------------------------------------------------------------- actions */
  function onClick(event) {
    const row = event.target.closest('.ticket-row');
    if (row) {
      location.hash = '#/t/' + row.dataset.id;
      return;
    }

    const trigger = event.target.closest('[data-action]');
    if (!trigger) return;
    const action = trigger.dataset.action;
    const id = trigger.dataset.id;
    const ticket = id ? state.tickets.find((t) => t.id === id) : null;

    if (action === 'close-modal' && trigger.classList.contains('modal-backdrop') && event.target !== trigger) {
      return;
    }

    if (action === 'toggle-menu') {
      $('#app').classList.toggle('menu-open');
    } else if (action === 'triage-all') {
      triageAll();
    } else if (action === 'queue-summary') {
      queueSummary();
    } else if (action === 'retriage' && ticket) {
      triageTicket(ticket);
    } else if (action === 'generate-reply' && ticket) {
      generateReply(ticket);
    } else if (action === 'summarize' && ticket) {
      summarizeTicket(ticket);
    } else if (action === 'use-draft' && ticket) {
      const textarea = $('#reply-body');
      if (textarea) {
        textarea.value = ticket.draft || '';
        textarea.focus();
        toast('Draft loaded into the reply box.');
      }
    } else if (action === 'delete-ticket' && ticket) {
      showModal(
        'Delete ticket',
        `<p>Delete “${esc(ticket.subject)}”? This cannot be undone.</p>`,
        `<button class="btn" data-action="close-modal">Cancel</button><button class="btn btn-danger" data-action="confirm-delete" data-id="${ticket.id}">Delete</button>`
      );
    } else if (action === 'confirm-delete' && ticket) {
      state.tickets = state.tickets.filter((t) => t.id !== ticket.id);
      persist();
      closeModal();
      location.hash = '#/';
      render();
      toast('Ticket deleted.');
      emitSupport('delete', `deleted — ${ticket.subject}`);
    } else if (action === 'test-ai') {
      testAI(trigger);
    } else if (action === 'export') {
      exportTickets();
    } else if (action === 'import') {
      $('#import-file')?.click();
    } else if (action === 'reset-demo') {
      showModal(
        'Reset demo data',
        '<p>Replace all tickets with the demo set? Settings are kept.</p>',
        '<button class="btn" data-action="close-modal">Cancel</button><button class="btn btn-danger" data-action="confirm-reset">Reset</button>'
      );
    } else if (action === 'confirm-reset') {
      state.tickets = seedTickets();
      state.log = seedLog(state.tickets);
      persist();
      writeJSON(KEYS.log, state.log);
      closeModal();
      location.hash = '#/';
      render();
      toast('Demo data restored.');
      emitSupport('reset', 'demo data restored');
    } else if (action === 'close-modal') {
      closeModal();
    }

    if (trigger.closest('.nav')) $('#app').classList.remove('menu-open');
  }

  function onSubmit(event) {
    if (event.target.id === 'new-ticket-form') {
      event.preventDefault();
      const form = new FormData(event.target);
      const name = String(form.get('name') || '').trim();
      const email = String(form.get('email') || '').trim();
      const subject = String(form.get('subject') || '').trim();
      const body = String(form.get('body') || '').trim();
      const category = String(form.get('category') || 'auto');
      if (!name || !email || !subject || !body) return;

      const ticket = {
        id: uid(),
        subject,
        name,
        email,
        category: category === 'auto' ? 'other' : category,
        priority: 'normal',
        status: 'open',
        createdAt: now(),
        updatedAt: now(),
        slaDue: now() + PRIOS.normal.sla * 3600 * 1000,
        tags: [],
        summary: '',
        messages: [{ role: 'customer', name, body, at: now() }],
        triage: null
      };
      state.tickets.unshift(ticket);
      persist();
      location.hash = '#/t/' + ticket.id;
      render();
      toast('Ticket created.');
      emitSupport('ticket', `new ticket — ${subject}`);
      if (state.settings.autoTriage) triageTicket(ticket);
    }

    if (event.target.id === 'reply-form') {
      event.preventDefault();
      const id = event.target.dataset.id;
      const ticket = state.tickets.find((t) => t.id === id);
      const textarea = event.target.querySelector('textarea[name="body"]');
      const body = textarea.value.trim();
      if (!ticket || !body) return;
      ticket.messages.push({ role: 'agent', name: state.settings.agentName, body, at: now() });
      ticket.draft = '';
      ticket.status = ticket.status === 'open' ? 'pending' : ticket.status;
      ticket.updatedAt = now();
      persist();
      render();
      toast('Reply sent.');
      emitSupport('reply', `reply sent — ${ticket.subject}`);
    }

    if (event.target.id === 'settings-form') {
      event.preventDefault();
      const form = new FormData(event.target);
      state.settings = {
        baseUrl: String(form.get('baseUrl') || '').trim(),
        model: String(form.get('model') || '').trim(),
        apiKey: String(form.get('apiKey') || '').trim(),
        agentName: String(form.get('agentName') || 'Hive Assist').trim() || 'Hive Assist',
        autoTriage: form.get('autoTriage') === 'on',
        autoDraft: form.get('autoDraft') === 'on',
        kbContext: form.get('kbContext') === 'on'
      };
      writeJSON(KEYS.settings, state.settings);
      render();
      toast('Settings saved.');
      emitSupport('settings', 'AI settings saved');
    }
  }

  function onChange(event) {
    if (event.target.id === 'filter-status') {
      state.status = event.target.value;
      render();
    } else if (event.target.id === 'filter-priority') {
      state.priority = event.target.value;
      render();
    } else if (event.target.dataset.action === 'status-select') {
      const ticket = state.tickets.find((t) => t.id === event.target.dataset.id);
      if (!ticket) return;
      ticket.status = event.target.value;
      ticket.updatedAt = now();
      ticket.slaDue = ticket.status === 'resolved' ? null : ticket.createdAt + PRIOS[ticket.priority].sla * 3600 * 1000;
      persist();
      render();
      toast(`Status set to ${STATUSES[ticket.status]}.`);
      emitSupport('status', `${ticket.subject} → ${STATUSES[ticket.status]}`);
    } else if (event.target.id === 'import-file') {
      importTickets(event.target.files[0]);
    }
  }

  let searchTimer = null;
  function onInput(event) {
    if (event.target.id === 'search') {
      state.q = event.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        if (parseRoute().name !== 'inbox') {
          location.hash = '#/';
        } else {
          render();
        }
      }, 120);
    }
  }

  /* ------------------------------------------------------------- data tools */
  async function testAI(button) {
    const previous = button.textContent;
    button.disabled = true;
    button.textContent = 'Testing…';
    try {
      const reply = await aiChat([{ role: 'user', content: 'Reply with the single word: ok' }], 0);
      toast(`Provider responded: ${reply.trim().slice(0, 40)}`);
    } catch (err) {
      toast(err.message, 'err');
    } finally {
      button.disabled = false;
      button.textContent = previous;
    }
  }

  function exportTickets() {
    const blob = new Blob([JSON.stringify(state.tickets, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `bothive-support-tickets-${new Date().toISOString().slice(0, 10)}.json`;
    link.click();
    URL.revokeObjectURL(url);
    toast('Export started.');
  }

  function importTickets(file) {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const data = JSON.parse(String(reader.result));
        if (!Array.isArray(data) || !data.every((t) => t && t.id && t.subject && Array.isArray(t.messages))) {
          throw new Error('Invalid ticket file.');
        }
        state.tickets = data;
        persist();
        render();
        toast(`Imported ${data.length} ticket${data.length === 1 ? '' : 's'}.`);
      } catch (err) {
        toast(err.message, 'err');
      }
    };
    reader.readAsText(file);
  }

  /* -------------------------------------------------------------- modal/toast */
  let toastTimer = null;
  function toast(message, kind = '') {
    const el = $('#toast');
    el.textContent = message;
    el.className = 'toast show ' + kind;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.className = 'toast ' + kind;
    }, 3800);
  }

  function showModal(title, body, actions = '<button class="btn" data-action="close-modal">Close</button>') {
    $('#modal-root').innerHTML = `
      <div class="modal-backdrop" data-action="close-modal">
        <div class="modal" role="dialog" aria-modal="true">
          <h3>${esc(title)}</h3>
          <div>${body}</div>
          <div class="row">${actions}</div>
        </div>
      </div>`;
  }

  function closeModal() {
    $('#modal-root').innerHTML = '';
  }

  /* -------------------------------------------------------------------- init */
  window.addEventListener('hashchange', () => {
    closeModal();
    render();
  });
  document.addEventListener('click', onClick);
  document.addEventListener('submit', onSubmit);
  document.addEventListener('change', onChange);
  document.addEventListener('input', onInput);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      closeModal();
      $('#app').classList.remove('menu-open');
    }
    if (event.key === 'n' && !/input|textarea|select/i.test(document.activeElement.tagName)) {
      location.hash = '#/new';
    }
  });

  render();
})();
