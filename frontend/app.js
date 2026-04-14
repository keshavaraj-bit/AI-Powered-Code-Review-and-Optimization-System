/**
 * AI Code Reviewer — Dashboard Logic
 * Handles: tabs, CodeMirror editor, API calls, result rendering, gauge animation
 */

/* ─────────────────────────────────────────────
   Constants & State
───────────────────────────────────────────── */

const API_URL = '/api/analyze';

const SAMPLE_CODE = `
import os
import sys

def ProcessUserData(userName, userAge, userEmail, userPhone, userAddress, userCity, userCountry, userZip):
    x = userName.strip()
    result = []
    
    if userAge > 0:
        if userAge < 18:
            if userAge < 13:
                result.append("child")
            else:
                result.append("teenager")
        else:
            if userAge < 65:
                result.append("adult")
            else:
                result.append("senior")
    
    unusedVar = "this is never used"
    data = {"name": x, "age": userAge, "email": userEmail}
    
    try:
        with open("users.txt", "a") as f:
            f.write(str(data))
    except:
        print("error writing file")
    
    return result


def calculate_stats(numbers=[]):
    total = 0
    for n in numbers:
        total = total + n
    avg = total / len(numbers)
    return avg


class userData:
    def __init__(self, n, a, e):
        self.n = n
        self.a = a
        self.e = e
    
    def get_info(self):
        info = "Name: " + self.n + ", Age: " + str(self.a)
        return info
`.trim();

let editor = null;
let lastResponse = null;
let activeFilter = 'all';

/* ─────────────────────────────────────────────
   CodeMirror Setup
───────────────────────────────────────────── */

function initEditor() {
  const wrapper = document.getElementById('code-editor-wrapper');
  editor = CodeMirror(wrapper, {
    value: SAMPLE_CODE,
    mode: 'python',
    theme: 'dracula',
    lineNumbers: true,
    tabSize: 4,
    indentWithTabs: false,
    lineWrapping: false,
    autofocus: false,
    extraKeys: { 'Tab': (cm) => cm.replaceSelection('    ') },
  });
}

function highlightProblemLines(issues) {
  if (!editor) return;
  // Clear all existing marks
  editor.getAllMarks().forEach(m => m.clear());

  issues.forEach(issue => {
    const line = issue.line;
    if (!line || line < 1) return;
    const lineIdx = line - 1;
    const lineCount = editor.lineCount();
    if (lineIdx >= lineCount) return;

    const cssClass = issue.severity === 'critical' ? 'cm-problem-line-critical' : 'cm-problem-line';
    editor.addLineClass(lineIdx, 'background', cssClass);
  });
}

function clearEditorHighlights() {
  if (!editor) return;
  for (let i = 0; i < editor.lineCount(); i++) {
    editor.removeLineClass(i, 'background', 'cm-problem-line');
    editor.removeLineClass(i, 'background', 'cm-problem-line-critical');
  }
}

/* ─────────────────────────────────────────────
   Tab Switching
───────────────────────────────────────────── */

function setupTabs() {
  const tabCode   = document.getElementById('tab-code');
  const tabGithub = document.getElementById('tab-github');
  const panelCode   = document.getElementById('panel-code');
  const panelGithub = document.getElementById('panel-github');

  tabCode.addEventListener('click', () => {
    tabCode.classList.add('active');
    tabGithub.classList.remove('active');
    tabCode.setAttribute('aria-selected', 'true');
    tabGithub.setAttribute('aria-selected', 'false');
    panelCode.classList.remove('hidden');
    panelGithub.classList.add('hidden');
  });

  tabGithub.addEventListener('click', () => {
    tabGithub.classList.add('active');
    tabCode.classList.remove('active');
    tabGithub.setAttribute('aria-selected', 'true');
    tabCode.setAttribute('aria-selected', 'false');
    panelGithub.classList.remove('hidden');
    panelCode.classList.add('hidden');
  });
}

/* ─────────────────────────────────────────────
   API Call
───────────────────────────────────────────── */

async function runAnalysis() {
  const btnAnalyze    = document.getElementById('btn-analyze');
  const btnText       = document.getElementById('btn-analyze-text');
  const btnSpinner    = document.getElementById('btn-analyze-spinner');
  const enableLlm     = document.getElementById('enable-llm-toggle').checked;

  // Build request payload
  const activeTab = document.querySelector('.tab.active').id;
  let payload = { enable_llm: enableLlm };

  if (activeTab === 'tab-code') {
    const code = editor ? editor.getValue() : '';
    if (!code.trim()) { showError('Please paste some Python code to analyse.'); return; }
    payload.code = code;
    payload.filename = document.getElementById('filename-input').value || 'code.py';
  } else {
    const url = document.getElementById('github-url-input').value.trim();
    if (!url) { showError('Please enter a GitHub URL.'); return; }
    payload.github_url = url;
    payload.filename = 'github_file.py';
  }

  // UI: loading state
  hideError();
  btnAnalyze.disabled = true;
  btnText.textContent = 'Analysing…';
  btnSpinner.classList.remove('hidden');
  clearEditorHighlights();
  hideResults();

  try {
    const res = await fetch(API_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }

    const data = await res.json();
    lastResponse = data;
    renderResults(data);
  } catch (err) {
    showError(`Analysis failed: ${err.message}`);
  } finally {
    btnAnalyze.disabled = false;
    btnText.textContent = 'Analyse Code';
    btnSpinner.classList.add('hidden');
  }
}

/* ─────────────────────────────────────────────
   Results Rendering
───────────────────────────────────────────── */

function renderResults(data) {
  const section = document.getElementById('results-section');

  // Overview counters
  document.getElementById('total-issues-count').textContent  = data.total_issues;
  document.getElementById('static-issues-count').textContent = data.static_issue_count;
  document.getElementById('llm-issues-count').textContent    = data.llm_issue_count;
  document.getElementById('files-count').textContent         = data.files.length;

  // Score gauge
  animateScore(data.overall_score);

  // LLM summary
  const summaryBlock = document.getElementById('llm-summary-block');
  const summaryText  = document.getElementById('llm-summary-text');
  if (data.llm_summary) {
    summaryText.textContent = data.llm_summary;
    summaryBlock.classList.remove('hidden');
  } else {
    summaryBlock.classList.add('hidden');
  }

  // Collect all issues from all files
  const allIssues = data.files.flatMap(f =>
    f.issues.map(i => ({ ...i, _filename: f.filename }))
  );

  // Highlight lines (first file only — for paste code tab)
  if (data.files.length === 1) {
    highlightProblemLines(data.files[0].issues);
  }

  // Render issue cards
  activeFilter = 'all';
  document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('filter-all').classList.add('active');
  renderIssueCards(allIssues);

  // Raw JSON
  document.getElementById('raw-json-output').textContent = JSON.stringify(data, null, 2);

  // Show results section
  section.classList.remove('hidden');
  section.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function renderIssueCards(issues) {
  const container = document.getElementById('issues-container');
  container.innerHTML = '';

  const filtered = activeFilter === 'all'
    ? issues
    : issues.filter(i => i.severity === activeFilter);

  if (filtered.length === 0) {
    container.innerHTML = `
      <div class="no-issues">
        <span class="no-issues-icon">${activeFilter === 'all' ? '🎉' : '🔍'}</span>
        <div class="no-issues-title">${activeFilter === 'all' ? 'No issues found!' : `No ${activeFilter} severity issues`}</div>
        <p>${activeFilter === 'all' ? 'Your code looks clean. Great job!' : 'Try a different filter.'}</p>
      </div>`;
    return;
  }

  filtered.forEach((issue, idx) => {
    const card = buildIssueCard(issue, idx);
    container.appendChild(card);
  });
}

function buildIssueCard(issue, idx) {
  const card = document.createElement('div');
  card.className = 'issue-card';
  card.dataset.severity = issue.severity;
  card.style.animationDelay = `${idx * 40}ms`;

  const lineText = issue.line
    ? (issue.line_end && issue.line_end !== issue.line
        ? `L${issue.line}–${issue.line_end}`
        : `L${issue.line}`)
    : '';

  const sourceCls = `source-${issue.source}`;
  const sourceLabel = issue.source === 'llm' ? '🤖 LLM' : issue.source === 'static' ? '🔬 AST' : '✦ Both';

  const snippetHTML = issue.refactored_snippet
    ? `<div class="snippet-block">
         <div class="snippet-label">Suggested Fix</div>
         <pre class="snippet-code">${escHtml(issue.refactored_snippet)}</pre>
       </div>`
    : '';

  const filenameHTML = issue._filename && issue._filename !== 'code.py'
    ? `<span class="type-badge" style="font-family:var(--font-mono)">${escHtml(issue._filename)}</span>`
    : '';

  card.innerHTML = `
    <div class="issue-header" role="button" tabindex="0"
         aria-expanded="false" aria-label="Toggle issue details">
      <div class="issue-left">
        <div class="issue-meta">
          <span class="sev-badge sev-badge-${issue.severity}">${issue.severity.toUpperCase()}</span>
          <span class="type-badge">${escHtml(issue.type.replace(/_/g, ' '))}</span>
          <span class="source-badge ${sourceCls}">${sourceLabel}</span>
          ${lineText ? `<span class="line-chip">${lineText}</span>` : ''}
          ${filenameHTML}
          ${issue.symbol ? `<span class="type-badge" style="font-style:italic">${escHtml(issue.symbol)}</span>` : ''}
        </div>
        <div class="issue-message">${escHtml(issue.message)}</div>
      </div>
      <button class="issue-toggle" aria-label="Expand details">▼</button>
    </div>
    <div class="issue-body">
      <div class="suggestion-block">
        <span class="suggestion-icon">💡</span>
        <span class="suggestion-text">${escHtml(issue.suggestion)}</span>
      </div>
      ${snippetHTML}
    </div>`;

  // Toggle expand
  const header = card.querySelector('.issue-header');
  const toggleCard = () => {
    const expanded = card.classList.toggle('expanded');
    header.setAttribute('aria-expanded', String(expanded));
  };
  header.addEventListener('click', toggleCard);
  header.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleCard(); } });

  // Click line chip → scroll editor to line
  if (issue.line && editor) {
    const chip = card.querySelector('.line-chip');
    if (chip) {
      chip.style.cursor = 'pointer';
      chip.title = 'Jump to line in editor';
      chip.addEventListener('click', e => {
        e.stopPropagation();
        const lineIdx = issue.line - 1;
        editor.scrollIntoView({ line: lineIdx, ch: 0 }, 100);
        editor.setCursor({ line: lineIdx, ch: 0 });
        editor.focus();
        document.getElementById('panel-code')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      });
    }
  }

  return card;
}

/* ─────────────────────────────────────────────
   Score Gauge Animation
───────────────────────────────────────────── */

const GAUGE_CIRCUMFERENCE = 160; // matches SVG path length approximation

function animateScore(score) {
  const numEl    = document.getElementById('score-number');
  const gaugeFill = document.getElementById('gauge-fill');
  const verdictEl = document.getElementById('score-verdict');

  const clampedScore = Math.max(0, Math.min(100, score));

  // Color based on score
  let color, verdict;
  if (clampedScore >= 85) {
    color = 'hsl(142, 65%, 50%)'; verdict = '✅ Excellent Code Quality';
  } else if (clampedScore >= 70) {
    color = 'hsl(180, 70%, 50%)'; verdict = '👍 Good Code Quality';
  } else if (clampedScore >= 50) {
    color = 'hsl(45, 95%, 54%)';  verdict = '⚠️ Needs Improvement';
  } else if (clampedScore >= 30) {
    color = 'hsl(22, 90%, 58%)';  verdict = '🔴 Poor Code Quality';
  } else {
    color = 'hsl(0, 90%, 60%)';   verdict = '🚨 Critical Issues Found';
  }

  gaugeFill.style.stroke = color;
  numEl.style.color = color;
  verdictEl.style.color = color;
  verdictEl.textContent = verdict;

  // Animate gauge fill (dash offset)
  const targetOffset = GAUGE_CIRCUMFERENCE - (clampedScore / 100) * GAUGE_CIRCUMFERENCE;
  gaugeFill.style.strokeDashoffset = GAUGE_CIRCUMFERENCE; // reset
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      gaugeFill.style.strokeDashoffset = targetOffset;
    });
  });

  // Animate number counter
  let current = 0;
  const step = clampedScore / 60;
  const counter = setInterval(() => {
    current = Math.min(current + step, clampedScore);
    numEl.textContent = Math.round(current);
    if (current >= clampedScore) clearInterval(counter);
  }, 16);
}

/* ─────────────────────────────────────────────
   Filter Bar
───────────────────────────────────────────── */

function setupFilters() {
  document.querySelectorAll('.filter-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      activeFilter = btn.dataset.severity;
      document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');

      if (lastResponse) {
        const allIssues = lastResponse.files.flatMap(f =>
          f.issues.map(i => ({ ...i, _filename: f.filename }))
        );
        renderIssueCards(allIssues);
      }
    });
  });
}

/* ─────────────────────────────────────────────
   Utility
───────────────────────────────────────────── */

function escHtml(str) {
  if (!str) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function showError(msg) {
  const banner = document.getElementById('error-banner');
  document.getElementById('error-message').textContent = msg;
  banner.classList.remove('hidden');
}

function hideError() {
  document.getElementById('error-banner').classList.add('hidden');
}

function hideResults() {
  document.getElementById('results-section').classList.add('hidden');
}

/* ─────────────────────────────────────────────
   Event Listeners
───────────────────────────────────────────── */

document.addEventListener('DOMContentLoaded', () => {
  initEditor();
  setupTabs();
  setupFilters();

  // Analyse button
  document.getElementById('btn-analyze').addEventListener('click', runAnalysis);

  // Load sample
  document.getElementById('btn-load-sample').addEventListener('click', () => {
    if (editor) {
      editor.setValue(SAMPLE_CODE);
      clearEditorHighlights();
    }
  });

  // Clear editor
  document.getElementById('btn-clear-editor').addEventListener('click', () => {
    if (editor) {
      editor.setValue('');
      clearEditorHighlights();
    }
  });

  // Close error
  document.getElementById('btn-close-error').addEventListener('click', hideError);

  // Keyboard shortcut: Ctrl+Enter or Cmd+Enter to run
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault();
      runAnalysis();
    }
  });
});
