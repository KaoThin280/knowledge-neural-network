/* Safe DOM-constructed Markdown, Code Card, Data Table, and Callout renderer for AI Chat. */

const SAFE_LANG_ALIASES = {
  py: "python",
  python3: "python",
  js: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  jsx: "javascript",
  ts: "typescript",
  tsx: "typescript",
  sh: "bash",
  shell: "bash",
  zsh: "bash",
  console: "bash",
  postgres: "sql",
  postgresql: "sql",
  psql: "sql",
  mysql: "sql",
  sqlite: "sql",
  yml: "yaml",
  md: "markdown",
  txt: "text",
  plain: "text",
  plaintext: "text",
};

const CALLOUT_META = {
  note: { icon: "ℹ️", label: "Ghi chú" },
  tip: { icon: "💡", label: "Mẹo" },
  important: { icon: "📌", label: "Quan trọng" },
  warning: { icon: "⚠️", label: "Cảnh báo" },
  caution: { icon: "🚨", label: "Thận trọng" },
};

const KEYWORDS_PYTHON =
  "and|as|assert|async|await|break|class|continue|def|del|elif|else|except|False|finally|for|from|global|if|import|in|is|lambda|None|nonlocal|not|or|pass|raise|return|True|try|while|with|yield";

const KEYWORDS_JS =
  "async|await|break|case|catch|class|const|continue|debugger|default|delete|do|else|enum|export|extends|false|finally|for|from|function|if|implements|import|in|instanceof|interface|let|new|null|of|package|private|protected|public|return|static|super|switch|this|throw|true|try|type|typeof|undefined|var|void|while|with|yield";

const KEYWORDS_SQL =
  "ADD|ALL|ALTER|AND|ANY|AS|ASC|BEGIN|BETWEEN|BY|CASE|CHECK|COLUMN|COMMIT|CONSTRAINT|COUNT|CREATE|CROSS|DATABASE|DEFAULT|DELETE|DESC|DISTINCT|DROP|ELSE|END|EXISTS|EXPLAIN|FALSE|FOREIGN|FROM|FULL|GROUP|HAVING|IF|ILIKE|IN|INDEX|INNER|INSERT|INTO|IS|JOIN|KEY|LEFT|LIKE|LIMIT|NOT|NULL|OFFSET|ON|OR|ORDER|OUTER|PRIMARY|REFERENCES|RETURNING|RIGHT|ROLLBACK|SELECT|SET|SUM|TABLE|THEN|TRUE|UNION|UNIQUE|UPDATE|USING|VALUES|VIEW|WHEN|WHERE|WITH";

const KEYWORDS_BASH =
  "case|cd|curl|do|docker|done|echo|elif|else|esac|exit|export|fi|for|function|git|if|in|local|npm|pip|pwd|py|python|readonly|return|select|set|shift|source|sudo|then|trap|unset|until|while";

const KEYWORDS_GENERIC =
  "async|await|bool|break|case|catch|class|const|continue|def|default|defer|delete|do|else|enum|export|extends|false|final|finally|fn|for|from|func|function|if|impl|import|in|interface|let|loop|match|mut|namespace|new|nil|None|null|override|package|private|protected|pub|public|return|self|static|struct|super|switch|this|throw|trait|true|True|try|type|typedef|use|using|var|void|where|while|with|yield";

const FENCE_OPEN_RE = /^(\s*)(`{3,}|~{3,})(.*)$/;
const HEADING_RE = /^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/;
const HR_RE = /^\s{0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$/;
const BLOCKQUOTE_RE = /^\s{0,3}>\s?(.*)$/;
const CALLOUT_TAG_RE = /^\[\!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\](?:[ \t]+(.*))?$/i;
const LIST_ITEM_RE = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const TASK_BOX_RE = /^\[([ xX])\]\s+(.*)$/;

function appendNode(parent, child, doc) {
  if (child === null || child === undefined || child === false) return;
  const node = typeof child === "string" ? doc.createTextNode(child) : child;
  if (typeof parent.append === "function") parent.append(node);
  else parent.appendChild(node);
}

function domEl(doc, tag, attrs = {}, children = []) {
  const node = doc.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "className") node.className = v;
    else if (k === "text") node.textContent = String(v);
    else if (k.startsWith("on") && typeof v === "function") {
      node.addEventListener(k.slice(2).toLowerCase(), v);
    } else if (v === true) {
      node.setAttribute(k, "");
    } else {
      node.setAttribute(k, String(v));
    }
  }
  for (const child of children) {
    appendNode(node, child, doc);
  }
  return node;
}

function normalizeRefKey(raw) {
  return String(raw || "")
    .trim()
    .replace(/\s+/g, " ")
    .toLocaleLowerCase("vi");
}

const URL_SPAN_RE = /(?:https?:\/\/|www\.)[^\s<>"'`)\]]+/gi;
const MENTION_HOVER_DEBOUNCE_MS = 120;

const defaultMentionHandlers = {
  onHoverStart: null,
  onHoverEnd: null,
};

export function registerMentionPeekHandlers({ onHoverStart = null, onHoverEnd = null } = {}) {
  defaultMentionHandlers.onHoverStart = typeof onHoverStart === "function" ? onHoverStart : null;
  defaultMentionHandlers.onHoverEnd = typeof onHoverEnd === "function" ? onHoverEnd : null;
}

function isUnicodeWordChar(ch) {
  return Boolean(ch) && /[\p{L}\p{N}_]/u.test(ch);
}

function hasValidMentionBoundaries(src, start, end) {
  const firstCh = src[start] || "";
  const lastCh = src[end - 1] || "";

  if (start > 0) {
    const prevCh = src[start - 1];
    if (isUnicodeWordChar(prevCh)) return false;
    if (!isUnicodeWordChar(firstCh) && prevCh === firstCh) return false;
  }

  if (end < src.length) {
    const nextCh = src[end];
    if (isUnicodeWordChar(nextCh)) return false;
    if (!isUnicodeWordChar(lastCh) && nextCh === lastCh) return false;
  }

  return true;
}

/* Build a longest-match-first lexicon matcher from snapshot.entity_lexicon or fallback nodes. */
export function buildLexiconMatcher(nodes = [], entityLexicon = null, excludeNodeId = null) {
  const repoNodes = Array.isArray(nodes) ? nodes : [];
  const excluded = excludeNodeId ? String(excludeNodeId) : null;
  const nodeById = new Map();
  for (const n of repoNodes) {
    if (n && n.id) nodeById.set(String(n.id), n);
  }

  const deduped = new Map();

  if (Array.isArray(entityLexicon) && entityLexicon.length > 0) {
    for (const item of entityLexicon) {
      if (!item || item.ambiguous) continue;
      const nodeId = item.node_id ? String(item.node_id) : "";
      if (!nodeId) continue;
      const rawTerm = String(item.term || item.name || "").trim();
      if (rawTerm.length < 2) continue;
      const termLower = rawTerm.toLocaleLowerCase("vi");
      if (!termLower || deduped.has(termLower)) continue;
      const resolvedNode = nodeById.get(nodeId) || {
        id: nodeId,
        name: item.name || rawTerm,
        brief: item.brief || "",
        categories: Array.isArray(item.categories) ? item.categories : [],
      };
      deduped.set(termLower, {
        term: rawTerm,
        termLower,
        nodeId,
        node: resolvedNode,
        excluded: Boolean(excluded && nodeId === excluded),
      });
    }
  } else {
    const nameBuckets = new Map();
    const aliasBuckets = new Map();

    for (const node of repoNodes) {
      if (!node || !node.id) continue;
      const rawName = String(node.name || "").trim();
      if (rawName.length >= 2) {
        const key = rawName.toLocaleLowerCase("vi");
        if (!nameBuckets.has(key)) nameBuckets.set(key, []);
        nameBuckets.get(key).push({ term: rawName, node });
      }
      if (Array.isArray(node.aliases)) {
        for (const rawAlias of node.aliases) {
          const alias = String(rawAlias || "").trim();
          if (alias.length < 2) continue;
          const key = alias.toLocaleLowerCase("vi");
          if (!aliasBuckets.has(key)) aliasBuckets.set(key, []);
          aliasBuckets.get(key).push({ term: alias, node });
        }
      }
    }

    for (const [key, list] of nameBuckets.entries()) {
      const uniqueIds = new Set(list.map((it) => String(it.node.id)));
      if (uniqueIds.size !== 1) continue;
      const picked = list[0];
      const nodeId = String(picked.node.id);
      deduped.set(key, {
        term: picked.term,
        termLower: key,
        nodeId,
        node: picked.node,
        excluded: Boolean(excluded && nodeId === excluded),
      });
    }

    for (const [key, list] of aliasBuckets.entries()) {
      if (nameBuckets.has(key)) continue;
      const uniqueIds = new Set(list.map((it) => String(it.node.id)));
      if (uniqueIds.size !== 1) continue;
      const picked = list[0];
      const nodeId = String(picked.node.id);
      deduped.set(key, {
        term: picked.term,
        termLower: key,
        nodeId,
        node: picked.node,
        excluded: Boolean(excluded && nodeId === excluded),
      });
    }
  }

  const entries = [...deduped.values()].sort(
    (a, b) => b.termLower.length - a.termLower.length || a.termLower.localeCompare(b.termLower, "vi")
  );

  return { entries, excludeNodeId: excluded };
}

/* Scan plain text for non-overlapping, Unicode word-boundary entity mentions outside URLs. */
export function scanPlainTextMentions(text, matcher) {
  const src = String(text ?? "");
  if (!src || !matcher || !Array.isArray(matcher.entries) || matcher.entries.length === 0) {
    return [];
  }

  let lowerSrc = src.toLocaleLowerCase("vi");
  if (lowerSrc.length !== src.length) {
    lowerSrc = src.toLowerCase();
    if (lowerSrc.length !== src.length) return [];
  }

  const blocked = [];
  URL_SPAN_RE.lastIndex = 0;
  let urlMatch;
  while ((urlMatch = URL_SPAN_RE.exec(src)) !== null) {
    blocked.push([urlMatch.index, urlMatch.index + urlMatch[0].length]);
  }

  const overlapsBlocked = (start, end) => {
    for (let i = 0; i < blocked.length; i += 1) {
      const [bStart, bEnd] = blocked[i];
      if (start < bEnd && end > bStart) return true;
    }
    return false;
  };

  const matches = [];
  for (let i = 0; i < matcher.entries.length; i += 1) {
    const entry = matcher.entries[i];
    const termLower = entry.termLower;
    const termLen = termLower.length;
    if (!termLen || termLen > lowerSrc.length) continue;

    let searchFrom = 0;
    while (searchFrom <= lowerSrc.length - termLen) {
      const idx = lowerSrc.indexOf(termLower, searchFrom);
      if (idx === -1) break;
      const end = idx + termLen;
      if (!overlapsBlocked(idx, end) && hasValidMentionBoundaries(src, idx, end)) {
        blocked.push([idx, end]);
        if (!entry.excluded) {
          matches.push({
            start: idx,
            end,
            text: src.slice(idx, end),
            nodeId: entry.nodeId,
            node: entry.node,
          });
        }
        searchFrom = end;
      } else {
        searchFrom = idx + 1;
      }
    }
  }

  matches.sort((a, b) => a.start - b.start);
  return matches;
}

/* Append plain text into parent, wrapping matched entity mentions in safe interactive spans. */
export function appendTextWithMentions(
  parent,
  text,
  matcher,
  handlers = {},
  doc = globalThis.document
) {
  const src = String(text ?? "");
  if (!src) return;

  const matches = scanPlainTextMentions(src, matcher);
  if (!matches.length) {
    appendNode(parent, src, doc);
    return;
  }

  const onHoverStart =
    typeof handlers.onHoverStart === "function"
      ? handlers.onHoverStart
      : defaultMentionHandlers.onHoverStart;
  const onHoverEnd =
    typeof handlers.onHoverEnd === "function"
      ? handlers.onHoverEnd
      : defaultMentionHandlers.onHoverEnd;
  const onClick =
    typeof handlers.onClick === "function"
      ? handlers.onClick
      : typeof handlers.onJumpToNode === "function"
        ? (node) => handlers.onJumpToNode(node?.id)
        : null;

  let cursor = 0;
  for (const m of matches) {
    if (m.start > cursor) {
      appendNode(parent, src.slice(cursor, m.start), doc);
    }

    let hoverTimer = null;
    const node = m.node || { id: m.nodeId, name: m.text };
    const span = domEl(doc, "span", {
      className: "auto-node-mention",
      tabindex: "0",
      role: "button",
      "data-node-id": m.nodeId,
      title: node.brief ? `${node.name}: ${node.brief}` : `Xem nhanh Node: ${node.name}`,
      text: m.text,
    });

    const activate = (e) => {
      e.preventDefault();
      if (hoverTimer) {
        clearTimeout(hoverTimer);
        hoverTimer = null;
      }
      if (typeof onClick === "function") onClick(node, span, e);
    };

    span.addEventListener("click", activate);
    span.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") activate(e);
    });

    if (typeof onHoverStart === "function") {
      span.addEventListener("mouseenter", () => {
        if (hoverTimer) clearTimeout(hoverTimer);
        hoverTimer = setTimeout(() => {
          hoverTimer = null;
          onHoverStart(node, span);
        }, MENTION_HOVER_DEBOUNCE_MS);
      });
      span.addEventListener("mouseleave", () => {
        if (hoverTimer) {
          clearTimeout(hoverTimer);
          hoverTimer = null;
        }
        if (typeof onHoverEnd === "function") onHoverEnd(node, span);
      });
    }

    appendNode(parent, span, doc);
    cursor = m.end;
  }

  if (cursor < src.length) {
    appendNode(parent, src.slice(cursor), doc);
  }
}

function resolveWikiNode(rawLabel, nodes, referencedNodes) {
  const key = normalizeRefKey(rawLabel);
  if (!key) return null;

  const repoNodes = Array.isArray(nodes) ? nodes : [];
  const exactRepo = repoNodes.find((n) => normalizeRefKey(n?.name) === key);
  if (exactRepo) return exactRepo;

  const aliasMatches = repoNodes.filter((n) =>
    Array.isArray(n?.aliases) && n.aliases.some((a) => normalizeRefKey(a) === key)
  );
  if (aliasMatches.length === 1) return aliasMatches[0];

  const refList = Array.isArray(referencedNodes) ? referencedNodes : [];
  const exactRef = refList.find((n) => normalizeRefKey(n?.name) === key && n?.id);
  return exactRef || null;
}

export function sanitizeExternalUrl(rawUrl) {
  const cleaned = String(rawUrl || "").trim();
  if (!cleaned || !/^https?:\/\//i.test(cleaned)) return null;
  try {
    const parsed = new URL(cleaned);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    return parsed.href;
  } catch {
    return null;
  }
}

export async function copyTextToClipboard(
  text,
  doc = globalThis.document,
  nav = globalThis.navigator
) {
  const value = String(text ?? "");
  if (nav?.clipboard && typeof nav.clipboard.writeText === "function") {
    try {
      await nav.clipboard.writeText(value);
      return true;
    } catch {
      // Fall through to temporary textarea copy fallback.
    }
  }
  if (!doc || typeof doc.createElement !== "function" || !doc.body) {
    return false;
  }
  const area = doc.createElement("textarea");
  area.value = value;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.top = "-9999px";
  area.style.opacity = "0";
  appendNode(doc.body, area, doc);
  try {
    if (typeof area.select === "function") area.select();
    return typeof doc.execCommand === "function" ? Boolean(doc.execCommand("copy")) : false;
  } catch {
    return false;
  } finally {
    if (typeof area.remove === "function") area.remove();
    else if (area.parentNode) area.parentNode.removeChild(area);
  }
}

function bindCopyButton(btn, defaultLabel, getText, onCopy, doc) {
  btn.addEventListener("click", async () => {
    const raw = String(getText() ?? "");
    const ok = await copyTextToClipboard(raw, doc);
    if (typeof onCopy === "function") onCopy(raw, ok);
    if (!ok) return;
    btn.textContent = "✓ Đã chép";
    if (btn.classList) btn.classList.add("copied");
    if (btn._copyResetTimer) clearTimeout(btn._copyResetTimer);
    btn._copyResetTimer = setTimeout(() => {
      btn.textContent = defaultLabel;
      if (btn.classList) btn.classList.remove("copied");
    }, 1800);
  });
}

function normalizeCodeLang(rawInfo) {
  const token = String(rawInfo || "")
    .trim()
    .split(/\s+/)[0]
    .toLowerCase()
    .replace(/^language-/, "");
  if (!token) return "text";
  if (Object.prototype.hasOwnProperty.call(SAFE_LANG_ALIASES, token)) {
    return SAFE_LANG_ALIASES[token];
  }
  return /^[a-z0-9_+#.-]{1,24}$/.test(token) ? token : "text";
}

function buildSyntaxRegex(lang) {
  const numPat =
    "\\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\\d+(?:_\\d+)*(?:\\.\\d+(?:_\\d+)*)?(?:[eE][+-]?\\d+)?)\\b";

  if (lang === "python") {
    const cmt = "#[^\\r\\n]*";
    const str =
      "\"\"\"[\\s\\S]*?\"\"\"|'''[\\s\\S]*?'''|\"(?:\\\\.|[^\"\\\\\\r\\n])*\"|'(?:\\\\.|[^'\\\\\\r\\n])*'";
    return new RegExp(`(${cmt})|(${str})|\\b(${KEYWORDS_PYTHON})\\b|(${numPat})`, "g");
  }
  if (lang === "sql") {
    const cmt = "--[^\\r\\n]*|\\/\\*[\\s\\S]*?\\*\\/";
    const str = "\"(?:\\\\.|[^\"\\\\\\r\\n])*\"|'(?:''|\\\\.|[^'\\\\\\r\\n])*'";
    return new RegExp(`(${cmt})|(${str})|\\b(${KEYWORDS_SQL})\\b|(${numPat})`, "gi");
  }
  if (lang === "bash" || lang === "yaml") {
    const cmt = "#[^\\r\\n]*";
    const str = "\"(?:\\\\.|[^\"\\\\\\r\\n])*\"|'(?:[^'\\r\\n])*'";
    const kw = lang === "bash" ? KEYWORDS_BASH : "true|false|null|yes|no|on|off";
    return new RegExp(`(${cmt})|(${str})|\\b(${kw})\\b|(${numPat})`, "g");
  }
  if (lang === "javascript" || lang === "typescript") {
    const cmt = "\\/\\/[^\\r\\n]*|\\/\\*[\\s\\S]*?\\*\\/";
    const str =
      "`(?:\\\\.|[^`\\\\])*`|\"(?:\\\\.|[^\"\\\\\\r\\n])*\"|'(?:\\\\.|[^'\\\\\\r\\n])*'";
    return new RegExp(`(${cmt})|(${str})|\\b(${KEYWORDS_JS})\\b|(${numPat})`, "g");
  }
  const cmt = "\\/\\/[^\\r\\n]*|\\/\\*[\\s\\S]*?\\*\\/|#[^\\r\\n]*";
  const str = "\"(?:\\\\.|[^\"\\\\\\r\\n])*\"|'(?:\\\\.|[^'\\\\\\r\\n])*'";
  return new RegExp(`(${cmt})|(${str})|\\b(${KEYWORDS_GENERIC})\\b|(${numPat})`, "g");
}

/* Tokenize code strictly into DOM span/text nodes while preserving byte-exact textContent. */
export function tokenizeCodeInto(codeEl, rawCode, language = "text", doc = globalThis.document) {
  const src = String(rawCode ?? "");
  if (!src) return;

  const lang = normalizeCodeLang(language);
  if (lang === "text") {
    appendNode(codeEl, src, doc);
    return;
  }

  if (lang === "json") {
    const jsonRe =
      /("(?:\\.|[^"\\\r\n])*")(\s*:)?|\b(true|false|null)\b|(-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)/g;
    let lastIdx = 0;
    let match;
    while ((match = jsonRe.exec(src)) !== null) {
      if (match.index > lastIdx) {
        appendNode(codeEl, src.slice(lastIdx, match.index), doc);
      }
      if (match[1] !== undefined) {
        const cls = match[2] !== undefined ? "tok-kw" : "tok-str";
        appendNode(codeEl, domEl(doc, "span", { className: cls, text: match[1] }), doc);
        if (match[2]) appendNode(codeEl, match[2], doc);
      } else if (match[3] !== undefined) {
        appendNode(codeEl, domEl(doc, "span", { className: "tok-kw", text: match[3] }), doc);
      } else {
        appendNode(codeEl, domEl(doc, "span", { className: "tok-num", text: match[0] }), doc);
      }
      lastIdx = jsonRe.lastIndex;
    }
    if (lastIdx < src.length) appendNode(codeEl, src.slice(lastIdx), doc);
    return;
  }

  if (lang === "markdown") {
    const mdRe = /(<!--[\s\S]*?-->)|(`[^`\r\n]+`)|(^[ \t]{0,3}#{1,6}[ \t][^\r\n]*)|(\*\*[^*\r\n]+\*\*)/gm;
    let lastIdx = 0;
    let match;
    while ((match = mdRe.exec(src)) !== null) {
      if (match.index > lastIdx) {
        appendNode(codeEl, src.slice(lastIdx, match.index), doc);
      }
      const cls = match[1] ? "tok-cmt" : match[2] ? "tok-str" : match[3] ? "tok-kw" : "tok-num";
      appendNode(codeEl, domEl(doc, "span", { className: cls, text: match[0] }), doc);
      lastIdx = mdRe.lastIndex;
    }
    if (lastIdx < src.length) appendNode(codeEl, src.slice(lastIdx), doc);
    return;
  }

  const tokenRe = buildSyntaxRegex(lang);
  let lastIdx = 0;
  let match;
  while ((match = tokenRe.exec(src)) !== null) {
    if (match.index > lastIdx) {
      appendNode(codeEl, src.slice(lastIdx, match.index), doc);
    }
    const cls = match[1]
      ? "tok-cmt"
      : match[2]
        ? "tok-str"
        : match[3]
          ? "tok-kw"
          : "tok-num";
    appendNode(codeEl, domEl(doc, "span", { className: cls, text: match[0] }), doc);
    lastIdx = tokenRe.lastIndex;
  }
  if (lastIdx < src.length) {
    appendNode(codeEl, src.slice(lastIdx), doc);
  }
}

function renderCodeCard(rawLang, codeLines, options) {
  const { doc, onCopy } = options;
  const lang = normalizeCodeLang(rawLang);
  const rawCode = codeLines.join("\n");
  const lineCount = codeLines.length;

  const headLeftChildren = [
    domEl(doc, "span", { className: "ai-code-lang", text: lang }),
  ];
  if (lineCount > 5) {
    headLeftChildren.push(
      domEl(doc, "span", { className: "ai-code-meta", text: `${lineCount} dòng` })
    );
  }

  const copyBtn = domEl(doc, "button", {
    type: "button",
    className: "ai-copy-btn",
    title: "Sao chép đoạn mã",
    text: "📋 Sao chép",
  });
  bindCopyButton(copyBtn, "📋 Sao chép", () => rawCode, onCopy, doc);

  const codeEl = domEl(doc, "code", {
    className: `ai-code-content language-${lang}`,
  });
  tokenizeCodeInto(codeEl, rawCode, lang, doc);

  return domEl(doc, "div", { className: "ai-code-card", "data-lang": lang }, [
    domEl(doc, "div", { className: "ai-code-head" }, [
      domEl(doc, "div", { className: "ai-code-head-left" }, headLeftChildren),
      copyBtn,
    ]),
    domEl(doc, "pre", { className: "ai-code-pre" }, [codeEl]),
  ]);
}

/* Parse a Markdown link [label](url "optional title") with balanced brackets & parentheses. */
function matchMarkdownLinkAt(src, startIdx) {
  if (src[startIdx] !== "[" || src[startIdx + 1] === "[") return null;

  let bracketDepth = 0;
  let closeBracket = -1;
  for (let i = startIdx; i < src.length; i += 1) {
    const ch = src[i];
    if (ch === "\r" || ch === "\n") return null;
    if (ch === "\\") {
      i += 1;
      continue;
    }
    if (ch === "[") bracketDepth += 1;
    else if (ch === "]") {
      bracketDepth -= 1;
      if (bracketDepth === 0) {
        closeBracket = i;
        break;
      }
    }
  }

  if (closeBracket < 0 || src[closeBracket + 1] !== "(") return null;

  let parenDepth = 0;
  let closeParen = -1;
  let inQuotes = false;
  for (let i = closeBracket + 1; i < src.length; i += 1) {
    const ch = src[i];
    if (ch === "\r" || ch === "\n") return null;
    if (ch === "\\") {
      i += 1;
      continue;
    }
    if (ch === '"') {
      inQuotes = !inQuotes;
      continue;
    }
    if (!inQuotes) {
      if (ch === "(") parenDepth += 1;
      else if (ch === ")") {
        parenDepth -= 1;
        if (parenDepth === 0) {
          closeParen = i;
          break;
        }
      }
    }
  }

  if (closeParen < 0) return null;

  const label = src.slice(startIdx + 1, closeBracket);
  const innerTarget = src.slice(closeBracket + 2, closeParen).trim();
  if (!innerTarget) return null;

  let rawUrl = innerTarget;
  let linkTitle = "";
  const titleMatch = innerTarget.match(/^(\S+)\s+"([^"]*)"$/);
  if (titleMatch) {
    rawUrl = titleMatch[1];
    linkTitle = titleMatch[2];
  } else if (rawUrl.startsWith("<") && rawUrl.endsWith(">")) {
    rawUrl = rawUrl.slice(1, -1).trim();
  }

  return {
    fullMatch: src.slice(startIdx, closeParen + 1),
    endIdx: closeParen + 1,
    label,
    rawUrl,
    linkTitle,
  };
}

function isWordChar(ch) {
  return Boolean(ch) && /[\p{L}\p{N}_]/u.test(ch);
}

function findNextInlineToken(src, fromIdx, insideLink) {
  let best = null;
  const consider = (candidate) => {
    if (!candidate) return;
    if (!best || candidate.index < best.index) {
      best = candidate;
    }
  };

  /* 1. Inline code span (`...` or ``...``) */
  const codeRe = /(`+)([^\r\n]*?)\1/g;
  codeRe.lastIndex = fromIdx;
  const codeMatch = codeRe.exec(src);
  if (codeMatch && codeMatch[2].length > 0) {
    consider({
      kind: "code",
      index: codeMatch.index,
      endIdx: codeMatch.index + codeMatch[0].length,
      content: codeMatch[2],
    });
  }

  /* 2. Obsidian-style [[Node Name]] or [[Node Name|Alias]] */
  const wikiRe = /\[\[([^\[\]\r\n]+?)\]\]/g;
  wikiRe.lastIndex = fromIdx;
  const wikiMatch = wikiRe.exec(src);
  if (wikiMatch) {
    consider({
      kind: "wiki",
      index: wikiMatch.index,
      endIdx: wikiMatch.index + wikiMatch[0].length,
      content: wikiMatch[1],
    });
  }

  /* 3. Markdown link [label](url) */
  if (!insideLink) {
    for (let pos = src.indexOf("[", fromIdx); pos !== -1; pos = src.indexOf("[", pos + 1)) {
      if (best && pos >= best.index) break;
      if (pos > 0 && src[pos - 1] === "\\") continue;
      const parsed = matchMarkdownLinkAt(src, pos);
      if (parsed) {
        consider({
          kind: "link",
          index: pos,
          endIdx: parsed.endIdx,
          fullMatch: parsed.fullMatch,
          label: parsed.label,
          rawUrl: parsed.rawUrl,
          linkTitle: parsed.linkTitle,
        });
        break;
      }
    }
  }

  /* 4. Bold+Italic (***...*** or word-boundary ___...___) */
  const boldItalicRe = /\*\*\*([^\s*](?:(?!\*\*\*)[^\r\n])*?[^\s*]|[^\s*])\*\*\*/g;
  boldItalicRe.lastIndex = fromIdx;
  let biMatch;
  while ((biMatch = boldItalicRe.exec(src)) !== null) {
    if (best && biMatch.index >= best.index) break;
    const prevCh = biMatch.index > 0 ? src[biMatch.index - 1] : "";
    const nextCh = src[biMatch.index + biMatch[0].length] || "";
    if (prevCh !== "*" && nextCh !== "*") {
      consider({
        kind: "bold_italic",
        index: biMatch.index,
        endIdx: biMatch.index + biMatch[0].length,
        content: biMatch[1],
      });
      break;
    }
  }

  const boldItalicUnderRe = /___([^\s_](?:(?!___)[^\r\n])*?[^\s_]|[^\s_])___/g;
  boldItalicUnderRe.lastIndex = fromIdx;
  let biuMatch;
  while ((biuMatch = boldItalicUnderRe.exec(src)) !== null) {
    if (best && biuMatch.index >= best.index) break;
    const prevCh = biuMatch.index > 0 ? src[biuMatch.index - 1] : "";
    const nextCh = src[biuMatch.index + biuMatch[0].length] || "";
    if (!isWordChar(prevCh) && !isWordChar(nextCh)) {
      consider({
        kind: "bold_italic",
        index: biuMatch.index,
        endIdx: biuMatch.index + biuMatch[0].length,
        content: biuMatch[1],
      });
      break;
    }
  }

  /* 5. Bold (**...** or word-boundary __...__) */
  const boldStarRe = /\*\*([^\s*](?:(?!\*\*)[^\r\n])*?[^\s*]|[^\s*])\*\*/g;
  boldStarRe.lastIndex = fromIdx;
  let bsMatch;
  while ((bsMatch = boldStarRe.exec(src)) !== null) {
    if (best && bsMatch.index >= best.index) break;
    const prevCh = bsMatch.index > 0 ? src[bsMatch.index - 1] : "";
    const nextCh = src[bsMatch.index + bsMatch[0].length] || "";
    if (prevCh !== "*" && nextCh !== "*") {
      consider({
        kind: "bold",
        index: bsMatch.index,
        endIdx: bsMatch.index + bsMatch[0].length,
        content: bsMatch[1],
      });
      break;
    }
  }

  const boldUnderRe = /__([^\s_](?:(?!__)[^\r\n])*?[^\s_]|[^\s_])__/g;
  boldUnderRe.lastIndex = fromIdx;
  let buMatch;
  while ((buMatch = boldUnderRe.exec(src)) !== null) {
    if (best && buMatch.index >= best.index) break;
    const prevCh = buMatch.index > 0 ? src[buMatch.index - 1] : "";
    const nextCh = src[buMatch.index + buMatch[0].length] || "";
    if (!isWordChar(prevCh) && !isWordChar(nextCh)) {
      consider({
        kind: "bold",
        index: buMatch.index,
        endIdx: buMatch.index + buMatch[0].length,
        content: buMatch[1],
      });
      break;
    }
  }

  /* 6. Strikethrough (~~...~~) */
  const strikeRe = /~~([^\s~](?:(?!~~)[^\r\n])*?[^\s~]|[^\s~])~~/g;
  strikeRe.lastIndex = fromIdx;
  let stMatch;
  while ((stMatch = strikeRe.exec(src)) !== null) {
    if (best && stMatch.index >= best.index) break;
    const prevCh = stMatch.index > 0 ? src[stMatch.index - 1] : "";
    const nextCh = src[stMatch.index + stMatch[0].length] || "";
    if (prevCh !== "~" && nextCh !== "~") {
      consider({
        kind: "strike",
        index: stMatch.index,
        endIdx: stMatch.index + stMatch[0].length,
        content: stMatch[1],
      });
      break;
    }
  }

  /* 7. Italic (*...* or word-boundary _..._) */
  const italicStarRe = /\*([^\s*](?:[^*\r\n]*?[^\s*])?|[^\s*])\*/g;
  italicStarRe.lastIndex = fromIdx;
  let isMatch;
  while ((isMatch = italicStarRe.exec(src)) !== null) {
    if (best && isMatch.index >= best.index) break;
    const prevCh = isMatch.index > 0 ? src[isMatch.index - 1] : "";
    const nextCh = src[isMatch.index + isMatch[0].length] || "";
    if (prevCh !== "*" && nextCh !== "*") {
      consider({
        kind: "italic",
        index: isMatch.index,
        endIdx: isMatch.index + isMatch[0].length,
        content: isMatch[1],
      });
      break;
    }
  }

  const italicUnderRe = /_([^\s_](?:[^_\r\n]*?[^\s_])?|[^\s_])_/g;
  italicUnderRe.lastIndex = fromIdx;
  let iuMatch;
  while ((iuMatch = italicUnderRe.exec(src)) !== null) {
    if (best && iuMatch.index >= best.index) break;
    const prevCh = iuMatch.index > 0 ? src[iuMatch.index - 1] : "";
    const nextCh = src[iuMatch.index + iuMatch[0].length] || "";
    if (!isWordChar(prevCh) && !isWordChar(nextCh)) {
      consider({
        kind: "italic",
        index: iuMatch.index,
        endIdx: iuMatch.index + iuMatch[0].length,
        content: iuMatch[1],
      });
      break;
    }
  }

  return best;
}

function appendPlainTextSegment(parent, text, options, insideLink) {
  const { doc, autoMentionMatcher, onJumpToNode, onMentionHover, onMentionLeave } = options;
  if (!text) return;
  if (!insideLink && autoMentionMatcher && autoMentionMatcher.entries?.length) {
    appendTextWithMentions(
      parent,
      text,
      autoMentionMatcher,
      {
        onHoverStart: onMentionHover,
        onHoverEnd: onMentionLeave,
        onJumpToNode,
      },
      doc
    );
  } else {
    appendNode(parent, text, doc);
  }
}

function renderInlineInto(parent, rawText, options, depth = 0, insideLink = false) {
  const { doc, nodes, referencedNodes, onJumpToNode } = options;
  const src = String(rawText ?? "");
  if (!src) return;
  if (depth > 6) {
    appendPlainTextSegment(parent, src, options, insideLink);
    return;
  }

  let cursor = 0;
  while (cursor < src.length) {
    const tok = findNextInlineToken(src, cursor, insideLink);
    if (!tok) {
      appendPlainTextSegment(parent, src.slice(cursor), options, insideLink);
      break;
    }
    if (tok.index > cursor) {
      appendPlainTextSegment(parent, src.slice(cursor, tok.index), options, insideLink);
    }

    if (tok.kind === "code") {
      appendNode(
        parent,
        domEl(doc, "code", { className: "ai-inline-code", text: tok.content }),
        doc
      );
    } else if (tok.kind === "wiki") {
      const parts = tok.content.split("|");
      const targetName = parts[0].trim();
      const displayLabel = (parts[1] ? parts[1] : parts[0]).trim();
      const matchedNode = resolveWikiNode(targetName, nodes, referencedNodes);

      if (matchedNode && matchedNode.id) {
        const chip = domEl(doc, "button", {
          type: "button",
          className: "ai-wiki-chip",
          "data-node-id": matchedNode.id,
          title: matchedNode.brief
            ? `${matchedNode.name}: ${matchedNode.brief}`
            : `Chuyển tới Node: ${matchedNode.name}`,
          text: displayLabel || matchedNode.name,
          onClick: (e) => {
            e.preventDefault();
            if (typeof onJumpToNode === "function") {
              onJumpToNode(matchedNode.id);
            }
          },
        });
        if (options.onMentionHover) {
          chip.addEventListener("mouseenter", () => options.onMentionHover(matchedNode, chip));
        }
        if (options.onMentionLeave) chip.addEventListener("mouseleave", options.onMentionLeave);
        appendNode(parent, chip, doc);
      } else {
        appendNode(
          parent,
          domEl(doc, options.onMissingWikiNode ? "button" : "span", {
            ...(options.onMissingWikiNode && {
              type: "button",
              onClick: () => options.onMissingWikiNode(targetName),
            }),
            className: "ai-wiki-chip unresolved",
            title: `Node "${targetName}" chưa có trong kho hiện tại`,
            text: displayLabel || targetName,
          }),
          doc
        );
      }
    } else if (tok.kind === "link") {
      const safeHref = sanitizeExternalUrl(tok.rawUrl);
      if (safeHref) {
        const anchor = domEl(doc, "a", {
          className: "ai-md-link",
          href: safeHref,
          target: "_blank",
          rel: "noopener noreferrer",
          title: tok.linkTitle || safeHref,
        });
        renderInlineInto(anchor, tok.label, options, depth + 1, true);
        appendNode(parent, anchor, doc);
      } else {
        /* Reject unsafe schemes (javascript:, data:, vbscript:, etc.) as inert plain text. */
        appendNode(parent, tok.fullMatch, doc);
      }
    } else if (tok.kind === "bold_italic") {
      const em = domEl(doc, "em");
      renderInlineInto(em, tok.content, options, depth + 1, insideLink);
      appendNode(parent, domEl(doc, "strong", {}, [em]), doc);
    } else if (tok.kind === "bold") {
      const strong = domEl(doc, "strong");
      renderInlineInto(strong, tok.content, options, depth + 1, insideLink);
      appendNode(parent, strong, doc);
    } else if (tok.kind === "strike") {
      const del = domEl(doc, "del");
      renderInlineInto(del, tok.content, options, depth + 1, insideLink);
      appendNode(parent, del, doc);
    } else if (tok.kind === "italic") {
      const em = domEl(doc, "em");
      renderInlineInto(em, tok.content, options, depth + 1, insideLink);
      appendNode(parent, em, doc);
    }

    cursor = tok.endIdx;
  }
}

/* Split a GFM pipe row while respecting escaped pipes, inline backticks, and [[wiki]] spans. */
function splitTableRow(rawLine) {
  let line = String(rawLine || "").trim();
  if (!line.includes("|")) return null;
  if (line.startsWith("|")) line = line.slice(1);
  if (line.endsWith("|") && !line.endsWith("\\|")) line = line.slice(0, -1);

  const cells = [];
  let buf = "";
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (ch === "\\" && line[i + 1] === "|") {
      buf += "|";
      i += 1;
      continue;
    }
    if (ch === "`") {
      let tickLen = 1;
      while (line[i + tickLen] === "`") tickLen += 1;
      const fence = "`".repeat(tickLen);
      const closeIdx = line.indexOf(fence, i + tickLen);
      if (closeIdx !== -1) {
        buf += line.slice(i, closeIdx + tickLen);
        i = closeIdx + tickLen - 1;
        continue;
      }
    }
    if (ch === "[" && line[i + 1] === "[") {
      const closeWiki = line.indexOf("]]", i + 2);
      if (closeWiki !== -1) {
        buf += line.slice(i, closeWiki + 2);
        i = closeWiki + 1;
        continue;
      }
    }
    if (ch === "|") {
      cells.push(buf.trim());
      buf = "";
    } else {
      buf += ch;
    }
  }
  cells.push(buf.trim());
  return cells;
}

function parseTableAlignments(headerLine, sepLine) {
  if (!headerLine || !sepLine) return null;
  const headerCells = splitTableRow(headerLine);
  const sepCells = splitTableRow(sepLine);
  if (!headerCells || !sepCells || !headerCells.length) return null;
  if (headerCells.length !== sepCells.length) return null;
  if (!headerLine.trim().startsWith("|") && headerCells.length < 2) return null;

  const alignments = [];
  for (const rawSep of sepCells) {
    const cleaned = rawSep.trim();
    if (!/^:?-{1,}:?$/.test(cleaned)) return null;
    const left = cleaned.startsWith(":");
    const right = cleaned.endsWith(":");
    if (left && right) alignments.push("center");
    else if (right) alignments.push("right");
    else alignments.push("left");
  }
  return { headerCells, alignments };
}

function renderTableCard(headerCells, alignments, bodyRows, options) {
  const { doc, onCopy } = options;
  const colCount = headerCells.length;

  const thEls = headerCells.map((cellText, idx) => {
    const align = alignments[idx] || "left";
    const th = domEl(doc, "th", { className: `align-${align}` });
    renderInlineInto(th, cellText, options);
    return th;
  });
  const thead = domEl(doc, "thead", {}, [domEl(doc, "tr", {}, thEls)]);

  const bodyRowCellEls = [];
  const trEls = bodyRows.map((rowCells) => {
    const tds = [];
    for (let c = 0; c < colCount; c += 1) {
      const align = alignments[c] || "left";
      const td = domEl(doc, "td", { className: `align-${align}` });
      renderInlineInto(td, rowCells[c] ?? "", options);
      tds.push(td);
    }
    bodyRowCellEls.push(tds);
    return domEl(doc, "tr", {}, tds);
  });
  const tbody = domEl(doc, "tbody", {}, trEls);

  const buildTsv = () => {
    const allRows = [thEls, ...bodyRowCellEls];
    return allRows
      .map((row) =>
        row
          .map((cell) => String(cell.textContent || "").replace(/[\t\r\n]+/g, " ").trim())
          .join("\t")
      )
      .join("\n");
  };

  const copyBtn = domEl(doc, "button", {
    type: "button",
    className: "ai-copy-btn",
    title: "Sao chép bảng dạng TSV để dán vào Excel / Google Sheets",
    text: "📋 Chép TSV/CSV",
  });
  bindCopyButton(copyBtn, "📋 Chép TSV/CSV", buildTsv, onCopy, doc);

  return domEl(doc, "div", { className: "ai-table-card" }, [
    domEl(doc, "div", { className: "ai-table-head" }, [
      domEl(doc, "span", {
        className: "ai-table-meta",
        text: `Bảng dữ liệu · ${bodyRows.length} hàng`,
      }),
      copyBtn,
    ]),
    domEl(doc, "div", { className: "ai-table-scroll" }, [
      domEl(doc, "table", { className: "ai-rich-table" }, [thead, tbody]),
    ]),
  ]);
}

function measureIndent(rawWhitespace) {
  let cols = 0;
  for (const ch of String(rawWhitespace || "")) {
    cols += ch === "\t" ? 2 : 1;
  }
  return cols;
}

function parseListItemLine(line) {
  if (HR_RE.test(line)) return null;
  const m = LIST_ITEM_RE.exec(line);
  if (!m) return null;
  const indent = measureIndent(m[1]);
  const marker = m[2];
  const isOrdered = /^\d+[.)]$/.test(marker);
  const startNum = isOrdered ? parseInt(marker, 10) : 1;
  let content = m[3];
  let isTask = false;
  let checked = false;
  const taskMatch = TASK_BOX_RE.exec(content);
  if (taskMatch) {
    isTask = true;
    checked = taskMatch[1].toLowerCase() === "x";
    content = taskMatch[2];
  }
  return {
    indent,
    type: isOrdered ? "ol" : "ul",
    startNum,
    isTask,
    checked,
    content,
  };
}

function createListContainer(item, doc) {
  const attrs = { className: item.type === "ol" ? "ai-md-ol" : "ai-md-ul" };
  if (item.type === "ol" && Number.isFinite(item.startNum) && item.startNum !== 1) {
    attrs.start = String(item.startNum);
  }
  return domEl(doc, item.type, attrs);
}

function createListItemElement(item, options) {
  const { doc } = options;
  if (item.isTask) {
    const checkbox = domEl(doc, "input", {
      type: "checkbox",
      className: "ai-task-checkbox",
      disabled: true,
      "aria-label": item.checked ? "Đã hoàn thành" : "Chưa hoàn thành",
    });
    if (item.checked) {
      checkbox.checked = true;
      checkbox.setAttribute("checked", "");
    }
    const textWrap = domEl(doc, "span", { className: "ai-task-content" });
    renderInlineInto(textWrap, item.content, options);
    const li = domEl(
      doc,
      "li",
      { className: `ai-md-li ai-task-item${item.checked ? " checked" : ""}` },
      [checkbox, textWrap]
    );
    return { li, textTarget: textWrap };
  }

  const textWrap = domEl(doc, "span", { className: "ai-li-text" });
  renderInlineInto(textWrap, item.content, options);
  const li = domEl(doc, "li", { className: "ai-md-li" }, [textWrap]);
  return { li, textTarget: textWrap };
}

function consumeListBlocks(lines, startIdx, parentContainer, options) {
  const { doc } = options;
  const firstParsed = parseListItemLine(lines[startIdx]);
  if (!firstParsed) return startIdx + 1;

  const firstListEl = createListContainer(firstParsed, doc);
  appendNode(parentContainer, firstListEl, doc);
  const firstEntry = createListItemElement(firstParsed, options);
  appendNode(firstListEl, firstEntry.li, doc);

  const stack = [
    {
      indent: firstParsed.indent,
      type: firstParsed.type,
      listEl: firstListEl,
      lastLi: firstEntry.li,
      lastTextTarget: firstEntry.textTarget,
    },
  ];

  let i = startIdx + 1;
  while (i < lines.length) {
    const line = lines[i];

    /* Handle single blank line inside loose lists when followed by another list item or indented fence. */
    if (!line.trim()) {
      const nextLine = lines[i + 1];
      if (nextLine === undefined) break;
      if (parseListItemLine(nextLine)) {
        i += 1;
        continue;
      }
      const nextFence = FENCE_OPEN_RE.exec(nextLine);
      if (nextFence && measureIndent(nextFence[1]) > stack[0].indent) {
        i += 1;
        continue;
      }
      break;
    }

    /* Handle indented code block nested inside a list item. */
    const fenceMatch = FENCE_OPEN_RE.exec(line);
    if (fenceMatch) {
      const fenceIndent = measureIndent(fenceMatch[1]);
      if (fenceIndent <= stack[0].indent) break;
      const fenceChars = fenceMatch[2];
      const fenceChar = fenceChars[0];
      const fenceLen = fenceChars.length;
      const closeFenceRe = new RegExp(`^\\s*${fenceChar}{${fenceLen},}\\s*$`);
      const codeLines = [];
      i += 1;
      while (i < lines.length && !closeFenceRe.test(lines[i])) {
        const rawCodeLine = lines[i];
        codeLines.push(
          rawCodeLine.startsWith(fenceMatch[1])
            ? rawCodeLine.slice(fenceMatch[1].length)
            : rawCodeLine
        );
        i += 1;
      }
      if (i < lines.length) i += 1;
      const top = stack[stack.length - 1];
      appendNode(top.lastLi, renderCodeCard(fenceMatch[3], codeLines, options), doc);
      continue;
    }

    if (
      HEADING_RE.test(line) ||
      HR_RE.test(line) ||
      BLOCKQUOTE_RE.test(line) ||
      parseTableAlignments(line, lines[i + 1])
    ) {
      break;
    }

    const item = parseListItemLine(line);
    if (item) {
      let top = stack[stack.length - 1];
      if (item.indent > top.indent && top.lastLi) {
        const subList = createListContainer(item, doc);
        appendNode(top.lastLi, subList, doc);
        const created = createListItemElement(item, options);
        appendNode(subList, created.li, doc);
        stack.push({
          indent: item.indent,
          type: item.type,
          listEl: subList,
          lastLi: created.li,
          lastTextTarget: created.textTarget,
        });
      } else {
        while (stack.length > 1 && item.indent < stack[stack.length - 1].indent) {
          if (item.indent <= stack[stack.length - 2].indent) {
            stack.pop();
          } else {
            break;
          }
        }
        top = stack[stack.length - 1];
        if (top.type !== item.type) {
          const replacementList = createListContainer(item, doc);
          const host = stack.length > 1 ? stack[stack.length - 2].lastLi : parentContainer;
          appendNode(host, replacementList, doc);
          top.type = item.type;
          top.listEl = replacementList;
        }
        const created = createListItemElement(item, options);
        appendNode(top.listEl, created.li, doc);
        top.lastLi = created.li;
        top.lastTextTarget = created.textTarget;
      }
      i += 1;
      continue;
    }

    /* Indented continuation line belonging to the current list item. */
    const contIndent = measureIndent((line.match(/^(\s*)/) || ["", ""])[1]);
    if (contIndent > stack[0].indent) {
      const top = stack[stack.length - 1];
      appendNode(top.lastTextTarget, domEl(doc, "br"), doc);
      renderInlineInto(top.lastTextTarget, line.trim(), options);
      i += 1;
      continue;
    }

    break;
  }

  return i;
}

function isSpecialBlockStart(lines, idx) {
  const line = lines[idx];
  if (line === undefined) return false;
  if (!line.trim()) return true;
  if (FENCE_OPEN_RE.test(line)) return true;
  if (HEADING_RE.test(line)) return true;
  if (parseTableAlignments(line, lines[idx + 1])) return true;
  if (HR_RE.test(line)) return true;
  if (BLOCKQUOTE_RE.test(line)) return true;
  if (parseListItemLine(line)) return true;
  return false;
}

function renderBlocksInto(container, lines, options, quoteDepth = 0) {
  const { doc } = options;
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (!line.trim()) {
      i += 1;
      continue;
    }

    /* 1. Fenced Code Card */
    const fenceMatch = FENCE_OPEN_RE.exec(line);
    if (fenceMatch) {
      const fenceChars = fenceMatch[2];
      const fenceChar = fenceChars[0];
      const fenceLen = fenceChars.length;
      const closeRe = new RegExp(`^\\s{0,3}${fenceChar}{${fenceLen},}\\s*$`);
      const codeLines = [];
      i += 1;
      while (i < lines.length && !closeRe.test(lines[i])) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      appendNode(container, renderCodeCard(fenceMatch[3], codeLines, options), doc);
      continue;
    }

    /* 2. GFM Data Table Card */
    const tableSpec = parseTableAlignments(line, lines[i + 1]);
    if (tableSpec) {
      const bodyRows = [];
      i += 2;
      while (i < lines.length) {
        const rowLine = lines[i];
        if (!rowLine.trim() || FENCE_OPEN_RE.test(rowLine) || HEADING_RE.test(rowLine)) break;
        const cells = splitTableRow(rowLine);
        if (!cells) break;
        bodyRows.push(cells);
        i += 1;
      }
      appendNode(
        container,
        renderTableCard(tableSpec.headerCells, tableSpec.alignments, bodyRows, options),
        doc
      );
      continue;
    }

    /* 3. ATX Heading (# .. ######) */
    const headingMatch = HEADING_RE.exec(line);
    if (headingMatch) {
      const level = Math.min(6, Math.max(1, headingMatch[1].length));
      const hEl = domEl(doc, `h${level}`, { className: `ai-md-h ai-md-h${level}` });
      renderInlineInto(hEl, headingMatch[2], options);
      appendNode(container, hEl, doc);
      i += 1;
      continue;
    }

    /* 4. Horizontal Divider (---, ***, ___) */
    if (HR_RE.test(line)) {
      appendNode(container, domEl(doc, "hr", { className: "ai-md-hr" }), doc);
      i += 1;
      continue;
    }

    /* 5. Blockquote & GitHub-style Callout Card (> [!NOTE], > [!TIP], ...) */
    if (BLOCKQUOTE_RE.test(line) && quoteDepth < 5) {
      const quoteLines = [];
      while (i < lines.length) {
        const bq = BLOCKQUOTE_RE.exec(lines[i]);
        if (!bq) break;
        quoteLines.push(bq[1]);
        i += 1;
      }

      const calloutMatch = quoteLines.length ? CALLOUT_TAG_RE.exec(quoteLines[0].trim()) : null;
      if (calloutMatch) {
        const kind = calloutMatch[1].toLowerCase();
        const meta = CALLOUT_META[kind] || CALLOUT_META.note;
        const inlineRemainder = (calloutMatch[2] || "").trim();
        const innerLines = inlineRemainder
          ? [inlineRemainder, ...quoteLines.slice(1)]
          : quoteLines.slice(1);

        const bodyEl = domEl(doc, "div", { className: "ai-callout-body" });
        if (innerLines.length) {
          renderBlocksInto(bodyEl, innerLines, options, quoteDepth + 1);
        }

        const calloutEl = domEl(
          doc,
          "div",
          {
            className: `ai-callout ${kind}`,
            "data-callout": kind,
            role: "note",
          },
          [
            domEl(doc, "div", { className: "ai-callout-head" }, [
              domEl(doc, "span", { className: "ai-callout-icon", text: meta.icon }),
              domEl(doc, "span", { className: "ai-callout-title", text: meta.label }),
            ]),
            bodyEl,
          ]
        );
        appendNode(container, calloutEl, doc);
      } else {
        const quoteEl = domEl(doc, "blockquote", { className: "ai-md-quote" });
        renderBlocksInto(quoteEl, quoteLines, options, quoteDepth + 1);
        appendNode(container, quoteEl, doc);
      }
      continue;
    }

    /* 6. Unordered, Ordered, Nested & Task Lists */
    if (parseListItemLine(line)) {
      i = consumeListBlocks(lines, i, container, options);
      continue;
    }

    /* 7. Paragraph (preserving single line breaks inside chat paragraphs) */
    const paraLines = [line];
    i += 1;
    while (i < lines.length && !isSpecialBlockStart(lines, i)) {
      paraLines.push(lines[i]);
      i += 1;
    }

    const pEl = domEl(doc, "p", { className: "ai-md-p" });
    for (let pIdx = 0; pIdx < paraLines.length; pIdx += 1) {
      if (pIdx > 0) appendNode(pEl, domEl(doc, "br"), doc);
      renderInlineInto(pEl, paraLines[pIdx], options);
    }
    appendNode(container, pEl, doc);
  }
}

export function renderRichMarkdown(markdownText, options = {}) {
  const doc = options.doc || globalThis.document;
  if (!doc || typeof doc.createElement !== "function") {
    throw new Error("renderRichMarkdown requires a valid DOM document");
  }

  const root = domEl(doc, "div", { className: "ai-rich-body" });
  const normalized = String(markdownText ?? "").replace(/\r\n?/g, "\n");
  if (!normalized.trim()) {
    if (normalized) appendNode(root, normalized, doc);
    return root;
  }

  const repoNodes = Array.isArray(options.nodes) ? options.nodes : [];
  const entityLexicon = Array.isArray(options.entityLexicon) ? options.entityLexicon : null;
  let autoMentionMatcher = options.autoMentionMatcher || null;
  if (
    !autoMentionMatcher &&
    options.disableAutoMentions !== true &&
    (repoNodes.length > 0 || (entityLexicon && entityLexicon.length > 0))
  ) {
    autoMentionMatcher = buildLexiconMatcher(
      repoNodes,
      entityLexicon,
      options.excludeNodeId || null
    );
  }

  const ctx = {
    doc,
    nodes: repoNodes,
    referencedNodes: Array.isArray(options.referencedNodes) ? options.referencedNodes : [],
    onJumpToNode: typeof options.onJumpToNode === "function" ? options.onJumpToNode : null,
    onCopy: typeof options.onCopy === "function" ? options.onCopy : null,
    autoMentionMatcher,
    onMissingWikiNode: options.onMissingWikiNode,
    onMentionHover: typeof options.onMentionHover === "function" ? options.onMentionHover : null,
    onMentionLeave: typeof options.onMentionLeave === "function" ? options.onMentionLeave : null,
  };

  renderBlocksInto(root, normalized.split("\n"), ctx, 0);
  return root;
}
