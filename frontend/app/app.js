/* Main baseline UI controller for Knowledge Orbit (Auth, Workspace 2D/3D, Obsidian UX, Peek/Sheet, Context Menu, Community, Admin). */

import { api, clearTokens, consumeOAuthFragment, getAccessToken, setTokens } from "./api.js";
import { KnowledgeGraphEngine, NODE_SIZE_PERCENT } from "./graph.js?v=directed-edges-1";
import { createAiPanel } from "./ai_panel.js";
import {
  createAccountModalController,
  createAdminDockerConfigController,
  createImportExportController,
} from "./account_io.js";
import {
  appendTextWithMentions,
  buildLexiconMatcher,
  registerMentionPeekHandlers,
} from "./markdown_renderer.js";

const $ = (id) => document.getElementById(id);

const UI_PREF_STYLE_KEY = "knn_ui_graph_style";
const UI_PREF_SCALE_KEY = "knn_ui_node_scale";
const UI_PREF_LABELS_KEY = "knn_ui_show_node_labels";
const UI_PREF_FLOAT_ON_KEY = "knn_ui_float_enabled";
const UI_PREF_FLOAT_PWR_KEY = "knn_ui_float_power";
const UI_PREF_NODELIST_COLLAPSED_KEY = "knn_ui_nodelist_collapsed";
const UI_PREF_CATLIST_COLLAPSED_KEY = "knn_ui_catlist_collapsed";

const state = {
  localAdminConfigEnabled: false,
  serverUnreachable: false,
  user: null,
  view: "workspace",
  adminTab: "overview",
  adminMonitorRange: "7d",
  myRepos: [],
  activeRepoId: null,
  snapshot: null,
  activeNodeId: null,
  nodeEditMode: false,
  linkEditMode: false,
  sheetNodeId: null,
  sheetEditMode: false,
  authMode: "login",
  pendingEmail: "",
  editorSubmit: null,
};

let peekOverCard = false;
let peekCloseTimer = null;

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "className") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
    else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, String(v));
  }
  for (const c of children) if (c !== null && c !== undefined) node.append(c);
  return node;
}

let toastTimer = null;
function toast(message) {
  const box = $("toast");
  box.textContent = message;
  box.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.add("hidden"), 4200);
}

function parseCsv(raw) {
  return String(raw || "").split(",").map((s) => s.trim()).filter(Boolean);
}

async function copyTextToClipboard(text) {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.append(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
}

function buildCodeAnchorsSection(node) {
  const meta = node?.metadata && typeof node.metadata === "object" ? node.metadata : null;
  if (!meta) return null;

  const nodeType = typeof meta.node_type === "string" ? meta.node_type.trim() : "";
  const files = Array.isArray(meta.files)
    ? meta.files.map((f) => String(f || "").trim()).filter(Boolean)
    : [];
  const symbols = Array.isArray(meta.symbols)
    ? meta.symbols.map((s) => String(s || "").trim()).filter(Boolean)
    : [];
  const commitSha = typeof meta.commit_sha === "string" ? meta.commit_sha.trim() : "";

  if (!nodeType && !files.length && !symbols.length && !commitSha) return null;

  const chips = [];
  const makeChip = (cls, label, copyValue, toastLabel) =>
    el("button", {
      type: "button",
      className: `code-anchor-chip ${cls}`,
      text: label,
      title: `Bấm để sao chép: ${copyValue}`,
      onClick: async () => {
        try {
          await copyTextToClipboard(copyValue);
          toast(`Đã sao chép ${toastLabel}: ${copyValue}`);
        } catch {
          toast("Không thể sao chép tự động.");
        }
      },
    });

  if (nodeType) {
    chips.push(makeChip("type", `🏷 ${nodeType}`, nodeType, "loại Node"));
  }
  for (const fp of files) {
    chips.push(makeChip("file", `📄 ${fp}`, fp, "đường dẫn file"));
  }
  for (const sym of symbols) {
    chips.push(makeChip("symbol", `⚙ ${sym}`, sym, "symbol"));
  }
  if (commitSha) {
    chips.push(makeChip("commit", `🔀 ${commitSha.slice(0, 12)}`, commitSha, "commit SHA"));
  }

  return el("div", { className: "code-anchor-section" }, [
    el("div", { className: "sheet-h", style: "margin-top:0", text: "🔗 Mã nguồn gắn kết (Code Anchors)" }),
    el("div", { className: "code-anchor-list" }, chips),
  ]);
}

function formatDateTime(raw) {
  if (!raw) return "—";
  const dt = new Date(raw);
  if (Number.isNaN(dt.getTime())) return String(raw);
  return dt.toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function normalizeRefKey(raw) {
  return String(raw || "").trim().replace(/\s+/g, " ").toLocaleLowerCase("vi");
}

function findNodeByRefName(rawName) {
  const key = normalizeRefKey(rawName);
  const nodes = state.snapshot?.nodes || [];
  if (!key || !nodes.length) return null;
  const exact = nodes.find((n) => normalizeRefKey(n.name) === key);
  if (exact) return exact;
  const aliasMatches = nodes.filter((n) => (n.aliases || []).some((a) => normalizeRefKey(a) === key));
  return aliasMatches.length === 1 ? aliasMatches[0] : null;
}

function notifyNodeSaved(saved, fallbackName) {
  if (saved?.created_nodes?.length) {
    const names = saved.created_nodes.map((n) => n.name).join(", ");
    toast(`Đã tạo và liên kết Node mới: ${names}`);
  } else {
    toast(`Đã lưu Node "${saved?.name || fallbackName}".`);
  }
}

const graph = new KnowledgeGraphEngine({
  cv3d: $("cv3d"),
  cv2d: $("cv2d"),
  onZoomChange: percent => { $("zoomPercent").textContent = `${percent}%`; },
  onSelectNode: (nodeId) => {
    if (nodeId === graph.centerId) openNodeSheet(nodeId);
    else selectNode(nodeId);
  },
  onHoverNode: (nodeId, pos, forceHide) => handleHoverPeek(nodeId, pos, forceHide),
  onContextMenu: (info) => openContextMenu(info),
  onStatsChange: (stats) => {
    $("degreeStat").textContent = stats.degree;
    $("reachStat").textContent = stats.reach2;
    $("componentStat").textContent = stats.componentSize;
    $("externalStat").textContent = stats.externalCount;
    $("countTag").textContent = `${stats.inSphere} node trong cụm chính · tối đa 5 tầng`;
    $("componentTag").textContent = `Cụm hiện tại: ${stats.componentSize} node`;
    $("externalTag").textContent = `Ngoài cụm: ${stats.externalCount} node`;
  },
});

const aiPanel = createAiPanel({
  containerEl: $("aiDrawer"),
  api,
  toast,
  getState: () => state,
  onJumpToNode: (nodeId) => {
    if (!nodeId) return;
    if (state.view !== "workspace") setView("workspace");
    selectNode(nodeId);
  },
  onRepoMutated: async () => {
    if (state.activeRepoId) {
      await loadReposAndInitialSnapshot(state.activeRepoId, state.activeNodeId);
    }
  },
});

const ioModal = createImportExportController({
  dialogEl: $("ioDialog"),
  api,
  toast,
  getState: () => state,
  onRepoMutated: async () => {
    if (state.activeRepoId) {
      await loadReposAndInitialSnapshot(state.activeRepoId, state.activeNodeId);
    }
  },
});

const accountModal = createAccountModalController({
  dialogEl: $("accountDialog"),
  api,
  toast,
  getState: () => state,
  onUserUpdated: (updated) => {
    state.user = updated;
    renderUserHeader();
  },
});

const adminDockerConfig = createAdminDockerConfigController({
  containerEl: $("adminDockerConfigRoot"),
  api,
  toast,
  onConfigSaved: async () => {
    await aiPanel.refreshModels();
  },
  onUnavailable: () => {
    state.localAdminConfigEnabled = false;
    updateAdminDockerTabVisibility();
    if (state.adminTab === "docker") setAdminTab("overview");
  },
});

/* --- UI SETTINGS POPOVER (STYLE, NODE SCALE, FLOAT) --- */
function closeUiSettings() {
  $("uiSettingsPopover").classList.add("hidden");
  $("uiSettingsBtn").setAttribute("aria-expanded", "false");
}

function applyGraphStyle(style, { persist = true } = {}) {
  const normalized = style === "obsidian" ? "obsidian" : "orbit";
  if (typeof graph.setGraphStyle === "function") graph.setGraphStyle(normalized);
  document.querySelectorAll("[data-graph-style]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.graphStyle === normalized);
  });
  if (persist) localStorage.setItem(UI_PREF_STYLE_KEY, normalized);
}

function applyNodeScale(percentVal, { persist = true } = {}) {
  const pct = Math.max(NODE_SIZE_PERCENT.min, Math.min(NODE_SIZE_PERCENT.max, Number(percentVal) || 100));
  $("nodeScaleRange").value = String(pct);
  $("nodeScaleValue").textContent = `${pct}%`;
  if (typeof graph.setNodeScale === "function") graph.setNodeScale(pct / 100);
  if (persist) localStorage.setItem(UI_PREF_SCALE_KEY, String(pct));
}

function applyFloatSettings(enabled, percentVal, { persist = true } = {}) {
  const on = Boolean(enabled);
  const pct = Math.max(0, Math.min(100, Number.isFinite(Number(percentVal)) ? Number(percentVal) : 35));
  $("floatToggle").checked = on;
  $("floatPower").value = String(pct);
  $("floatValue").textContent = `${pct}%`;
  graph.setFloat(on, pct / 100);
  if (persist) {
    localStorage.setItem(UI_PREF_FLOAT_ON_KEY, on ? "1" : "0");
    localStorage.setItem(UI_PREF_FLOAT_PWR_KEY, String(pct));
  }
}

function setCollapsibleSection(btnId, bodyId, sectionId, collapsed, labelText, storageKey = null, persist = true) {
  const btn = $(btnId);
  const body = $(bodyId);
  const sec = $(sectionId);
  const isCollapsed = Boolean(collapsed);
  if (btn) {
    btn.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
    btn.textContent = isCollapsed ? "▸ Mở rộng" : "▾ Thu gọn";
    btn.title = isCollapsed ? `Mở rộng ${labelText}` : `Thu gọn ${labelText}`;
  }
  if (body) body.classList.toggle("collapsed", isCollapsed);
  if (sec) sec.classList.toggle("collapsed", isCollapsed);
  if (persist && storageKey) localStorage.setItem(storageKey, isCollapsed ? "1" : "0");
}

function initCollapsibleSections() {
  const nodeCollapsed = localStorage.getItem(UI_PREF_NODELIST_COLLAPSED_KEY) === "1";
  const catCollapsed = localStorage.getItem(UI_PREF_CATLIST_COLLAPSED_KEY) === "1";
  setCollapsibleSection("toggleNodeListBtn", "nodeListBody", "nodeListSection", nodeCollapsed, "danh sách Node", UI_PREF_NODELIST_COLLAPSED_KEY, false);
  setCollapsibleSection("toggleCatListBtn", "catList", "catListSection", catCollapsed, "chú giải màu Category", UI_PREF_CATLIST_COLLAPSED_KEY, false);
}

function initUiSettings() {
  const savedStyle = localStorage.getItem(UI_PREF_STYLE_KEY) || "orbit";
  const savedScale = localStorage.getItem(UI_PREF_SCALE_KEY);
  const savedFloatOn = localStorage.getItem(UI_PREF_FLOAT_ON_KEY);
  const savedFloatPwr = localStorage.getItem(UI_PREF_FLOAT_PWR_KEY);

  applyGraphStyle(savedStyle, { persist: false });
  $("nodeLabelsToggle").checked = localStorage.getItem(UI_PREF_LABELS_KEY) !== "0";
  graph.setShowLabels($("nodeLabelsToggle").checked);
  $("nodeScaleRange").min = NODE_SIZE_PERCENT.min;
  $("nodeScaleRange").max = NODE_SIZE_PERCENT.max;
  applyNodeScale(savedScale !== null ? Number(savedScale) : 100, { persist: false });
  applyFloatSettings(
    savedFloatOn !== null ? savedFloatOn === "1" : true,
    savedFloatPwr !== null ? Number(savedFloatPwr) : 35,
    { persist: false }
  );
  initCollapsibleSections();
}

/* --- NON-OVERLAPPING HOVER PEEK CARD (GRAPH NODES & INLINE [[REFS]]) --- */
function hidePeek(force = false) {
  if (!force && peekOverCard) return;
  $("nodePeek").classList.remove("shown");
}

function populateNodePeek(node) {
  $("peekCategory").textContent = (node.categories || []).join(" · ") || "Chưa phân loại";
  $("peekTitle").textContent = node.name;
  $("peekBrief").textContent = node.brief || "Chưa có tóm tắt ngắn.";
  $("peekDetailBtn").onclick = () => openNodeSheet(node.id);
  $("peekFocusBtn").onclick = () => {
    selectNode(node.id);
    hidePeek(true);
    if ($("nodeSheet").classList.contains("open")) closeNodeSheet();
  };
}

function positionNodePeekNearRect(targetRect, gap = 12) {
  const peek = $("nodePeek");
  peek.style.position = "fixed";
  peek.style.zIndex = "90";
  peek.classList.add("shown");

  const w = window.innerWidth;
  const h = window.innerHeight;
  const cardW = Math.min(peek.offsetWidth || 290, Math.max(180, w - 16));
  const cardH = Math.min(peek.offsetHeight || 150, Math.max(100, h - 16));
  const cx = (targetRect.left + targetRect.right) / 2;
  const cy = (targetRect.top + targetRect.bottom) / 2;

  let x;
  let y;
  if (targetRect.right + gap + cardW + 8 <= w) {
    x = targetRect.right + gap;
    y = cy - cardH / 2;
  } else if (targetRect.left - gap - cardW >= 8) {
    x = targetRect.left - gap - cardW;
    y = cy - cardH / 2;
  } else if (targetRect.top - gap - cardH >= 8) {
    x = cx - cardW / 2;
    y = targetRect.top - gap - cardH;
  } else if (targetRect.bottom + gap + cardH + 8 <= h) {
    x = cx - cardW / 2;
    y = targetRect.bottom + gap;
  } else {
    x = cx - cardW / 2;
    y = cy >= h / 2 ? Math.max(8, targetRect.top - gap - cardH) : Math.min(h - cardH - 8, targetRect.bottom + gap);
  }
  x = Math.max(8, Math.min(x, Math.max(8, w - cardW - 8)));
  y = Math.max(8, Math.min(y, Math.max(8, h - cardH - 8)));
  peek.style.left = `${x}px`;
  peek.style.top = `${y}px`;
}

function handleHoverPeek(nodeId, pos, forceHide) {
  if (forceHide || $("nodeSheet").classList.contains("open")) {
    clearTimeout(peekCloseTimer);
    hidePeek(true);
    return;
  }
  if (!nodeId || !pos || !state.snapshot) {
    clearTimeout(peekCloseTimer);
    peekCloseTimer = setTimeout(() => hidePeek(false), 220);
    return;
  }
  const node = state.snapshot.nodes.find((n) => n.id === nodeId);
  if (!node) return hidePeek(true);
  clearTimeout(peekCloseTimer);
  peekOverCard = false;

  populateNodePeek(node);
  const vpRect = $("viewport").getBoundingClientRect();
  const screenX = vpRect.left + pos.x;
  const screenY = vpRect.top + pos.y;
  positionNodePeekNearRect(
    { left: screenX - 24, right: screenX + 24, top: screenY - 24, bottom: screenY + 24 },
    24
  );
}

function showRefHoverPeek(node, refEl) {
  clearTimeout(peekCloseTimer);
  peekOverCard = false;
  populateNodePeek(node);
  positionNodePeekNearRect(refEl.getBoundingClientRect(), 10);
}

$("nodePeek").addEventListener("pointerenter", () => { peekOverCard = true; clearTimeout(peekCloseTimer); });
$("nodePeek").addEventListener("pointerleave", () => { peekOverCard = false; peekCloseTimer = setTimeout(() => hidePeek(true), 120); });

registerMentionPeekHandlers({
  onHoverStart: (node, elRef) => showRefHoverPeek(node, elRef),
  onHoverEnd: () => {
    clearTimeout(peekCloseTimer);
    peekCloseTimer = setTimeout(() => hidePeek(false), 220);
  },
});

/* --- OBSIDIAN-STYLE [[NODE NAME]] & AUTO ENTITY MENTION RENDERER (SAFE DOM ONLY) --- */
function renderDescriptionWithRefs(container, text, fallbackText = "", { excludeNodeId = null } = {}) {
  container.replaceChildren();
  const src = String(text || "");
  if (!src.trim()) {
    if (fallbackText) container.textContent = fallbackText;
    return;
  }

  const matcher = buildLexiconMatcher(
    state.snapshot?.nodes || [],
    state.snapshot?.entity_lexicon || null,
    excludeNodeId
  );
  const mentionHandlers = {
    onHoverStart: (targetNode, spanEl) => showRefHoverPeek(targetNode, spanEl),
    onHoverEnd: () => {
      clearTimeout(peekCloseTimer);
      peekCloseTimer = setTimeout(() => hidePeek(false), 220);
    },
    onClick: (targetNode) => {
      if (!targetNode?.id) return;
      hidePeek(true);
      selectNode(targetNode.id);
      if ($("nodeSheet").classList.contains("open")) closeNodeSheet();
    },
  };

  /* Skip fenced code blocks and inline code spans while parsing [[wiki]] refs. */
  const tokenRegex = /```[\s\S]*?```|`[^`\r\n]+`|\[\[([^\[\]\r\n]+?)\]\]/g;
  let lastIndex = 0;
  let match;
  while ((match = tokenRegex.exec(src)) !== null) {
    if (match.index > lastIndex) {
      appendTextWithMentions(container, src.slice(lastIndex, match.index), matcher, mentionHandlers, document);
    }

    if (match[1] === undefined) {
      container.append(document.createTextNode(match[0]));
      lastIndex = tokenRegex.lastIndex;
      continue;
    }

    const refLabel = match[1].trim();
    const target = findNodeByRefName(refLabel);
    const span = el("span", {
      className: `ref-link${target ? "" : " unresolved"}`,
      tabindex: "0",
      role: "link",
      text: refLabel,
      title: target ? `Mở Node: ${target.name}` : `Node "${refLabel}" chưa có trong kho`,
    });

    const activateRef = (e) => {
      e.preventDefault();
      if (target) {
        hidePeek(true);
        selectNode(target.id);
        if ($("nodeSheet").classList.contains("open")) closeNodeSheet();
      } else {
        toast(`Không tìm thấy Node "${refLabel}" trong kho hiện tại.`);
      }
    };

    span.addEventListener("click", activateRef);
    span.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") activateRef(e);
    });
    if (target) {
      span.addEventListener("mouseover", () => showRefHoverPeek(target, span));
      span.addEventListener("mouseout", () => {
        clearTimeout(peekCloseTimer);
        peekCloseTimer = setTimeout(() => hidePeek(false), 220);
      });
    }

    container.append(span);
    lastIndex = tokenRegex.lastIndex;
  }

  if (lastIndex < src.length) {
    appendTextWithMentions(container, src.slice(lastIndex), matcher, mentionHandlers, document);
  }
}

/* --- OBSIDIAN-STYLE @ MENTION AUTOCOMPLETE CONTROLLER --- */
const mentionState = {
  textarea: null,
  startIdx: 0,
  endIdx: 0,
  query: "",
  items: [],
  activeIdx: 0,
};

function closeMentionMenu() {
  const menu = $("mentionMenu");
  if (!menu) return;
  menu.classList.add("hidden");
  menu.replaceChildren();
  if (menu.parentElement !== document.body) document.body.append(menu);
  mentionState.textarea = null;
  mentionState.items = [];
  mentionState.activeIdx = 0;
}

function buildHighlightedName(name, query) {
  const frag = document.createDocumentFragment();
  if (!query) {
    frag.append(document.createTextNode(name));
    return frag;
  }
  const lowerName = name.toLocaleLowerCase("vi");
  const idx = lowerName.indexOf(query);
  if (idx < 0) {
    frag.append(document.createTextNode(name));
    return frag;
  }
  if (idx > 0) frag.append(document.createTextNode(name.slice(0, idx)));
  frag.append(el("strong", { text: name.slice(idx, idx + query.length) }));
  if (idx + query.length < name.length) frag.append(document.createTextNode(name.slice(idx + query.length)));
  return frag;
}

function pickMentionItem(item) {
  const ta = mentionState.textarea;
  if (!ta || !item) return;
  const before = ta.value.slice(0, mentionState.startIdx);
  const after = ta.value.slice(mentionState.endIdx);
  const inserted = `[[${item.name}]]`;
  ta.value = before + inserted + after;
  const cursor = before.length + inserted.length;
  ta.focus();
  ta.setSelectionRange(cursor, cursor);
  closeMentionMenu();
}

function renderMentionMenu() {
  const menu = $("mentionMenu");
  const ta = mentionState.textarea;
  if (!menu || !ta || !mentionState.items.length) {
    closeMentionMenu();
    return;
  }

  // Keep menu in top layer when triggered from inside an open <dialog>.
  const hostDialog = ta.closest("dialog[open]");
  const desiredParent = hostDialog || document.body;
  if (menu.parentElement !== desiredParent) desiredParent.append(menu);

  menu.replaceChildren();
  mentionState.items.forEach((node, idx) => {
    const titleEl = el("div", { className: "mention-title" }, [buildHighlightedName(node.name, mentionState.query)]);
    const catText = (node.categories || []).join(" · ") || "Chưa phân loại";
    const row = el("button", {
      type: "button",
      role: "option",
      className: `mention-item${idx === mentionState.activeIdx ? " active" : ""}`,
    }, [
      titleEl,
      el("div", { className: "mention-sub", text: catText }),
    ]);
    row.addEventListener("mousedown", (e) => {
      e.preventDefault();
      pickMentionItem(node);
    });
    row.addEventListener("mouseenter", () => {
      mentionState.activeIdx = idx;
      menu.querySelectorAll(".mention-item").forEach((elItem, i) => {
        elItem.classList.toggle("active", i === idx);
      });
    });
    menu.append(row);
  });

  menu.style.position = "fixed";
  menu.classList.remove("hidden");

  const rect = ta.getBoundingClientRect();
  const menuW = Math.max(menu.offsetWidth || 260, Math.min(340, rect.width));
  const menuH = menu.offsetHeight || 180;
  let left = Math.min(rect.left, window.innerWidth - menuW - 10);
  left = Math.max(8, left);
  let top = rect.bottom + 4;
  if (top + menuH + 8 > window.innerHeight && rect.top - menuH - 4 >= 8) {
    top = rect.top - menuH - 4;
  } else {
    top = Math.max(8, Math.min(top, window.innerHeight - menuH - 8));
  }
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;

  const activeEl = menu.querySelector(".mention-item.active");
  if (activeEl) activeEl.scrollIntoView({ block: "nearest" });
}

function updateMentionForTextarea(ta, getExcludedNodeId) {
  const pos = ta.selectionStart;
  if (pos === null || pos === undefined || pos !== ta.selectionEnd) {
    closeMentionMenu();
    return;
  }
  const textBefore = ta.value.slice(0, pos);
  const match = /(^|[\s([{"'.,;:!?-])@([^@\r\n\[\]()]*)$/.exec(textBefore);
  if (!match) {
    if (mentionState.textarea === ta) closeMentionMenu();
    return;
  }

  const startIdx = match.index + match[1].length;
  const query = match[2].trim().toLocaleLowerCase("vi");
  const excludedId = typeof getExcludedNodeId === "function" ? getExcludedNodeId() : null;
  const nodes = (state.snapshot?.nodes || []).filter((n) => n.id !== excludedId);

  const matched = nodes
    .filter((n) => {
      if (!query) return true;
      return (
        n.name.toLocaleLowerCase("vi").includes(query) ||
        (n.aliases || []).some((a) => a.toLocaleLowerCase("vi").includes(query)) ||
        (n.categories || []).some((c) => c.toLocaleLowerCase("vi").includes(query))
      );
    })
    .sort((a, b) => {
      if (query) {
        const aStarts = a.name.toLocaleLowerCase("vi").startsWith(query) ? 0 : 1;
        const bStarts = b.name.toLocaleLowerCase("vi").startsWith(query) ? 0 : 1;
        if (aStarts !== bStarts) return aStarts - bStarts;
      }
      return a.name.localeCompare(b.name, "vi");
    })
    .slice(0, 12);

  if (!matched.length) {
    if (mentionState.textarea === ta) closeMentionMenu();
    return;
  }

  mentionState.textarea = ta;
  mentionState.startIdx = startIdx;
  mentionState.endIdx = pos;
  mentionState.query = query;
  mentionState.items = matched;
  mentionState.activeIdx = 0;
  renderMentionMenu();
}

function attachMentionAutocomplete(ta, getExcludedNodeId = null) {
  if (!ta || ta.dataset.mentionAttached === "1") return;
  ta.dataset.mentionAttached = "1";

  ta.addEventListener("input", () => updateMentionForTextarea(ta, getExcludedNodeId));
  ta.addEventListener("click", () => updateMentionForTextarea(ta, getExcludedNodeId));
  ta.addEventListener("blur", () => {
    setTimeout(() => {
      if (mentionState.textarea === ta) closeMentionMenu();
    }, 120);
  });
  ta.addEventListener("keydown", (e) => {
    if (mentionState.textarea !== ta || !mentionState.items.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      mentionState.activeIdx = (mentionState.activeIdx + 1) % mentionState.items.length;
      renderMentionMenu();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      mentionState.activeIdx = (mentionState.activeIdx - 1 + mentionState.items.length) % mentionState.items.length;
      renderMentionMenu();
    } else if (e.key === "Enter" || e.key === "Tab") {
      e.preventDefault();
      pickMentionItem(mentionState.items[mentionState.activeIdx]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      closeMentionMenu();
    }
  });
}

/* --- MOBILE SLIDE-IN DRAWERS (<= 960px) --- */
const MOBILE_DRAWER_MQ = window.matchMedia("(max-width: 960px)");

const mobileToolsBtn = $("mobileToolsBtn");
function closeMobileTools() {
  mobileToolsBtn.setAttribute("aria-expanded", "false");
}
mobileToolsBtn.addEventListener("click", () => {
  mobileToolsBtn.setAttribute("aria-expanded", String(mobileToolsBtn.getAttribute("aria-expanded") !== "true"));
});
document.addEventListener("click", (event) => {
  if (!mobileToolsBtn.contains(event.target)) closeMobileTools();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && mobileToolsBtn.getAttribute("aria-expanded") === "true") {
    closeMobileTools();
    mobileToolsBtn.focus();
  }
});
MOBILE_DRAWER_MQ.addEventListener("change", closeMobileTools);

function isMobileDrawerMode() {
  return MOBILE_DRAWER_MQ.matches;
}

function closeMobileDrawers() {
  const left = $("leftPanel");
  const right = $("rightPanel");
  const backdrop = $("mobileBackdrop");
  if (left) left.classList.remove("mobile-open");
  if (right) right.classList.remove("mobile-open");
  if (backdrop) {
    backdrop.classList.remove("open");
    backdrop.setAttribute("aria-hidden", "true");
  }
  const leftBtn = $("mobileLeftToggleBtn");
  const rightBtn = $("mobileRightToggleBtn");
  if (leftBtn) leftBtn.setAttribute("aria-expanded", "false");
  if (rightBtn) rightBtn.setAttribute("aria-expanded", "false");
}

function openMobileDrawer(side) {
  if (!isMobileDrawerMode()) return;
  closeUiSettings();
  closeContextMenu();
  hidePeek(true);
  const left = $("leftPanel");
  const right = $("rightPanel");
  const backdrop = $("mobileBackdrop");
  const openLeft = side === "left";
  const openRight = side === "right";
  if (left) left.classList.toggle("mobile-open", openLeft);
  if (right) right.classList.toggle("mobile-open", openRight);
  if (backdrop) {
    backdrop.classList.toggle("open", openLeft || openRight);
    backdrop.setAttribute("aria-hidden", openLeft || openRight ? "false" : "true");
  }
  const leftBtn = $("mobileLeftToggleBtn");
  const rightBtn = $("mobileRightToggleBtn");
  if (leftBtn) leftBtn.setAttribute("aria-expanded", openLeft ? "true" : "false");
  if (rightBtn) rightBtn.setAttribute("aria-expanded", openRight ? "true" : "false");
}

function toggleMobileDrawer(side) {
  const panel = side === "left" ? $("leftPanel") : $("rightPanel");
  if (panel?.classList.contains("mobile-open")) closeMobileDrawers();
  else openMobileDrawer(side);
}

/* --- SLIDE-UP NODE DETAIL SHEET --- */
function openNodeSheet(nodeId, { startEdit = false } = {}) {
  const node = state.snapshot?.nodes.find((n) => n.id === nodeId);
  if (!node) return;
  const editable = Boolean(state.snapshot?.repository?.editable);
  state.sheetNodeId = nodeId;
  state.sheetEditMode = Boolean(startEdit && editable);
  closeMobileDrawers();
  clearTimeout(peekCloseTimer);
  peekOverCard = false;
  hidePeek(true);
  renderNodeSheet();
  $("sheetBackdrop").classList.add("open");
  $("nodeSheet").classList.add("open");
  $("nodeSheet").setAttribute("aria-hidden", "false");
  if (state.sheetEditMode) $("sheetNameEdit").focus();
}

function getEdgesForNode(nodeId) {
  const edges = state.snapshot?.edges || [];
  const list = [];
  for (const e of edges) {
    if (e.node_a_id === nodeId || e.node_b_id === nodeId) {
      list.push({
        id: e.id || "",
        a: e.node_a_id,
        b: e.node_b_id,
        directed: Boolean(e.is_directed),
        relation: String(e.relation_type || "related").trim() || "related",
        source: e.source || "manual",
      });
    }
  }
  return list;
}

function buildEdgeConnectionButton(edge, nodeId, peerNode, { className = "edge-conn-item", onClick } = {}) {
  const isOutgoing = edge.directed && edge.a === nodeId;
  const isIncoming = edge.directed && edge.b === nodeId;
  const glyph = isOutgoing ? "→" : isIncoming ? "←" : "↔";
  const glyphClass = isOutgoing ? "outgoing" : isIncoming ? "incoming" : "undirected";
  const showRelation = edge.directed || (edge.relation && edge.relation !== "related");
  const titleText = isOutgoing
    ? `Đi ra (${edge.relation}) → ${peerNode.name}`
    : isIncoming
      ? `Đi vào (${edge.relation}) ← ${peerNode.name}`
      : showRelation
        ? `Hai chiều (${edge.relation}) ↔ ${peerNode.name}`
        : `Liên kết ↔ ${peerNode.name}`;

  const children = [
    el("span", { className: `edge-dir-glyph ${glyphClass}`, text: glyph, "aria-hidden": "true" }),
    showRelation ? el("span", { className: "edge-rel-badge", text: edge.relation }) : null,
    el("i", { className: "dot", style: `background:${graph.getNodeColor(peerNode)}` }),
    el("span", { className: "edge-conn-name", text: peerNode.name }),
  ];

  return el("button", {
    type: "button",
    className,
    title: titleText,
    onClick,
  }, children);
}

function renderSheetConnections(node, editable) {
  const wrap = $("sheetConnections");
  if (!wrap) return;
  wrap.replaceChildren();

  const repo = state.snapshot?.repository;
  const nodes = state.snapshot?.nodes || [];
  const nodeMap = new Map(nodes.map((n) => [n.id, n]));
  const incidentEdges = getEdgesForNode(node.id)
    .map((edge) => {
      const peerId = edge.a === node.id ? edge.b : edge.a;
      const peerNode = nodeMap.get(peerId);
      return peerNode ? { edge, peerNode } : null;
    })
    .filter(Boolean)
    .sort((x, y) => {
      const dirRank = (item) => (item.edge.directed ? (item.edge.a === node.id ? 0 : 1) : 2);
      const r = dirRank(x) - dirRank(y);
      if (r !== 0) return r;
      return x.peerNode.name.localeCompare(y.peerNode.name, "vi");
    });

  const heading = el("div", { className: "sheet-links-heading" }, [
    el("div", { className: "sheet-h", text: `Liên kết (${incidentEdges.length})` }),
  ]);
  if (editable) heading.append(el("button", {
    type: "button",
    className: "btn small",
    text: "Chỉnh sửa liên kết",
    onClick: () => { closeNodeSheet(); editNodeLinks(node); },
  }));
  wrap.append(heading);

  const listEl = el("div", { className: "edge-conn-list" });
  if (!incidentEdges.length) {
    listEl.append(el("div", { className: "tiny", text: "Chưa có liên kết nào." }));
  } else {
    for (const { edge, peerNode } of incidentEdges) {
      listEl.append(buildEdgeConnectionButton(edge, node.id, peerNode, {
        className: "edge-conn-item",
        onClick: () => {
          selectNode(peerNode.id);
          openNodeSheet(peerNode.id);
        },
      }));
    }
  }
  wrap.append(listEl);

  if (!editable || !repo) return;

  const otherNodes = nodes
    .filter((n) => n.id !== node.id)
    .sort((a, b) => a.name.localeCompare(b.name, "vi"));
  if (!otherNodes.length) return;

  const targetSelect = el("select", {
    className: "select smallInput",
    "aria-label": "Chọn Node đích để liên kết",
  }, [
    el("option", { value: "", text: "Chọn Node để thêm liên kết…" }),
    ...otherNodes.map((n) => el("option", { value: n.id, text: n.name })),
  ]);

  const directedCb = el("input", { type: "checkbox" });
  directedCb.checked = false;

  const relationInput = el("input", {
    type: "text",
    className: "input smallInput edge-rel-input",
    list: "edgeRelationOptions",
    maxlength: "64",
    placeholder: "Quan hệ (mặc định: related)",
    "aria-label": "Loại quan hệ liên kết",
  });

  const addBtn = el("button", {
    type: "submit",
    className: "btn primary small",
    text: "＋ Liên kết",
  });

  const addForm = el("form", { className: "edge-add-form" }, [
    el("div", { className: "edge-add-main" }, [targetSelect, addBtn]),
    el("div", { className: "edge-add-opts" }, [
      el("label", { className: "edge-dir-toggle" }, [
        directedCb,
        el("span", { text: "Có hướng" }),
      ]),
      relationInput,
    ]),
  ]);

  addForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const targetId = targetSelect.value;
    if (!targetId) {
      toast("Vui lòng chọn Node đích để tạo liên kết.");
      targetSelect.focus();
      return;
    }
    const isDirected = Boolean(directedCb.checked);
    const relationType = relationInput.value.trim() || "related";
    addBtn.disabled = true;
    try {
      await api("POST", `/api/v1/repositories/${repo.id}/edges`, {
        node_a_id: node.id,
        node_b_id: targetId,
        is_directed: isDirected,
        relation_type: relationType,
      });
      await openRepoSnapshot(repo.id, state.activeNodeId);
      renderNodeSheet();
      const targetName = nodeMap.get(targetId)?.name || "Node";
      const dirText = isDirected ? `→ [${relationType}]` : (relationType !== "related" ? `↔ [${relationType}]` : "↔");
      toast(`Đã thêm liên kết ${dirText} "${targetName}".`);
    } catch (err) {
      toast(err.message);
    } finally {
      addBtn.disabled = false;
    }
  });

  wrap.append(addForm);
}

function renderNodeSheet() {
  const node = state.snapshot?.nodes.find((n) => n.id === state.sheetNodeId);
  if (!node) {
    closeNodeSheet();
    return;
  }
  const editable = Boolean(state.snapshot?.repository?.editable);
  if (!editable) state.sheetEditMode = false;

  $("sheetCat").textContent = `Thông tin Node · ${(node.categories || []).join(" · ") || "Chưa phân loại"}`;
  $("sheetTitle").textContent = node.name;
  $("sheetBrief").textContent = node.brief || "Chưa có Brief.";
  renderDescriptionWithRefs($("sheetDescription"), node.description, "Chưa có Description.", { excludeNodeId: node.id });

  const pills = $("sheetPills");
  pills.replaceChildren();
  if (node.id === state.snapshot.home_node_id) pills.append(el("span", { className: "pill home", text: "★ Home Node" }));
  for (const c of node.categories || []) pills.append(el("span", { className: "pill", text: c }));
  for (const a of node.aliases || []) pills.append(el("span", { className: "pill alias", text: `AKA: ${a}` }));

  const extras = $("sheetExtras");
  extras.replaceChildren();
  const sheetAnchorsEl = buildCodeAnchorsSection(node);
  if (sheetAnchorsEl) extras.append(sheetAnchorsEl);
  if (node.sections?.length) {
    extras.append(el("div", { className: "sheet-h", text: `Nội dung phụ (${node.sections.length})` }));
    for (const s of node.sections) {
      const extraCard = el("div", { className: "sheet-extra" });
      if (s.title) extraCard.append(el("strong", { text: s.title, style: "display:block;margin-bottom:4px;" }));
      const bodyEl = el("div");
      renderDescriptionWithRefs(bodyEl, s.content || "", "", { excludeNodeId: node.id });
      extraCard.append(bodyEl);
      extras.append(extraCard);
    }
  }

  renderSheetConnections(node, editable);

  const roNotice = $("sheetReadOnlyNotice");
  roNotice.textContent = editable ? "" : "Kho này ở chế độ chỉ đọc.";
  roNotice.classList.toggle("hidden", editable);

  $("sheetEditBtn").classList.toggle("hidden", !editable);
  $("sheetFullEditBtn").classList.toggle("hidden", !editable);
  $("sheetEditBtn").onclick = () => {
    state.sheetEditMode = true;
    renderNodeSheet();
    $("sheetNameEdit").focus();
  };
  $("sheetFullEditBtn").onclick = () => { closeNodeSheet(); openNodeEditor(node); };
  $("sheetFocusBtn").onclick = () => { selectNode(node.id); closeNodeSheet(); };

  $("sheetView").classList.toggle("hidden", state.sheetEditMode);
  $("sheetEditForm").classList.toggle("hidden", !state.sheetEditMode);
  if (state.sheetEditMode) {
    populateCategoryOptions();
    $("sheetNameEdit").value = node.name || "";
    $("sheetCatEdit").value = (node.categories || []).join(", ");
    $("sheetBriefEdit").value = node.brief || "";
    $("sheetEditDescription").value = node.description || "";
    $("sheetEditError").textContent = "";
    $("sheetJumpFullBtn").onclick = () => { closeNodeSheet(); openNodeEditor(node); };
  }
}

function closeNodeSheet() {
  closeMentionMenu();
  hidePeek(true);
  $("sheetBackdrop").classList.remove("open");
  $("nodeSheet").classList.remove("open");
  $("nodeSheet").setAttribute("aria-hidden", "true");
  state.sheetNodeId = null;
  state.sheetEditMode = false;
}

$("sheetClose").onclick = closeNodeSheet;
$("sheetBackdrop").onclick = closeNodeSheet;
$("sheetCancelEditBtn").onclick = () => {
  closeMentionMenu();
  state.sheetEditMode = false;
  renderNodeSheet();
};
$("sheetEditForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const repo = state.snapshot?.repository;
  const node = state.snapshot?.nodes.find((n) => n.id === state.sheetNodeId);
  if (!repo?.editable || !node) return;
  const name = $("sheetNameEdit").value.trim();
  if (!name) {
    $("sheetEditError").textContent = "Tên Node không được để trống.";
    return;
  }
  closeMentionMenu();
  $("sheetEditError").textContent = "";
  $("sheetSaveEditBtn").disabled = true;
  try {
    const saved = await api("PUT", `/api/v1/repositories/${repo.id}/nodes/${node.id}`, {
      version: node.version,
      name,
      categories: parseCsv($("sheetCatEdit").value),
      brief: $("sheetBriefEdit").value.trim(),
      description: $("sheetEditDescription").value.trim(),
    });
    state.sheetEditMode = false;
    if (saved?.created_nodes?.length) {
      await loadReposAndInitialSnapshot(repo.id, state.activeNodeId);
    } else {
      await openRepoSnapshot(repo.id, state.activeNodeId);
    }
    renderNodeSheet();
    notifyNodeSaved(saved, name);
  } catch (err) {
    $("sheetEditError").textContent = err.message;
  } finally {
    $("sheetSaveEditBtn").disabled = false;
  }
});

/* --- CUSTOM RIGHT-CLICK CONTEXT MENU --- */
function closeContextMenu() {
  $("contextMenu").classList.add("hidden");
}

function openContextMenu({ nodeId, clientX, clientY }) {
  hidePeek(true);
  closeUiSettings();
  const menu = $("contextMenu");
  menu.replaceChildren();
  const repo = state.snapshot?.repository;
  const editable = Boolean(repo?.editable);
  const node = nodeId ? state.snapshot?.nodes.find((n) => n.id === nodeId) : null;

  const addItem = (label, onClick, { danger = false } = {}) => {
    menu.append(el("button", {
      type: "button",
      className: `ctx-item${danger ? " danger" : ""}`,
      text: label,
      onClick: () => { closeContextMenu(); onClick(); },
    }));
  };
  const addSep = () => menu.append(el("div", { className: "ctx-sep" }));

  if (node) {
    menu.append(el("div", { className: "ctx-header", text: `Node: ${node.name}` }));
    addItem("◎ Chọn làm tâm đang xem", () => selectNode(node.id));
    addItem("↗ Xem chi tiết đầy đủ", () => openNodeSheet(node.id));
    if (editable) {
      addSep();
      addItem("✎ Sửa nhanh (Panel phải)", () => {
        selectNode(node.id);
        state.nodeEditMode = true;
        renderNodeDetail();
        openMobileDrawer("right");
        $("editNodeName").focus();
      });
      addItem("✎ Sửa đầy đủ & liên kết", () => openNodeEditor(node));
      addItem("🔗 Sửa liên kết (Panel phải)", () => editNodeLinks(node));
      if (node.id !== state.snapshot.home_node_id) {
        addItem("★ Đặt làm Home Node mặc định", () => setHomeNodeById(node.id));
      }
      addItem("⚡ Quét Auto-link cho Node này", () => runAutoLinkById(node.id));
      addItem("✂ Hủy mọi liên kết của Node này", () => unlinkSingleNode(node));
      addSep();
      addItem("✕ Xóa Node (có tùy chọn nối lại)", () => openDeleteNodeModal(node), { danger: true });
    }
  } else {
    menu.append(el("div", { className: "ctx-header", text: repo ? `Kho: ${repo.name}` : "Thao tác nhanh" }));
    addItem(graph.mode === "3d" ? "◫ Chuyển sang đồ thị 2D" : "◈ Chuyển sang khối cầu 3D", () => switchGraphMode(graph.mode === "3d" ? "2d" : "3d"));
    if (state.snapshot?.home_node_id) addItem("⌂ Về Node trung tâm", () => selectNode(state.snapshot.home_node_id));
    addItem("↺ Đặt lại góc nhìn", () => graph.resetView());
    addItem("↺ Đặt lại bố cục Node đã kéo", () => { graph.resetNodePositions(); toast("Đã đặt lại bố cục Node."); });
    if (editable) {
      addSep();
      addItem("＋ Tạo Node mới", () => openNodeEditor(null));
      addItem("✎ Chỉnh sửa thông tin kho", () => openRepoEditor(repo));
      addItem(ownsRepo(repo) ? "⇅ Nhập / Xuất" : "⬇ Xuất dữ liệu", () => ioModal.open());
      addItem("✂ Hủy liên kết hàng loạt…", () => openBulkUnlinkModal(), { danger: true });
      addItem("🗑 Xóa Node theo phân loại…", () => openDeleteByCategoryModal(), { danger: true });
    } else if (repo) {
      addSep();
      addItem("⬇ Xuất dữ liệu", () => ioModal.open());
    }
  }

  menu.classList.remove("hidden");
  const mw = menu.offsetWidth || 230, mh = menu.offsetHeight || 220;
  const x = Math.min(clientX, window.innerWidth - mw - 10);
  const y = Math.min(clientY, window.innerHeight - mh - 10);
  menu.style.left = `${Math.max(8, x)}px`;
  menu.style.top = `${Math.max(8, y)}px`;
}

document.addEventListener("pointerdown", (e) => {
  if (!$("contextMenu").contains(e.target)) closeContextMenu();
  if (!$("uiSettingsWrap").contains(e.target)) closeUiSettings();
  if (!$("mentionMenu").contains(e.target) && e.target !== mentionState.textarea) closeMentionMenu();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (mentionState.textarea) {
      closeMentionMenu();
      return;
    }
    closeUiSettings();
    closeContextMenu();
    closeNodeSheet();
    closeMobileDrawers();
  }
});

/* --- VIEWS & SESSION --- */
function switchGraphMode(mode) {
  if (mode !== "2d" && mode !== "3d") return;
  graph.setMode(mode);
  document.querySelectorAll(".mode-btn[data-mode]").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  $("resetBtn").textContent = mode === "2d" ? "↺ Vừa màn hình" : "↺ Góc nhìn";
  $("resetNodesBtn").textContent = mode === "2d" ? "↺ Bố cục 2D" : "↺ Bố cục Node";
  $("hintBox").textContent = mode === "2d"
    ? "2D: Kéo nền để di chuyển · Kéo Node để sắp xếp · Cuộn để zoom · Click Node để chọn/chuyển tâm (click lại Node tâm để mở chi tiết) · Rê chuột xem nhanh · Chuột phải mở menu thao tác."
    : "3D: Kéo nền xoay khối cầu · Kéo Node đổi vị trí (Shift + kéo đổi chiều sâu) · Cuộn zoom · Click Node để chọn/chuyển tâm (click lại Node tâm để mở chi tiết) · Rê chuột xem nhanh · Chuột phải mở menu.";
}

let snapshotRequest = 0;

function ownsRepo(repo) {
  return Boolean(state.user && repo && repo.owner_id === state.user.id);
}

function resetWorkspaceSnapshot() {
  state.snapshot = null;
  state.activeRepoId = null;
  state.activeNodeId = null;
  state.linkEditMode = false;
  state.nodeEditMode = false;
  graph.setSnapshot(null);
  closeNodeSheet();
}

function setView(viewName) {
  let targetView = viewName;
  if (targetView === "personal") {
    if (!state.user) {
      targetView = "community";
    } else {
      if (!ownsRepo(state.snapshot?.repository)) {
        resetWorkspaceSnapshot();
      }
      targetView = "workspace";
    }
  }
  if (targetView !== "workspace") snapshotRequest++;
  state.view = targetView;
  closeContextMenu();
  closeUiSettings();
  closeMentionMenu();
  closeMobileDrawers();
  clearTimeout(peekCloseTimer);
  peekOverCard = false;
  hidePeek(true);
  ["workspace", "community", "admin"].forEach((name) => {
    $(`view-${name}`).classList.toggle("hidden", name !== targetView);
  });
  const navView = targetView === "workspace"
    ? (!state.snapshot?.repository || ownsRepo(state.snapshot?.repository) ? "personal" : "community")
    : targetView;
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === navView));
  $("graphToolbar").classList.toggle("hidden", targetView !== "workspace");
  mobileToolsBtn.classList.toggle("hidden", targetView !== "workspace");
  if (targetView !== "workspace") aiPanel.close();
  if (targetView !== "admin") stopAdminMonitorPolling();
  if (targetView === "workspace") {
    renderWorkspacePanels();
    graph.resize();
  }
  if (targetView === "community") loadCommunity();
  if (targetView === "admin") loadAdmin();
}

function isAdmin() {
  return state.user && (state.user.role === "admin" || state.user.role === "system_admin");
}

async function cloneRepository(repo) {
  if (!repo) return;
  if (!state.user) {
    openAuthModal("login", {
      hint: `Đăng nhập để sao chép "${repo.name}" về làm kho tri thức cá nhân của bạn.`,
    });
    return;
  }
  try {
    const cloned = await api("POST", `/api/v1/repositories/${repo.id}/clone`, {});
    await loadReposAndInitialSnapshot(cloned.id);
    toast(`Đã sao chép "${repo.name}" thành kho cá nhân "${cloned.name}".`);
  } catch (err) {
    toast(err.message);
  }
}

function renderReadOnlyGuidance() {
  const repo = state.snapshot?.repository;
  const show = repo && !ownsRepo(repo);
  const bar = $("workspaceReadOnlyBar");
  bar.classList.toggle("hidden", !show);
  bar.textContent = show
    ? `Bạn hiện đang ở "${repo.name}" của @${repo.owner_username}. Bạn có thể sao chép về làm kho mới hoặc vote up nếu cảm thấy nội dung tốt.`
    : "";
}

function populateCategoryOptions() {
  const dl = $("categoryOptions");
  if (!dl) return;
  const cats = [...new Set([
    ...Object.keys(graph.colors || {}),
    ...(state.snapshot?.nodes || []).flatMap((n) => n.categories || []),
  ])].filter(Boolean).sort((a, b) => a.localeCompare(b, "vi"));
  dl.replaceChildren(...cats.map((c) => el("option", { value: c })));
}

function updateAdminDockerTabVisibility() {
  const btn = $("adminDockerTabBtn");
  const show = Boolean(isAdmin() && state.localAdminConfigEnabled);
  if (btn) btn.classList.toggle("hidden", !show);
  if (!show && state.adminTab === "docker") {
    const pane = $("adminTab-docker");
    if (pane) pane.classList.add("hidden");
  }
}

function renderUserHeader() {
  $("personalNavBtn").classList.toggle("hidden", !state.user);
  $("userBadge").classList.remove("hidden");
  $("accountOpenBtn").textContent = "⚙ Tài khoản";
  $("accountOpenBtn").title = "Hồ sơ, mật khẩu & MCP Token";

  if (state.user) {
    $("userBadge").textContent = `${state.user.username} (${state.user.role})`;
    $("userBadge").style.cursor = "pointer";
    $("userBadge").title = "Mở cài đặt tài khoản";
    $("accountOpenBtn").classList.remove("hidden");
    $("authOpenBtn").classList.add("hidden");
    $("logoutBtn").classList.remove("hidden");
    $("navAdminBtn").classList.toggle("hidden", !isAdmin());
  } else {
    $("userBadge").textContent = "Khách (Guest)";
    $("userBadge").style.cursor = "pointer";
    $("userBadge").title = "Đăng nhập";
    $("accountOpenBtn").classList.add("hidden");
    $("authOpenBtn").classList.remove("hidden");
    $("logoutBtn").classList.add("hidden");
    $("navAdminBtn").classList.add("hidden");
    if (state.view === "admin") setView("community");
  }
  updateAdminDockerTabVisibility();
  aiPanel.refresh();
}

function getUtcPlus7TimeInfo(now = new Date()) {
  const utcPlus7 = new Date(now.getTime() + 7 * 60 * 60 * 1000);
  const hour = utcPlus7.getUTCHours();
  const minute = utcPlus7.getUTCMinutes();
  const formatted = `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
  return {
    hour,
    minute,
    formatted,
    isOperatingHours: hour >= 8 && hour < 23,
  };
}

function isServerUnreachableError(err) {
  if (!err) return true;
  const status = Number(err.status);
  if (status === 502 || status === 503 || status === 504) return true;
  if (status >= 400 && status < 600) return false;
  const name = String(err.name || "");
  const msg = String(err.message || "").toLowerCase();
  return (
    !Number.isFinite(status) ||
    status === 0 ||
    name === "TypeError" ||
    name === "AbortError" ||
    name === "SyntaxError" ||
    msg.includes("failed to fetch") ||
    msg.includes("networkerror") ||
    msg.includes("load failed") ||
    msg.includes("network")
  );
}

function getServerOfflineCopy() {
  const info = getUtcPlus7TimeInfo();
  if (!info.isOperatingHours) {
    return {
      info,
      icon: "🌙",
      isOutage: false,
      title: "Server hiện đang ngoài giờ hoạt động",
      message: `Hệ thống chỉ hoạt động từ 08:00 – 23:00 mỗi ngày (UTC+7). Giờ hiện tại: ${info.formatted} (UTC+7). Vui lòng quay lại trong khung giờ trên.`,
    };
  }
  return {
    info,
    icon: "⚠",
    isOutage: true,
    title: "Không thể kết nối tới server",
    message: "Server đang khởi động lại hoặc tạm gián đoạn. Giờ hoạt động: 08:00 – 23:00 mỗi ngày (UTC+7).",
  };
}

function showServerHoursBanner() {
  state.serverUnreachable = true;
  const banner = $("serverHoursBanner");
  if (!banner) return;
  const copy = getServerOfflineCopy();
  const iconEl = $("serverHoursIcon");
  const titleEl = $("serverHoursTitle");
  const messageEl = $("serverHoursMessage");
  if (iconEl) iconEl.textContent = copy.icon;
  if (titleEl) titleEl.textContent = copy.title;
  if (messageEl) messageEl.textContent = copy.message;
  banner.classList.toggle("outage", copy.isOutage);
  banner.classList.toggle("off-hours", !copy.isOutage);
  banner.classList.remove("hidden");
  if (state.view === "workspace") graph.resize();
}

function hideServerHoursBanner() {
  const wasVisible = state.serverUnreachable;
  state.serverUnreachable = false;
  const banner = $("serverHoursBanner");
  if (banner) banner.classList.add("hidden");
  if (wasVisible && state.view === "workspace") graph.resize();
}

async function checkServerHealth() {
  try {
    const health = await api("GET", "/api/v1/health", undefined, { retryAuth: false });
    state.localAdminConfigEnabled =
      health?.local_admin_config_enabled !== undefined
        ? Boolean(health.local_admin_config_enabled)
        : health?.mode === "local";
    hideServerHoursBanner();
    return true;
  } catch (err) {
    state.localAdminConfigEnabled = false;
    if (isServerUnreachableError(err)) {
      showServerHoursBanner();
    }
    return false;
  }
}

function renderCommunityOfflineState() {
  const wrap = $("communityList");
  if (!wrap) return;
  const copy = getServerOfflineCopy();
  wrap.replaceChildren(
    el("div", { className: "server-offline-card" }, [
      el("strong", { text: `${copy.icon} ${copy.title}` }),
      el("p", { className: "muted", text: copy.message }),
      el("div", { className: "toolbar" }, [
        el("button", {
          type: "button",
          className: "btn primary small",
          text: "↻ Thử kết nối lại",
          onClick: () => retryServerConnection(),
        }),
      ]),
    ])
  );
}

async function retryServerConnection() {
  const btn = $("retryServerBtn");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Đang kiểm tra…";
  }
  try {
    const online = await checkServerHealth();
    if (!online) {
      showServerHoursBanner();
      if (state.view === "community") {
        renderCommunityOfflineState();
      }
      const copy = getServerOfflineCopy();
      toast(
        copy.isOutage
          ? "Vẫn chưa thể kết nối tới server. Vui lòng thử lại sau."
          : `Server hiện ngoài giờ hoạt động (08:00 – 23:00 UTC+7). Giờ hiện tại: ${copy.info.formatted} (UTC+7).`
      );
      return;
    }

    if (!state.user && getAccessToken()) {
      try {
        state.user = await api("GET", "/api/v1/users/me");
      } catch (err) {
        if (!isServerUnreachableError(err)) clearTokens();
        state.user = null;
      }
      renderUserHeader();
    }

    toast("Đã kết nối lại tới server.");
    if (state.view === "community") {
      await loadCommunity();
    } else if (state.view === "admin" && isAdmin()) {
      await loadAdmin();
    } else if (state.activeRepoId) {
      await openRepoSnapshot(state.activeRepoId, state.activeNodeId);
    } else {
      await loadReposAndInitialSnapshot();
    }
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "↻ Thử kết nối lại";
    }
  }
}

async function bootstrapSession() {
  initUiSettings();
  attachMentionAutocomplete($("inlineEditDescription"), () => state.activeNodeId);
  attachMentionAutocomplete($("sheetEditDescription"), () => state.sheetNodeId);

  const serverOnline = await checkServerHealth();

  consumeOAuthFragment();
  if (serverOnline && getAccessToken()) {
    try {
      state.user = await api("GET", "/api/v1/users/me");
    } catch (err) {
      if (isServerUnreachableError(err)) {
        showServerHoursBanner();
      } else {
        clearTokens();
      }
      state.user = null;
    }
  }
  renderUserHeader();
  await loadReposAndInitialSnapshot();
}

function populateRepoSelect() {
  const select = $("repoSelect");
  if (!select) return;
  if (!state.myRepos.length) {
    select.replaceChildren(
      el("option", { value: "", text: "Chưa có kho nào", disabled: true })
    );
    select.value = "";
    select.disabled = true;
    return;
  }
  select.replaceChildren(
    el("option", { value: "", text: "Chọn kho của bạn", disabled: true }),
    ...state.myRepos.map((r) => el("option", { value: r.id, text: `${r.name} (${r.node_count})` }))
  );
  select.value = ownsRepo(state.snapshot?.repository) ? state.activeRepoId : "";
  select.disabled = false;
}

function renderEmptyCanvas() {
  const repo = state.snapshot?.repository || null;
  const nodes = state.snapshot?.nodes || [];
  const editable = Boolean(repo?.editable);
  const overlay = $("emptyCanvas");
  const titleEl = $("emptyCanvasTitle");
  const descEl = $("emptyCanvasDesc");
  const primaryBtn = $("emptyCreateRepoBtn");
  const communityBtn = $("emptyGoCommunityBtn");

  if (!repo) {
    overlay.classList.remove("hidden");
    titleEl.textContent = state.myRepos.length
      ? "Chưa có kho nào đang mở"
      : "Chào mừng đến với Knowledge Orbit";
    descEl.textContent = state.myRepos.length
      ? "Chọn một kho của bạn ở mục Kho đang mở bên trái, tạo kho mới hoặc khám phá các kho công khai trong tab Cộng đồng."
      : "Bạn chưa có kho tri thức nào. Hãy tạo kho mới để bắt đầu xây dựng bản đồ kiến thức hoặc khám phá các kho công khai trong tab Cộng đồng.";
    primaryBtn.textContent = "＋ Tạo kho mới";
    primaryBtn.classList.toggle("hidden", !state.user);
    communityBtn.textContent = "Khám phá Cộng đồng";
    communityBtn.classList.remove("hidden");
    return;
  }

  if (nodes.length === 0) {
    overlay.classList.remove("hidden");
    titleEl.textContent = `Kho "${repo.name}" chưa có Node`;
    descEl.textContent = editable
      ? "Nhấn ＋ Tạo Node đầu tiên để thêm khái niệm đầu tiên vào kho."
      : "Kho này hiện chưa có Node nào.";
    primaryBtn.textContent = "＋ Tạo Node đầu tiên";
    primaryBtn.classList.toggle("hidden", !editable);
    communityBtn.textContent = "Khám phá Cộng đồng";
    communityBtn.classList.remove("hidden");
    return;
  }

  overlay.classList.add("hidden");
}

async function loadReposAndInitialSnapshot(preferRepoId = null, preferNodeId = null) {
  const user = state.user;
  if (!preferRepoId) {
    resetWorkspaceSnapshot();
    state.myRepos = [];
    voteByRepo.clear();
    populateRepoSelect();
    setView(user ? "personal" : "community");
    if (!user && !state.serverUnreachable && !$("aboutDialog").open) $("aboutDialog").showModal();
  }
  if (!user) return;
  try {
    const repos = await api("GET", "/api/v1/repositories");
    if (user.id !== state.user?.id) return;
    hideServerHoursBanner();
    state.myRepos = repos.filter(r => ownsRepo(r));
    populateRepoSelect();
    if (preferRepoId) {
      await openRepoSnapshot(preferRepoId, preferNodeId);
    } else if (state.view === "workspace") {
      renderWorkspacePanels();
    }
  } catch (err) {
    if (isServerUnreachableError(err)) showServerHoursBanner();
    else toast(err.message);
  }
}

async function openRepoSnapshot(repoId, preferNodeId = null) {
  const request = ++snapshotRequest;
  try {
    const switchingRepo = state.activeRepoId !== repoId;
    const snap = await api("GET", `/api/v1/repositories/${repoId}/snapshot`);
    if (request !== snapshotRequest) return;
    state.activeRepoId = repoId;
    state.snapshot = snap;
    if (!snap.repository.editable || switchingRepo) {
      state.linkEditMode = false;
      state.nodeEditMode = false;
    }
    graph.setSnapshot(snap, preferNodeId);
    state.activeNodeId = graph.centerId;
    setView("workspace");
    if (snap.repository.visibility === "public") {
      refreshRepoVote(snap.repository);
    }
  } catch (err) {
    toast(err.message);
  }
}

function selectNode(nodeId) {
  state.activeNodeId = nodeId;
  state.nodeEditMode = false;
  closeMentionMenu();
  if (isMobileDrawerMode()) closeMobileDrawers();
  graph.setCenter(nodeId);
  renderNodeList();
  renderNodeDetail();
}

function renderWorkspacePanels() {
  const repo = state.snapshot?.repository || null;
  const editable = Boolean(repo?.editable);
  const own = ownsRepo(repo);
  const isEmptyPersonal = !repo && Boolean(state.user);
  const showOwnerControls = isEmptyPersonal || editable;
  const picker = $("repoSelect");

  populateRepoSelect();
  picker.classList.toggle("hidden", !isEmptyPersonal && !own);

  $("createRepoBtn").classList.toggle("hidden", !isEmptyPersonal && !own);
  $("createRepoBtn").disabled = !state.user;

  $("ioOpenBtn").textContent = (!repo || own) ? "⇅ Nhập / Xuất" : "⬇ Xuất";
  $("ioOpenBtn").title = (!repo || own) ? "Xuất JSON hoặc nhập JSON / CSV / Excel" : "Xuất dữ liệu JSON";
  $("ioOpenBtn").classList.toggle("hidden", !repo && !isEmptyPersonal);
  $("ioOpenBtn").disabled = !repo;

  $("repoVisibilityBadge").textContent = repo ? `${repo.visibility.toUpperCase()} · v${repo.version}` : "TRỐNG";

  $("editRepoBtn").classList.toggle("hidden", !showOwnerControls);
  $("editRepoBtn").disabled = !editable;

  $("copyRepoBtn").classList.toggle("hidden", !repo || (own && !isAdmin()));
  $("copyRepoBtn").disabled = !repo;

  $("bulkUnlinkBtn").classList.toggle("hidden", !showOwnerControls);
  $("bulkUnlinkBtn").disabled = !editable;

  $("deleteByCatBtn").classList.toggle("hidden", !showOwnerControls);
  $("deleteByCatBtn").disabled = !editable;

  $("deleteRepoBtn").classList.toggle("hidden", !showOwnerControls);
  $("deleteRepoBtn").disabled = !editable;

  $("createNodeBtn").classList.toggle("hidden", !showOwnerControls);
  $("createNodeBtn").disabled = !editable;

  $("globalSearch").disabled = !repo;
  if (!repo) $("globalSearch").value = "";

  document.querySelectorAll(".mode-btn[data-mode]").forEach((b) => { b.disabled = !repo; });
  $("resetBtn").disabled = !repo;
  $("resetNodesBtn").disabled = !repo;
  $("zoomInBtn").disabled = !repo;
  $("zoomOutBtn").disabled = !repo;
  $("aiDrawerToggleBtn").disabled = !repo;

  if (!repo) {
    $("degreeStat").textContent = "0";
    $("reachStat").textContent = "0";
    $("componentStat").textContent = "0";
    $("externalStat").textContent = "0";
    $("countTag").textContent = "0 node trong cụm chính";
    $("componentTag").textContent = "Cụm hiện tại: 0";
    $("externalTag").textContent = "Ngoài cụm: 0";
  }

  $("toggleLinkEditBtn").classList.toggle("primary", state.linkEditMode);
  $("editNodeBtn").classList.toggle("primary", state.nodeEditMode);

  renderEmptyCanvas();
  renderReadOnlyGuidance();
  renderWorkspaceVoteBar();
  populateCategoryOptions();
  renderNodeList();
  renderColorLegend();
  renderNodeDetail();
  aiPanel.refresh();
}

function renderNodeList() {
  const wrap = $("nodeList");
  wrap.replaceChildren();
  const nodes = state.snapshot?.nodes || [];
  const q = $("globalSearch").value.trim().toLocaleLowerCase("vi");
  const filtered = nodes.filter((n) => {
    if (!q) return true;
    return (
      n.name.toLocaleLowerCase("vi").includes(q) ||
      (n.brief || "").toLocaleLowerCase("vi").includes(q) ||
      (n.aliases || []).some((a) => a.toLocaleLowerCase("vi").includes(q)) ||
      (n.categories || []).some((c) => c.toLocaleLowerCase("vi").includes(q))
    );
  });
  $("nodeCountLabel").textContent = `${filtered.length}/${nodes.length}`;
  if (!filtered.length) {
    wrap.append(el("div", { className: "tiny", text: "Không có Node phù hợp." }));
    return;
  }
  const homeId = state.snapshot?.home_node_id;
  for (const n of filtered) {
    const btn = el("button", {
      type: "button",
      className: `entry${n.id === state.activeNodeId ? " on" : ""}`,
      onClick: () => selectNode(n.id),
    }, [
      el("i", { className: "dot", style: `background:${graph.getNodeColor(n)}` }),
      el("div", {}, [
        el("div", { text: `${n.id === homeId ? "★ " : ""}${n.name}` }),
        el("div", { className: "tiny", text: (n.categories || []).join(", ") || "Chưa phân loại" }),
      ]),
    ]);
    btn.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      openContextMenu({ nodeId: n.id, clientX: e.clientX, clientY: e.clientY });
    });
    wrap.append(btn);
  }
}

function renderColorLegend() {
  const wrap = $("catList");
  wrap.replaceChildren();
  const entries = Object.entries(graph.colors || {});
  $("catCountLabel").textContent = String(entries.length);
  if (!entries.length) {
    wrap.append(el("div", { className: "tiny", text: "Chưa có phân loại nào." }));
    return;
  }
  for (const [cat, color] of entries) {
    wrap.append(el("div", { className: "entry", style: "pointer-events:none;padding:5px 6px" }, [
      el("i", { className: "dot", style: `background:${color}` }),
      el("span", { text: cat }),
    ]));
  }
}

function renderNodeDetail() {
  const box = $("nodeDetailBox");
  const form = $("nodeEditForm");
  box.replaceChildren();

  const repo = state.snapshot?.repository || null;
  const editable = Boolean(repo?.editable);
  const isEmptyPersonal = !repo && Boolean(state.user);
  const showOwnerActions = isEmptyPersonal || editable;
  const nodes = state.snapshot?.nodes || [];
  const node = nodes.find((n) => n.id === state.activeNodeId);
  const homeNode = nodes.find((n) => n.id === state.snapshot?.home_node_id);

  if (!editable || !node) state.nodeEditMode = false;

  $("selectedNodeName").textContent = node?.name || "—";
  $("homeNodeInfo").textContent = !repo
    ? "Tâm mặc định: —"
    : homeNode
      ? `Tâm mặc định: ${homeNode.name}`
      : "Chưa có Home Node";
  $("homeBtn").disabled = !homeNode;
  $("nodeOwnerActions").classList.toggle("hidden", !showOwnerActions);

  const disableNodeBtns = !editable || !node;
  $("editNodeBtn").disabled = disableNodeBtns;
  $("fullEditNodeBtn").disabled = disableNodeBtns;
  $("toggleLinkEditBtn").disabled = disableNodeBtns;
  $("autoLinkBtn").disabled = disableNodeBtns;
  $("setHomeNodeBtn").disabled = disableNodeBtns || (node?.id === state.snapshot?.home_node_id);
  $("deleteNodeBtn").disabled = disableNodeBtns;
  $("editNodeBtn").classList.toggle("primary", state.nodeEditMode);
  $("linkedSearch").disabled = !node;
  if (!node) $("linkedSearch").value = "";

  if (!node) {
    box.classList.remove("hidden");
    form.classList.add("hidden");
    box.append(el("p", {
      className: "muted",
      text: repo
        ? "Chọn một Node trên đồ thị hoặc danh sách bên trái."
        : "Tạo hoặc chọn một kho tri thức để xem chi tiết Node.",
    }));
    renderLinkedPanel(null);
    return;
  }

  const isHome = node.id === state.snapshot.home_node_id;

  if (state.nodeEditMode && editable) {
    box.classList.add("hidden");
    form.classList.remove("hidden");
    populateCategoryOptions();
    $("editNodeName").value = node.name || "";
    $("editNodeCategories").value = (node.categories || []).join(", ");
    $("editNodeBrief").value = node.brief || "";
    $("inlineEditDescription").value = node.description || "";
    $("nodeEditError").textContent = "";
    renderLinkedPanel(node);
    return;
  }

  box.classList.remove("hidden");
  form.classList.add("hidden");

  box.append(el("h2", { text: node.name, style: "margin:0 0 6px" }));
  const pills = el("div");
  if (isHome) pills.append(el("span", { className: "pill home", text: "★ Home Node" }));
  for (const cat of node.categories || []) pills.append(el("span", { className: "pill", text: cat }));
  for (const al of node.aliases || []) pills.append(el("span", { className: "pill alias", text: `AKA: ${al}` }));
  box.append(pills);

  const descEl = el("div", { className: "desc-body" });
  renderDescriptionWithRefs(descEl, node.description, "Chưa có nội dung chính.", { excludeNodeId: node.id });
  box.append(
    el("p", { className: "muted", text: node.brief || "Chưa có tóm tắt.", style: "margin:8px 0" }),
    descEl
  );

  const detailAnchorsEl = buildCodeAnchorsSection(node);
  if (detailAnchorsEl) box.append(detailAnchorsEl);

  if (node.sections?.length) {
    for (const sec of node.sections) {
      const secBody = el("p");
      renderDescriptionWithRefs(secBody, sec.content || "", "", { excludeNodeId: node.id });
      box.append(el("div", { className: "sub-card" }, [
        sec.title ? el("h4", { text: sec.title }) : null,
        secBody,
      ]));
    }
  }

  renderLinkedPanel(node);
}

function editNodeLinks(node) {
  selectNode(node.id);
  state.linkEditMode = true;
  $("toggleLinkEditBtn").classList.add("primary");
  renderLinkedPanel(node);
  if (isMobileDrawerMode()) openMobileDrawer("right");
  else if ($("view-workspace").classList.contains("right-closed")) document.querySelector(".right-toggle").click();
  $("linkedSearch").focus();
}

function renderLinkedPanel(node) {
  const linksBox = $("linkedList");
  linksBox.replaceChildren();
  const repo = state.snapshot?.repository;
  const nodes = state.snapshot?.nodes || [];
  if (!node || !repo) {
    $("linkCountBadge").textContent = "0";
    $("linkModeLabel").textContent = "Chế độ xem";
    linksBox.append(el("div", { className: "tiny", text: "Chưa có liên kết nào." }));
    return;
  }
  const linkedSet = new Set(node.neighbors || []);
  const q = $("linkedSearch").value.trim().toLocaleLowerCase("vi");
  $("linkCountBadge").textContent = `${linkedSet.size} liên kết`;
  $("linkModeLabel").textContent = state.linkEditMode && repo.editable
    ? "Chế độ chỉnh sửa: tích để nối, bỏ tích để hủy"
    : "Chế độ xem";
  $("linkedSearch").placeholder = state.linkEditMode && repo.editable
    ? "Tìm Node cần liên kết..."
    : "Tìm trong danh sách liên kết...";

  const matchesFilter = (n) =>
    !q ||
    n.name.toLocaleLowerCase("vi").includes(q) ||
    (n.brief || "").toLocaleLowerCase("vi").includes(q) ||
    (n.aliases || []).some((a) => a.toLocaleLowerCase("vi").includes(q)) ||
    (n.categories || []).some((c) => c.toLocaleLowerCase("vi").includes(q));

  if (state.linkEditMode && repo.editable) {
    const others = nodes
      .filter((n) => n.id !== node.id && matchesFilter(n))
      .sort((a, b) => Number(linkedSet.has(b.id)) - Number(linkedSet.has(a.id)) || a.name.localeCompare(b.name, "vi"));
    for (const other of others) {
      const cb = el("input", { type: "checkbox" });
      cb.checked = linkedSet.has(other.id);
      cb.onchange = async () => {
        const adding = cb.checked;
        linksBox.querySelectorAll("input[type=checkbox]").forEach((box) => { box.disabled = true; });
        const nextNeighbors = new Set(linkedSet);
        if (adding) nextNeighbors.add(other.id);
        else nextNeighbors.delete(other.id);
        try {
          await api("PUT", `/api/v1/repositories/${repo.id}/nodes/${node.id}`, {
            version: node.version,
            neighbors: [...nextNeighbors],
          });
          await openRepoSnapshot(repo.id, node.id);
          toast(adding ? `Đã thêm liên kết với "${other.name}".` : `Đã hủy liên kết với "${other.name}".`);
        } catch (err) {
          cb.checked = !adding;
          linksBox.querySelectorAll("input[type=checkbox]").forEach((box) => { box.disabled = false; });
          toast(err.message);
        }
      };
      linksBox.append(el("label", { className: "linkRow" }, [
        cb,
        el("div", { className: "name" }, [
          el("i", { className: "dot", style: `background:${graph.getNodeColor(other)}` }),
          el("span", { text: other.name }),
        ]),
        el("button", { type: "button", className: "btn small", text: "Mở", onClick: (e) => { e.preventDefault(); selectNode(other.id); } }),
      ]));
    }
    if (!others.length) linksBox.append(el("div", { className: "tiny", text: q ? "Không có Node phù hợp từ khóa." : "Chưa có Node khác để liên kết." }));
    return;
  }

  const nodeMap = new Map(nodes.map((n) => [n.id, n]));
  const incidentEdges = getEdgesForNode(node.id)
    .map((edge) => {
      const peerId = edge.a === node.id ? edge.b : edge.a;
      const peerNode = nodeMap.get(peerId);
      return peerNode ? { edge, peerNode } : null;
    })
    .filter((item) => item && (matchesFilter(item.peerNode) || (q && item.edge.relation.toLocaleLowerCase("vi").includes(q))));

  if (!incidentEdges.length) {
    linksBox.append(el("div", { className: "tiny", text: "Chưa có liên kết phù hợp." }));
    return;
  }
  for (const { edge, peerNode } of incidentEdges) {
    linksBox.append(buildEdgeConnectionButton(edge, node.id, peerNode, {
      className: "entry",
      onClick: () => selectNode(peerNode.id),
    }));
  }
}

/* --- QUICK ACTIONS --- */
async function setHomeNodeById(nodeId) {
  const r = state.snapshot?.repository;
  if (!r || !nodeId) return;
  try {
    await api("PUT", `/api/v1/repositories/${r.id}`, { version: r.version, home_node_id: nodeId });
    await openRepoSnapshot(r.id, nodeId);
    toast("Đã cập nhật Home Node.");
  } catch (err) { toast(err.message); }
}

async function runAutoLinkById(nodeId) {
  const r = state.snapshot?.repository;
  if (!r || !nodeId) return;
  try {
    const res = await api("POST", `/api/v1/repositories/${r.id}/nodes/${nodeId}/auto-link`, {});
    await openRepoSnapshot(r.id, nodeId);
    toast(`Auto-link xong: thêm ${res.added_neighbors.length} liên kết mới.`);
  } catch (err) { toast(err.message); }
}

async function unlinkSingleNode(node) {
  const r = state.snapshot?.repository;
  if (!r || !confirm(`Hủy toàn bộ ${node.neighbors.length} liên kết của Node "${node.name}"?`)) return;
  try {
    const res = await api("POST", `/api/v1/repositories/${r.id}/unlink`, { scope: "node", node_id: node.id });
    await openRepoSnapshot(r.id, node.id);
    toast(`Đã hủy ${res.removed_edges} liên kết của "${node.name}".`);
  } catch (err) { toast(err.message); }
}

/* --- COMMUNITY VOTING (BR-14, BR-15) --- */
const voteByRepo = new Map();

function formatUpvoteText(info) {
  const count = info?.upvotes ?? 0;
  return count > 0 ? `${count} lượt ủng hộ` : "Chưa có lượt ủng hộ";
}

function getVoteInfoForRepo(repo) {
  const cached = voteByRepo.get(repo.id);
  if (cached) return cached;
  return {
    repository_id: repo.id,
    upvotes: repo.upvotes ?? 0,
    upvoted: false,
    my_vote: null,
  };
}

async function refreshRepoVote(repo) {
  if (!repo || repo.visibility !== "public") return;
  try {
    const info = await api("GET", `/api/v1/repositories/${repo.id}/vote`);
    voteByRepo.set(repo.id, info);
    if (state.snapshot?.repository?.id === repo.id) renderWorkspaceVoteBar();
  } catch {}
}

async function castVote(repo, { refreshCommunity = false } = {}) {
  if (!state.user) {
    openAuthModal("login", { hint: "Đăng nhập để ủng hộ kho tri thức công khai." });
    return;
  }
  if (repo.owner_id === state.user.id) {
    toast("Bạn không thể tự ủng hộ kho của chính mình (BR-14).");
    return;
  }
  const current = getVoteInfoForRepo(repo);
  try {
    const updated = current.my_vote === 1
      ? await api("DELETE", `/api/v1/repositories/${repo.id}/vote`)
      : await api("PUT", `/api/v1/repositories/${repo.id}/vote`, { value: 1 });
    voteByRepo.set(repo.id, updated);
    if (state.snapshot?.repository?.id === repo.id) renderWorkspaceVoteBar();
    if (refreshCommunity) await loadCommunity();
    toast(
      updated.my_vote === 1
        ? `Đã ủng hộ kho "${repo.name}".`
        : `Đã rút lượt ủng hộ cho "${repo.name}".`
    );
  } catch (err) {
    toast(err.message);
  }
}

function buildVoteControls(repo, info, { refreshCommunity = false } = {}) {
  const isOwner = Boolean(state.user && repo.owner_id === state.user.id);
  const upBtn = el("button", {
    type: "button",
    className: `vote-btn${info.my_vote === 1 ? " active-up" : ""}`,
    disabled: isOwner,
    title: isOwner ? "Không thể tự ủng hộ kho của mình" : (info.my_vote === 1 ? "Bấm lại để rút lượt ủng hộ" : "Ủng hộ (+1)"),
    text: `▲ ${info.upvotes}`,
    onClick: () => castVote(repo, { refreshCommunity }),
  });
  return [upBtn];
}

function renderWorkspaceVoteBar() {
  const btn = $("voteUpBtn");
  if (!btn) return;
  const repo = state.snapshot?.repository;
  if (!repo || repo.visibility !== "public") {
    btn.classList.add("hidden");
    btn.onclick = null;
    return;
  }
  const info = getVoteInfoForRepo(repo);
  const isOwner = Boolean(state.user && repo.owner_id === state.user.id);
  const isActive = info.my_vote === 1;
  btn.classList.remove("hidden");
  btn.classList.toggle("active-up", isActive);
  btn.disabled = isOwner;
  btn.textContent = `▲ Vote up (${info.upvotes})`;
  btn.title = isOwner
    ? "Không thể tự bình chọn kho của chính mình"
    : (isActive ? "Bấm lại để rút Vote up" : "Vote up (+1)");
  btn.onclick = () => castVote(repo, { refreshCommunity: false });
}

/* --- COMMUNITY & ADMIN --- */
function openReportRepoModal(repo) {
  if (!state.user) {
    openAuthModal("login", { hint: "Đăng nhập để gửi báo cáo vi phạm cho kho công khai." });
    return;
  }
  let reasonIn;
  openEditor(`Báo cáo vi phạm: ${repo.name}`, "Gửi báo cáo", (box) => {
    reasonIn = el("textarea", {
      className: "textarea",
      required: true,
      maxlength: "1000",
      placeholder: "Mô tả ngắn lý do báo cáo (nội dung vi phạm, spam, bản quyền...)...",
    });
    box.append(
      el("div", { className: "tiny", text: `Kho: ${repo.name} (@${repo.owner_username})` }),
      field("Lý do báo cáo *", reasonIn)
    );
  }, async () => {
    const reason = reasonIn.value.trim();
    if (!reason) throw new Error("Vui lòng nhập lý do báo cáo.");
    await api("POST", `/api/v1/repositories/${repo.id}/reports`, { reason });
    $("editorDialog").close();
    toast(`Đã gửi báo cáo cho kho "${repo.name}". Cảm ơn bạn!`);
  });
}

async function loadCommunity() {
  try {
    const q = $("communitySearch").value.trim();
    const data = await api("GET", `/api/v1/community/repositories?q=${encodeURIComponent(q)}`);
    hideServerHoursBanner();
    const wrap = $("communityList");
    wrap.replaceChildren();
    if (!data.items.length) {
      wrap.append(el("p", { className: "muted", text: "Chưa có kho công khai nào phù hợp." }));
      return;
    }
    if (state.user) {
      await Promise.all(
        data.items.map(async (r) => {
          try {
            const v = await api("GET", `/api/v1/repositories/${r.id}/vote`);
            voteByRepo.set(r.id, v);
          } catch {}
        })
      );
    }
    for (const r of data.items) {
      const voteInfo = getVoteInfoForRepo(r);
      const canReport = Boolean(state.user && r.owner_id !== state.user.id);
      wrap.append(el("article", { className: "repo-card" }, [
        el("div", { className: "row space-between" }, [
          el("span", { className: "badge", text: r.is_sample ? "Kho mẫu" : "Public" }),
          el("span", { className: "tiny", text: `${r.node_count} Node · @${r.owner_username}` }),
        ]),
        el("h3", { text: r.name }),
        el("p", { className: "muted", text: r.description || "Không có mô tả." }),
        el("div", { className: "vote-summary" }, [
          el("div", { className: "vote-actions" }, [
            ...buildVoteControls(r, voteInfo, { refreshCommunity: true }),
            el("span", {
              className: "repo-metric-pill",
              title: "Lượt xem kho công khai",
              text: `👁 ${Number(r.view_count ?? 0).toLocaleString("vi-VN")}`,
            }),
            el("span", {
              className: "repo-metric-pill",
              title: "Lượt sao chép kho",
              text: `⎘ ${Number(r.clone_count ?? 0).toLocaleString("vi-VN")}`,
            }),
          ]),
          el("span", { className: "tiny", text: formatUpvoteText(voteInfo) }),
        ]),
        el("div", { className: "toolbar", style: "margin-top:auto" }, [
          el("button", {
            type: "button",
            className: "btn primary small",
            text: "Mở đồ thị 2D/3D",
            onClick: () => openRepoSnapshot(r.id),
          }),
          el("button", {
            type: "button",
            className: "btn small",
            text: "⧉ Sao chép làm kho của tôi",
            onClick: () => cloneRepository(r),
          }),
          canReport
            ? el("button", {
                type: "button",
                className: "btn small ghost",
                title: "Báo cáo vi phạm kho công khai này",
                text: "⚑ Báo cáo",
                onClick: () => openReportRepoModal(r),
              })
            : null,
        ]),
      ]));
    }
  } catch (err) {
    if (isServerUnreachableError(err)) {
      showServerHoursBanner();
      renderCommunityOfflineState();
    } else {
      toast(err.message);
    }
  }
}

const REPORT_STATUS_LABELS = {
  open: "Mới",
  reviewing: "Đang xử lý",
  resolved: "Đã xử lý",
  dismissed: "Đã bỏ qua",
};

let adminMonitorTimer = null;
let adminLiveCache = null;
let adminAnalyticsCache = null;

function stopAdminMonitorPolling() {
  if (adminMonitorTimer) {
    clearInterval(adminMonitorTimer);
    adminMonitorTimer = null;
  }
}

function startAdminMonitorPolling() {
  stopAdminMonitorPolling();
  adminMonitorTimer = setInterval(() => {
    if (
      !document.hidden &&
      state.view === "admin" &&
      state.adminTab === "monitor" &&
      isAdmin()
    ) {
      loadAdminMonitor({ silent: true, includeAnalytics: false });
    }
  }, 30000);
}

document.addEventListener("visibilitychange", () => {
  if (
    !document.hidden &&
    state.view === "admin" &&
    state.adminTab === "monitor" &&
    isAdmin()
  ) {
    loadAdminMonitor({ silent: true, includeAnalytics: false });
  }
});

function setAdminTab(tabName) {
  const valid = new Set(["overview", "reports", "logs", "monitor", "docker"]);
  let next = valid.has(tabName) ? tabName : "overview";
  if (next === "docker" && !(isAdmin() && state.localAdminConfigEnabled)) {
    next = "overview";
  }
  state.adminTab = next;
  document.querySelectorAll("[data-admin-tab]").forEach((btn) => {
    const active = btn.dataset.adminTab === next;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  ["overview", "reports", "logs", "monitor", "docker"].forEach((t) => {
    const pane = $(`adminTab-${t}`);
    if (pane) pane.classList.toggle("hidden", t !== next);
  });
  if (next === "monitor") {
    loadAdminMonitor({ silent: false, includeAnalytics: true });
    startAdminMonitorPolling();
  } else {
    stopAdminMonitorPolling();
    if (next === "overview") loadAdminOverview();
    else if (next === "reports") loadAdminReports();
    else if (next === "logs") loadAdminLogs();
    else if (next === "docker") adminDockerConfig.mount();
  }
}

function fmtNum(val, digits = 0) {
  const n = Number(val);
  if (!Number.isFinite(n)) return "0";
  return n.toLocaleString("vi-VN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function barLevel(pct, warnAt = 70, dangerAt = 85) {
  const n = Number(pct) || 0;
  if (n >= dangerAt) return "danger";
  if (n >= warnAt) return "warn";
  return "ok";
}

function buildMetricProgressCard(title, valueText, subText, pct, { warnAt = 70, dangerAt = 85 } = {}) {
  const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
  const lvl = barLevel(clamped, warnAt, dangerAt);
  return el("div", { className: "monitor-card" }, [
    el("div", { className: "monitor-card-head" }, [
      el("span", { text: title }),
      el("span", { className: "tiny", text: `${fmtNum(clamped, 1)}%` }),
    ]),
    el("div", { className: "monitor-card-val", text: valueText }),
    el("div", { className: "metric-bar" }, [
      el("div", {
        className: `metric-bar-fill ${lvl}`,
        style: `width:${clamped.toFixed(1)}%`,
      }),
    ]),
    el("div", { className: "tiny", text: subText }),
  ]);
}

function renderAdminMonitor(live, analytics) {
  const root = $("adminMonitorRoot");
  if (!root) return;
  root.replaceChildren();

  if (!live && !analytics) {
    root.append(el("div", { className: "notice", style: "margin:0", text: "Đang tải dữ liệu giám sát…" }));
    return;
  }

  const online = live?.online || {};
  const traffic = live?.traffic || {};
  const infra = live?.infrastructure || {};
  const sys = infra.host || infra.system || infra.os || infra;
  const pg = infra.postgres || infra.database || infra.db || {};
  const redis = infra.redis || {};
  const dockerInfo = infra.docker || null;
  const cap = live?.capacity || infra.capacity || {};
  const alerts = Array.isArray(live?.active_alerts) ? live.active_alerts : [];

  /* 1. Capacity Headroom Banner */
  const capStatus = String(cap.status || "healthy").toLowerCase();
  const capMeta = {
    healthy: { label: "Dư dả", cls: "ok" },
    elevated: { label: "Ổn định", cls: "ok" },
    warning: { label: "Cận trần", cls: "warn" },
    critical: { label: "Quá tải", cls: "danger" },
  }[capStatus] || { label: "Ổn định", cls: "ok" };

  const bottlenecks = Array.isArray(cap.bottlenecks) ? cap.bottlenecks : [];
  root.append(
    el("div", { className: `capacity-banner ${capMeta.cls}` }, [
      el("div", { style: "display:grid;gap:4px;min-width:0;flex:1" }, [
        el("div", { className: "row", style: "flex-wrap:wrap" }, [
          el("strong", { text: "Sức chịu tải hệ thống (Capacity Headroom)" }),
          el("span", {
            className: `mode-badge ${capMeta.cls === "danger" || capMeta.cls === "warn" ? "auto" : "review"}`,
            text: `${capMeta.label} · ${fmtNum(cap.headroom_pct ?? 100, 0)}%`,
          }),
        ]),
        el("div", {
          className: "tiny",
          style: "color:var(--text)",
          text: cap.recommendation || "Hệ thống đang vận hành trong ngưỡng an toàn.",
        }),
        bottlenecks.length
          ? el("div", { className: "tiny", text: `Điểm nghẽn: ${bottlenecks.join(" · ")}` })
          : null,
      ]),
    ])
  );

  /* Active Alerts Box */
  if (alerts.length) {
    const alertStack = el("div", { style: "display:grid;gap:6px;margin-bottom:12px" });
    for (const al of alerts) {
      const sev = String(al.severity || "critical").toLowerCase();
      alertStack.append(
        el("div", { className: `alert-card${sev === "warning" ? " warn" : ""}` }, [
          el("span", { text: `⚠ ${al.title || al.metric || "Cảnh báo"}: ${al.message || ""}` }),
          el("span", { className: "badge", text: sev.toUpperCase() }),
        ])
      );
    }
    root.append(alertStack);
  }

  /* 2. Live Presence & Traffic Row */
  const presenceSection = el("div", { className: "section", style: "margin-bottom:14px" }, [
    el("div", { className: "label", text: "Trực tuyến & Lưu lượng thời gian thực (90 giây / 5 phút)" }),
    el("div", { className: "stats-grid" }, [
      el("div", { className: "stat" }, [
        el("b", { text: fmtNum(online.online_users ?? 0) }),
        el("span", { className: "tiny", text: "Người dùng Online (90s)" }),
      ]),
      el("div", { className: "stat" }, [
        el("b", { text: fmtNum(online.online_guests ?? 0) }),
        el("span", { className: "tiny", text: "Khách (Guest) Online (90s)" }),
      ]),
      el("div", { className: "stat" }, [
        el("b", { text: `${fmtNum(traffic.rps ?? 0, 2)} / ${fmtNum(traffic.rpm ?? 0, 1)}` }),
        el("span", { className: "tiny", text: "RPS / RPM" }),
      ]),
      el("div", { className: "stat" }, [
        el("b", { text: `${fmtNum(traffic.p95_ms ?? 0, 1)} ms` }),
        el("span", { className: "tiny", text: `p95 Latency (p50: ${fmtNum(traffic.p50_ms ?? 0, 1)} ms)` }),
      ]),
      el("div", { className: "stat" }, [
        el("b", { text: `${fmtNum(traffic.error_5xx_pct ?? 0, 2)}%` }),
        el("span", { className: "tiny", text: `Lỗi 5xx (${fmtNum(traffic.error_5xx ?? 0)} / 4xx: ${fmtNum(traffic.error_4xx ?? 0)})` }),
      ]),
    ]),
  ]);
  root.append(presenceSection);

  /* 3. Infrastructure & Capacity Cards with Progress Bars */
  const cpuPct = sys.cpu_pct ?? 0;
  const apiCpuPct = sys.api_cpu_pct ?? 0;
  const ramPct = sys.ram_pct ?? 0;
  const apiRamMb = sys.api_ram_mb ?? 0;
  const diskPct = sys.disk_pct ?? 0;
  const diskFreeGb = sys.disk_free_gb ?? 0;
  const vpsCores = sys.vps_cpu_cores ?? 2;
  const vpsRamGb = sys.vps_ram_gb ?? 4;

  const poolSize = Number(pg.pool_size ?? pg.size ?? 0);
  const poolAvail = Number(pg.pool_available ?? pg.available ?? 0);
  const poolWaiting = Number(pg.pool_waiting ?? pg.requests_waiting ?? pg.waiting ?? 0);
  const poolUsedPct = poolSize > 0 ? ((poolSize - poolAvail) / poolSize) * 100 : 0;
  const dbCacheHit = pg.cache_hit_pct ?? 0;
  const dbSizeMb = pg.db_size_mb ?? 0;
  const dbMaxDiskGb = pg.db_max_disk_gb ?? 15;
  const dbDiskPct = pg.db_disk_used_pct ?? 0;
  const dbDiskFreeGb = pg.db_disk_free_gb ?? dbMaxDiskGb;

  const redisUsedMb = Number(redis.used_memory_mb ?? 0);
  const redisMaxMb = Number(redis.maxmemory_mb ?? 0);
  const redisMemPct = redisMaxMb > 0 ? (redisUsedMb / redisMaxMb) * 100 : 0;
  const redisHitPct = redis.hit_ratio_pct ?? 0;
  const redisEvicted = redis.evicted_keys ?? 0;

  const infraSection = el("div", { className: "section", style: "margin-bottom:14px" }, [
    el("div", { className: "row space-between", style: "flex-wrap:wrap;margin-bottom:8px" }, [
      el("div", { className: "label", style: "margin:0", text: "Hạ tầng VPS Backend, PostgreSQL & Redis" }),
      el("span", { className: "badge", text: `Mục tiêu VPS: ${vpsCores} vCPU · ${fmtNum(vpsRamGb, 0)} GB RAM · Trần DB: ${fmtNum(dbMaxDiskGb, 0)} GB` }),
    ]),
    el("div", { className: "monitor-grid" }, [
      buildMetricProgressCard(
        `CPU VPS (${vpsCores} Core)`,
        `${fmtNum(cpuPct, 1)}%`,
        `API Process: ${fmtNum(apiCpuPct, 1)}% · Net: ↓${fmtNum(sys.net_in_kbps ?? 0, 1)} / ↑${fmtNum(sys.net_out_kbps ?? 0, 1)} KB/s`,
        cpuPct
      ),
      buildMetricProgressCard(
        `RAM Container / VPS (${fmtNum(vpsRamGb, 0)} GB)`,
        `${fmtNum(ramPct, 1)}%`,
        `API RSS: ${fmtNum(apiRamMb, 1)} MB · Cgroup: ${fmtNum(sys.ram_used_mb ?? 0, 0)}/${fmtNum(sys.ram_total_mb ?? 0, 0)} MB`,
        ramPct,
        { warnAt: 75, dangerAt: 90 }
      ),
      buildMetricProgressCard(
        `Ổ đĩa DB (Trần ${fmtNum(dbMaxDiskGb, 0)} GB)`,
        `${fmtNum(dbSizeMb, 1)} MB (${fmtNum(dbDiskPct, 2)}%)`,
        `Còn lại DB: ${fmtNum(dbDiskFreeGb, 2)} GB · Disk Host: ${fmtNum(diskPct, 1)}% (${fmtNum(diskFreeGb, 0)} GB trống)`,
        dbDiskPct,
        { warnAt: 75, dangerAt: 85 }
      ),
      buildMetricProgressCard(
        "PostgreSQL Pool",
        `${poolAvail}/${poolSize} rảnh`,
        `Đang chờ: ${poolWaiting} · Cache Hit: ${fmtNum(dbCacheHit, 1)}% · DB: ${fmtNum(dbSizeMb, 1)} MB`,
        poolUsedPct,
        { warnAt: 70, dangerAt: 90 }
      ),
      buildMetricProgressCard(
        "Redis Cache",
        redisMaxMb > 0 ? `${fmtNum(redisUsedMb, 1)} / ${fmtNum(redisMaxMb, 0)} MB` : `${fmtNum(redisUsedMb, 1)} MB`,
        `Hit ratio: ${fmtNum(redisHitPct, 1)}% · Evicted: ${fmtNum(redisEvicted)} · Trạng thái: ${redis.ok === false ? "Mất kết nối" : "OK"}`,
        redisMemPct,
        { warnAt: 75, dangerAt: 90 }
      ),
    ]),
  ]);
  root.append(infraSection);

  /* 3b. Docker Containers Table (when Docker socket / proxy is available) */
  if (dockerInfo?.available && Array.isArray(dockerInfo.containers) && dockerInfo.containers.length) {
    const sum = dockerInfo.summary || {};
    const dockerTbody = el("tbody");
    for (const c of dockerInfo.containers) {
      const memPct = Number(c.mem_pct ?? 0);
      const barCls = memPct >= 85 ? "danger" : memPct >= 70 ? "warn" : "ok";
      const limitStr = c.mem_limit_mb >= 1024
        ? `${fmtNum(c.mem_limit_mb / 1024, 2)} GB`
        : `${fmtNum(c.mem_limit_mb, 0)} MB`;
      dockerTbody.append(
        el("tr", {}, [
          el("td", {}, [
            el("strong", { text: c.service || c.name }),
            el("div", { className: "tiny", text: c.name }),
          ]),
          el("td", {}, [
            el("span", {
              className: `badge${c.state === "running" ? "" : " warn"}`,
              text: c.state || "unknown",
            }),
          ]),
          el("td", { text: `${fmtNum(c.cpu_pct ?? 0, 2)}%` }),
          el("td", { text: `${fmtNum(c.mem_used_mb ?? 0, 1)} MB / ${limitStr}` }),
          el("td", {}, [
            el("div", { className: "row space-between", style: "gap:6px;min-width:90px" }, [
              el("span", { className: "tiny", text: `${fmtNum(memPct, 1)}%` }),
            ]),
            el("div", { className: "metric-bar", style: "margin-top:3px" }, [
              el("div", {
                className: `metric-bar-fill ${barCls}`,
                style: `width:${Math.max(0, Math.min(100, memPct))}%`,
              }),
            ]),
          ]),
          el("td", { text: `↓ ${fmtNum(c.net_rx_mb ?? 0, 2)} MB / ↑ ${fmtNum(c.net_tx_mb ?? 0, 2)} MB` }),
        ])
      );
    }

    const totalLimitStr = Number(sum.total_mem_limit_mb ?? 0) >= 1024
      ? `${fmtNum(Number(sum.total_mem_limit_mb) / 1024, 2)} GB`
      : `${fmtNum(sum.total_mem_limit_mb ?? 0, 0)} MB`;
    const dockerSummaryText =
      `${sum.running_count ?? 0}/${sum.total_count ?? dockerInfo.containers.length} đang chạy · ` +
      `Tổng CPU: ${fmtNum(sum.total_cpu_pct ?? 0, 2)}% · ` +
      `Tổng RAM: ${fmtNum(sum.total_mem_used_mb ?? 0, 1)} MB / ${totalLimitStr} (${fmtNum(sum.total_mem_pct ?? 0, 1)}%) · ` +
      `Net: ↓${fmtNum(sum.total_net_rx_mb ?? 0, 2)} / ↑${fmtNum(sum.total_net_tx_mb ?? 0, 2)} MB`;

    root.append(
      el("div", { className: "section", style: "margin-bottom:14px" }, [
        el("div", { className: "row space-between", style: "flex-wrap:wrap;margin-bottom:8px" }, [
          el("div", { className: "label", style: "margin:0", text: "Docker Containers (Thời gian thực)" }),
          el("span", { className: "badge", text: dockerSummaryText }),
        ]),
        el("div", { className: "table-wrap" }, [
          el("table", { className: "data-table" }, [
            el("thead", {}, [
              el("tr", {}, [
                el("th", { text: "Container" }),
                el("th", { text: "Trạng thái" }),
                el("th", { text: "CPU (%)" }),
                el("th", { text: "Memory Usage / Limit" }),
                el("th", { text: "Memory (%)" }),
                el("th", { text: "Network I/O" }),
              ]),
            ]),
            dockerTbody,
          ]),
        ]),
      ])
    );
  }

  /* 4. User, AI & MCP Analytics Section */
  if (analytics) {
    const users = analytics.engagement || analytics.users || analytics;
    const funnel = analytics.funnel || analytics.signup_funnel || {};
    const dau = users.dau ?? analytics.dau ?? 0;
    const wau = users.wau ?? analytics.wau ?? 0;
    const mau = users.mau ?? analytics.mau ?? 0;
    const signups = funnel.signups ?? funnel.total_signups ?? analytics.new_users ?? 0;
    const verified = funnel.verified ?? funnel.verified_users ?? analytics.verified_users ?? 0;
    const verifiedRate = signups > 0 ? (verified / signups) * 100 : 0;

    const propStats = analytics.proposal_stats || analytics.proposals || {};
    const propApproved = Number(propStats.applied ?? propStats.approved ?? 0);
    const propRejected = Number(propStats.rejected ?? 0);
    const propDraft = Number(propStats.draft ?? propStats.pending ?? 0);
    const propDecided = propApproved + propRejected;
    const propApprovePct = propDecided > 0 ? (propApproved / propDecided) * 100 : 0;

    const aiByModel = Array.isArray(analytics.ai_usage_by_model) ? analytics.ai_usage_by_model : [];
    const mcpByTool = Array.isArray(analytics.mcp_usage_by_tool) ? analytics.mcp_usage_by_tool : [];
    const topRepos = Array.isArray(analytics.top_public_repos) ? analytics.top_public_repos : [];
    const totalMcpCalls = mcpByTool.reduce((acc, it) => acc + Number(it.calls ?? it.count ?? 0), 0);

    const analyticsSummary = el("div", { className: "section", style: "margin-bottom:14px" }, [
      el("div", { className: "label", text: `Phân tích Người dùng, AI & MCP (${state.adminMonitorRange})` }),
      el("div", { className: "stats-grid" }, [
        el("div", { className: "stat" }, [
          el("b", { text: `${fmtNum(dau)} / ${fmtNum(wau)} / ${fmtNum(mau)}` }),
          el("span", { className: "tiny", text: "DAU / WAU / MAU" }),
        ]),
        el("div", { className: "stat" }, [
          el("b", { text: `${fmtNum(verified)} / ${fmtNum(signups)}` }),
          el("span", { className: "tiny", text: `Đăng ký → Xác minh (${fmtNum(verifiedRate, 1)}%)` }),
        ]),
        el("div", { className: "stat" }, [
          el("b", { text: fmtNum(totalMcpCalls) }),
          el("span", { className: "tiny", text: `Lượt gọi MCP (${mcpByTool.length} công cụ)` }),
        ]),
        el("div", { className: "stat" }, [
          el("b", { text: `${fmtNum(propApproved)} / ${fmtNum(propRejected)}` }),
          el("span", { className: "tiny", text: `Đề xuất Duyệt/Từ chối (${fmtNum(propApprovePct, 0)}% · Nháp: ${propDraft})` }),
        ]),
      ]),
    ]);
    root.append(analyticsSummary);

    /* AI Usage by Model Table */
    const aiTableBody = el("tbody");
    if (!aiByModel.length) {
      aiTableBody.append(el("tr", {}, [el("td", { colspan: "4", className: "tiny", text: "Chưa có dữ liệu AI trong khoảng thời gian này." })]));
    } else {
      for (const m of aiByModel) {
        aiTableBody.append(el("tr", {}, [
          el("td", { text: m.model_id || m.model_key || "—" }),
          el("td", { text: fmtNum(m.questions ?? m.messages ?? m.calls ?? 0) }),
          el("td", { text: fmtNum(m.total_tokens ?? m.tokens ?? 0) }),
          el("td", { text: fmtNum(m.total_cost_credits ?? m.cost_credits ?? m.cost ?? 0, 6) }),
        ]));
      }
    }

    /* Top Public Repos Table */
    const topReposBody = el("tbody");
    if (!topRepos.length) {
      topReposBody.append(el("tr", {}, [el("td", { colspan: "4", className: "tiny", text: "Chưa có kho công khai nổi bật." })]));
    } else {
      for (const r of topRepos.slice(0, 10)) {
        topReposBody.append(el("tr", {}, [
          el("td", { text: r.name || "—" }),
          el("td", { text: `👁 ${fmtNum(r.view_count ?? 0)}` }),
          el("td", { text: `⎘ ${fmtNum(r.clone_count ?? 0)}` }),
          el("td", { text: `▲ ${fmtNum(r.upvotes ?? 0)}` }),
        ]));
      }
    }

    root.append(
      el("div", { className: "grid2" }, [
        el("div", { className: "section" }, [
          el("div", { className: "label", text: "Sử dụng AI theo Model" }),
          el("div", { className: "table-wrap" }, [
            el("table", { className: "data-table" }, [
              el("thead", {}, [
                el("tr", {}, [
                  el("th", { text: "Model" }),
                  el("th", { text: "Câu hỏi" }),
                  el("th", { text: "Tokens" }),
                  el("th", { text: "Credits" }),
                ]),
              ]),
              aiTableBody,
            ]),
          ]),
        ]),
        el("div", { className: "section" }, [
          el("div", { className: "label", text: "Top Kho công khai (Xem / Sao chép)" }),
          el("div", { className: "table-wrap" }, [
            el("table", { className: "data-table" }, [
              el("thead", {}, [
                el("tr", {}, [
                  el("th", { text: "Kho tri thức" }),
                  el("th", { text: "Lượt xem" }),
                  el("th", { text: "Sao chép" }),
                  el("th", { text: "Ủng hộ" }),
                ]),
              ]),
              topReposBody,
            ]),
          ]),
        ]),
      ])
    );
  }
}

async function loadAdminMonitor({ silent = false, includeAnalytics = true } = {}) {
  if (!isAdmin()) return;
  try {
    const reqs = [api("GET", "/api/v1/admin/live-overview")];
    if (includeAnalytics || !adminAnalyticsCache) {
      reqs.push(api("GET", `/api/v1/admin/analytics?range=${encodeURIComponent(state.adminMonitorRange)}`));
    }
    const [liveRes, analyticsRes] = await Promise.all(reqs);
    adminLiveCache = liveRes;
    if (analyticsRes !== undefined) adminAnalyticsCache = analyticsRes;

    const stamp = new Date().toLocaleTimeString("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    const badge = $("adminMonitorUpdatedAt");
    if (badge) badge.textContent = `Cập nhật: ${stamp} · Tự làm mới 30s`;

    renderAdminMonitor(adminLiveCache, adminAnalyticsCache);
  } catch (err) {
    if (!silent) toast(err.message || "Không thể tải dữ liệu giám sát hệ thống.");
  }
}

async function loadAdmin() {
  if (!isAdmin()) return;
  updateAdminDockerTabVisibility();
  setAdminTab(state.adminTab || "overview");
}

async function loadAdminOverview() {
  if (!isAdmin()) return;
  try {
    const [statsData, users] = await Promise.all([
      api("GET", "/api/v1/admin/statistics"),
      api("GET", "/api/v1/admin/users"),
    ]);
    renderAdminStats(statsData.latest);
    $("adminUserCount").textContent = String(users.length);
    const tbody = $("adminUsersBody");
    tbody.replaceChildren();
    for (const u of users) {
      const nextStatus = u.status === "disabled" ? "active" : "disabled";
      tbody.append(el("tr", {}, [
        el("td", { text: u.email }),
        el("td", { text: u.username || "—" }),
        el("td", { text: u.role }),
        el("td", { text: u.status }),
        el("td", { text: String(u.repo_count) }),
        el("td", {}, [
          u.id === state.user.id
            ? el("span", { className: "tiny", text: "(Bạn)" })
            : el("button", {
                type: "button",
                className: `btn small ${nextStatus === "disabled" ? "danger" : ""}`,
                text: nextStatus === "disabled" ? "Khóa" : "Mở khóa",
                onClick: async () => {
                  await api("PATCH", `/api/v1/admin/users/${u.id}`, { status: nextStatus });
                  toast(`Đã cập nhật trạng thái ${u.email} → ${nextStatus}`);
                  loadAdminOverview();
                },
              }),
        ]),
      ]));
    }
  } catch (err) { toast(err.message); }
}

async function updateAdminReport(report, payload, successMsg) {
  try {
    await api("PATCH", `/api/v1/admin/reports/${report.id}`, payload);
    toast(successMsg);
    await loadAdminReports();
  } catch (err) {
    toast(err.message);
  }
}

async function loadAdminReports() {
  if (!isAdmin()) return;
  try {
    const statusFilter = $("adminReportStatusFilter")?.value || "";
    const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : "";
    const reports = await api("GET", `/api/v1/admin/reports${qs}`);
    $("adminReportCount").textContent = String(reports.length);
    const tbody = $("adminReportsBody");
    tbody.replaceChildren();
    if (!reports.length) {
      tbody.append(el("tr", {}, [el("td", { colspan: "6", className: "tiny", text: "Không có báo cáo nào." })]));
      return;
    }
    for (const rep of reports) {
      const statusText = REPORT_STATUS_LABELS[rep.status] || rep.status;
      tbody.append(el("tr", {}, [
        el("td", { className: "tiny", text: formatDateTime(rep.created_at) }),
        el("td", {}, [
          el("div", { text: rep.repository_name || rep.repository_id }),
          el("div", { className: "tiny", text: `Hiển thị: ${rep.repository_visibility || "—"}` }),
        ]),
        el("td", { text: rep.reporter_username || rep.reporter_id || "—" }),
        el("td", { text: rep.reason || "" }),
        el("td", {}, [el("span", { className: "badge", text: statusText })]),
        el("td", {}, [
          el("div", { className: "toolbar" }, [
            el("button", {
              type: "button",
              className: "btn small",
              disabled: rep.status === "reviewing",
              text: "Đang xử lý",
              onClick: () => updateAdminReport(rep, { status: "reviewing" }, "Đã chuyển báo cáo sang Đang xử lý."),
            }),
            el("button", {
              type: "button",
              className: "btn small primary",
              disabled: rep.status === "resolved",
              text: "Đã xử lý",
              onClick: () => updateAdminReport(rep, { status: "resolved" }, "Đã đánh dấu báo cáo Đã xử lý."),
            }),
            el("button", {
              type: "button",
              className: "btn small danger",
              text: "Ẩn kho & Đóng",
              onClick: () => {
                if (!confirm(`Chuyển kho "${rep.repository_name}" sang private và đóng báo cáo này?`)) return;
                updateAdminReport(
                  rep,
                  { status: "resolved", hide_repository: true },
                  `Đã ẩn kho "${rep.repository_name}" và đóng báo cáo.`
                );
              },
            }),
          ]),
        ]),
      ]));
    }
  } catch (err) { toast(err.message); }
}

async function loadAdminLogs() {
  if (!isAdmin()) return;
  try {
    const [auditLogs, importJobs] = await Promise.all([
      api("GET", "/api/v1/admin/audit-logs?limit=100"),
      api("GET", "/api/v1/admin/import-jobs?limit=100"),
    ]);

    $("adminAuditLogsCount").textContent = String(auditLogs.length);
    const auditBody = $("adminAuditLogsBody");
    auditBody.replaceChildren();
    if (!auditLogs.length) {
      auditBody.append(el("tr", {}, [el("td", { colspan: "6", className: "tiny", text: "Chưa có nhật ký kiểm toán." })]));
    } else {
      for (const log of auditLogs) {
        auditBody.append(el("tr", {}, [
          el("td", { className: "tiny", text: formatDateTime(log.created_at) }),
          el("td", { text: log.actor_username || log.actor_id || "system" }),
          el("td", { text: log.action || "—" }),
          el("td", { text: log.resource_type ? `${log.resource_type}${log.resource_id ? ` · ${log.resource_id.slice(0, 8)}` : ""}` : "—" }),
          el("td", { text: log.source || "—" }),
          el("td", {}, [el("span", { className: "badge", text: log.result || "—" })]),
        ]));
      }
    }

    $("adminImportJobsCount").textContent = String(importJobs.length);
    const jobBody = $("adminImportJobsBody");
    jobBody.replaceChildren();
    if (!importJobs.length) {
      jobBody.append(el("tr", {}, [el("td", { colspan: "5", className: "tiny", text: "Chưa có lịch sử nhập dữ liệu." })]));
    } else {
      for (const job of importJobs) {
        jobBody.append(el("tr", {}, [
          el("td", { className: "tiny", text: formatDateTime(job.created_at) }),
          el("td", { text: job.username || job.user_id || "—" }),
          el("td", { text: job.repository_name || job.repository_id || "—" }),
          el("td", {}, [el("span", { className: "badge", text: job.status || "—" })]),
          el("td", { className: "tiny", text: job.error_summary || "—" }),
        ]));
      }
    }
  } catch (err) { toast(err.message); }
}

function renderAdminStats(latest) {
  const grid = $("adminStatsGrid");
  grid.replaceChildren();
  if (!latest) {
    grid.append(el("div", { className: "notice", text: "Chưa có snapshot thống kê. Nhấn 'Làm mới thống kê' để tổng hợp." }));
    return;
  }
  const cards = [
    ["Tài khoản", latest.user_count],
    ["Tổng kho", latest.repository_count],
    ["Kho Public", latest.public_repository_count],
    ["Kho mẫu", latest.sample_repository_count],
    ["Tổng Node", latest.node_count],
    ["Tổng Edge", latest.edge_count],
  ];
  for (const [label, val] of cards) {
    grid.append(el("div", { className: "stat" }, [el("b", { text: String(val) }), el("span", { className: "tiny", text: label })]));
  }
}

/* --- HUMAN-FRIENDLY AUTH & EDITOR DIALOGS --- */
function field(labelText, control) {
  return el("label", { className: "field" }, [el("span", { text: labelText }), control]);
}

function openAuthModal(mode = "login", { hint = "" } = {}) {
  state.authMode = mode;
  $("authError").textContent = "";
  $("authDevHint").classList.add("hidden");

  const infoHint = $("authInfoHint");
  if (hint) {
    infoHint.textContent = hint;
    infoHint.classList.remove("hidden");
  } else {
    infoHint.textContent = "";
    infoHint.classList.add("hidden");
  }

  const meta = {
    login: {
      title: "Chào mừng trở lại",
      subtitle: "Đăng nhập để tạo và quản lý kho tri thức của riêng bạn.",
      submit: "Đăng nhập",
      showSocial: true,
    },
    register: {
      title: "Tạo tài khoản mới",
      subtitle: "Bắt đầu xây dựng bản đồ tri thức 2D & 3D cá nhân.",
      submit: "Tạo tài khoản",
      showSocial: true,
    },
    verify: {
      title: "Xác minh email",
      subtitle: "Nhập mã OTP 6 chữ số đã gửi tới hộp thư của bạn.",
      submit: "Xác minh & tiếp tục",
      showSocial: false,
    },
    forgot: {
      title: "Khôi phục mật khẩu",
      subtitle: "Nhập email để nhận mã OTP và đặt lại mật khẩu mới.",
      submit: "Đặt lại mật khẩu",
      showSocial: false,
    },
  };
  const cfg = meta[mode] || meta.login;
  $("authTitle").textContent = cfg.title;
  $("authSubtitle").textContent = cfg.subtitle;
  $("authSubmitBtn").textContent = cfg.submit;
  $("authSocialBlock").classList.toggle("hidden", !cfg.showSocial);

  const box = $("authFields");
  box.replaceChildren();
  if (mode === "login") {
    box.append(
      field("Email", el("input", { id: "aEmail", className: "input", type: "email", required: true, placeholder: "email@example.com" })),
      field("Mật khẩu", el("input", { id: "aPass", className: "input", type: "password", required: true, placeholder: "Nhập mật khẩu" }))
    );
  } else if (mode === "register") {
    box.append(
      field("Email", el("input", { id: "aEmail", className: "input", type: "email", required: true, placeholder: "email@example.com" })),
      field("Tên hiển thị", el("input", { id: "aUser", className: "input", required: true, placeholder: "VD: minh_nguyen" })),
      field("Mật khẩu", el("input", { id: "aPass", className: "input", type: "password", required: true, minlength: 8, placeholder: "Tối thiểu 8 ký tự" }))
    );
  } else if (mode === "verify") {
    box.append(
      field("Email đã đăng ký", el("input", { id: "aEmail", className: "input", type: "email", required: true, value: state.pendingEmail, placeholder: "email@example.com" })),
      field("Mã xác minh (OTP)", el("input", { id: "aOtp", className: "input", required: true, placeholder: "Nhập mã 6 chữ số" }))
    );
  } else {
    const reqBtn = el("button", {
      type: "button",
      className: "btn small",
      text: "Gửi mã xác minh qua email",
      onClick: async () => {
        $("authError").textContent = "";
        try {
          const r = await api("POST", "/api/v1/auth/forgot-password", { email: $("aEmail").value.trim() });
          if (r.dev_otp) {
            $("authDevHint").textContent = `DEV OTP: ${r.dev_otp}`;
            $("authDevHint").classList.remove("hidden");
          }
          toast(r.message);
        } catch (err) { $("authError").textContent = err.message; }
      },
    });
    box.append(
      field("Email", el("input", { id: "aEmail", className: "input", type: "email", required: true, placeholder: "email@example.com" })),
      reqBtn,
      field("Mã xác minh (OTP)", el("input", { id: "aOtp", className: "input", required: true, placeholder: "Nhập mã 6 chữ số" })),
      field("Mật khẩu mới", el("input", { id: "aPass", className: "input", type: "password", required: true, minlength: 8, placeholder: "Tối thiểu 8 ký tự" }))
    );
  }

  const footer = $("authFooterLinks");
  footer.replaceChildren();
  const addFooterLink = (text, onClick) => {
    footer.append(el("button", { type: "button", text, onClick }));
  };
  if (mode === "login") {
    addFooterLink("Chưa có tài khoản? Đăng ký", () => openAuthModal("register"));
    addFooterLink("Quên mật khẩu?", () => openAuthModal("forgot"));
    addFooterLink("Nhập mã xác minh email", () => openAuthModal("verify"));
    addFooterLink("Khám phá Cộng đồng không cần đăng nhập", () => { $("authDialog").close(); setView("community"); });
  } else if (mode === "register") {
    addFooterLink("Đã có tài khoản? Đăng nhập", () => openAuthModal("login"));
    addFooterLink("Nhập mã xác minh email", () => openAuthModal("verify"));
    addFooterLink("Khám phá Cộng đồng không cần đăng nhập", () => { $("authDialog").close(); setView("community"); });
  } else if (mode === "verify") {
    addFooterLink("Quay lại đăng nhập", () => openAuthModal("login"));
    addFooterLink("Tạo tài khoản khác", () => openAuthModal("register"));
  } else {
    addFooterLink("Quay lại đăng nhập", () => openAuthModal("login"));
    addFooterLink("Tạo tài khoản mới", () => openAuthModal("register"));
  }

  if (!$("authDialog").open) $("authDialog").showModal();
}

function openEditor(title, saveText, buildFn, onSubmit) {
  $("editorTitle").textContent = title;
  $("editorSaveBtn").textContent = saveText;
  $("editorSaveBtn").disabled = false;
  $("editorError").textContent = "";
  const box = $("editorFields");
  box.replaceChildren();
  buildFn(box);
  state.editorSubmit = onSubmit;
  $("editorDialog").showModal();
}

function openRepoEditor(existing, { isSample = false } = {}) {
  let nameIn, descIn, visIn;
  openEditor(existing ? "Chỉnh sửa kho" : isSample ? "Tạo kho mẫu (Admin)" : "Tạo kho tri thức", "Lưu kho", (box) => {
    nameIn = el("input", { className: "input", required: true, value: existing?.name || "" });
    descIn = el("textarea", { className: "textarea" });
    descIn.value = existing?.description || "";
    visIn = el("select", { className: "select" }, [
      el("option", { value: "private", text: "Private (Riêng tư)" }),
      el("option", { value: "public", text: "Public (Công khai)" }),
    ]);
    visIn.value = existing?.visibility || (isSample ? "public" : "private");
    box.append(field("Tên kho *", nameIn), field("Mô tả", descIn), field("Hiển thị", visIn));
  }, async () => {
    const body = { name: nameIn.value.trim(), description: descIn.value, visibility: visIn.value };
    const saved = existing
      ? await api("PUT", `/api/v1/repositories/${existing.id}`, { ...body, version: existing.version })
      : isSample
        ? await api("POST", "/api/v1/admin/sample-repositories", body)
        : await api("POST", "/api/v1/repositories", body);
    $("editorDialog").close();
    await loadReposAndInitialSnapshot(saved.id);
    toast(`Đã lưu kho "${saved.name}".`);
  });
}

function openNodeEditor(existing) {
  const repo = state.snapshot?.repository;
  if (!repo) return;
  let nameIn, aliasIn, catIn, briefIn, descIn, filesIn, symbolsIn, autoIn;
  const sections = (existing?.sections || []).map((s) => ({ title: s.title || "", content: s.content || "" }));
  const selectedNbs = new Set(existing?.neighbors || []);

  openEditor(existing ? `Sửa Node: ${existing.name}` : "Tạo Node mới", "Lưu Node", (box) => {
    nameIn = el("input", { className: "input", required: true, value: existing?.name || "" });
    aliasIn = el("input", { className: "input", value: (existing?.aliases || []).join(", "), placeholder: "Tên khác, cách nhau dấu phẩy" });
    catIn = el("input", { className: "input", value: (existing?.categories || []).join(", "), placeholder: "VD: Backend, Database" });
    briefIn = el("textarea", { className: "textarea" }); briefIn.value = existing?.brief || "";
    descIn = el("textarea", { className: "textarea", style: "min-height:110px", placeholder: "Nội dung chi tiết... Gõ @ để liên kết Node" });
    descIn.value = existing?.description || "";
    attachMentionAutocomplete(descIn, () => existing?.id || null);

    const existingMeta = existing?.metadata && typeof existing.metadata === "object" ? existing.metadata : {};
    const existingFiles = Array.isArray(existingMeta.files)
      ? existingMeta.files.map((item) => String(item || "").trim()).filter(Boolean)
      : [];
    const existingSymbols = Array.isArray(existingMeta.symbols)
      ? existingMeta.symbols.map((item) => String(item || "").trim()).filter(Boolean)
      : [];
    const hasExistingSourceBinding = existingFiles.length > 0 || existingSymbols.length > 0;
    filesIn = el("input", {
      className: "input smallInput",
      value: existingFiles.join(", "),
      placeholder: "VD: backend/src/knn/interfaces/mcp/server.py, frontend/app/app.js",
    });
    symbolsIn = el("input", {
      className: "input smallInput",
      value: existingSymbols.join(", "),
      placeholder: "VD: resolve_mcp_context, openNodeEditor",
    });
    const sourcePanel = el("div", {
      id: "nodeSourceBindingPanel",
      className: `section source-binding-panel${hasExistingSourceBinding ? "" : " hidden"}`,
    }, [
      el("div", { className: "grid2" }, [
        field("Đường dẫn file (files)", filesIn),
        field("Hàm / Class / Symbol (symbols)", symbolsIn),
      ]),
    ]);
    const sourceToggleBtn = el("button", {
      type: "button",
      id: "toggleSourceBindingBtn",
      className: "btn small source-binding-toggle",
      "aria-expanded": hasExistingSourceBinding ? "true" : "false",
      "aria-controls": "nodeSourceBindingPanel",
      text: "Gắn kết mã nguồn - Thích hợp cho kho code base",
      onClick: () => {
        const willExpand = sourcePanel.classList.contains("hidden");
        sourcePanel.classList.toggle("hidden", !willExpand);
        sourceToggleBtn.setAttribute("aria-expanded", willExpand ? "true" : "false");
        if (willExpand) filesIn.focus();
      },
    });
    const codeAnchorGroup = el("div", { className: "source-binding-wrap" }, [
      el("div", { className: "row" }, [sourceToggleBtn]),
      sourcePanel,
    ]);

    const secWrap = el("div");
    const drawSections = () => {
      secWrap.replaceChildren();
      sections.forEach((s, idx) => {
        const ti = el("input", { className: "input smallInput", value: s.title, placeholder: "Tiêu đề phần phụ" });
        const ci = el("textarea", { className: "textarea", placeholder: "Nội dung phần phụ" }); ci.value = s.content;
        ti.oninput = () => { s.title = ti.value; };
        ci.oninput = () => { s.content = ci.value; };
        secWrap.append(el("div", { className: "section-editor-row" }, [
          el("div", { className: "row space-between" }, [
            el("span", { className: "tiny", text: `Phần phụ #${idx + 1}` }),
            el("button", { type: "button", className: "btn small danger", text: "Xóa", onClick: () => { sections.splice(idx, 1); drawSections(); } }),
          ]),
          ti, ci,
        ]));
      });
    };
    drawSections();

    const otherNodes = (state.snapshot.nodes || [])
      .filter((n) => n.id !== existing?.id)
      .sort((a, b) => Number(selectedNbs.has(b.id)) - Number(selectedNbs.has(a.id)) || a.name.localeCompare(b.name, "vi"));
    const nbCountBadge = el("span", { className: "count", text: `${selectedNbs.size} đã chọn` });
    const nbSearchIn = el("input", {
      className: "input smallInput",
      type: "search",
      placeholder: "Tìm Node cần liên kết...",
      "aria-label": "Tìm Node cần liên kết",
    });
    const nbWrap = el("div", { className: "checks-grid" });
    const nbEmpty = el("div", {
      className: `tiny${otherNodes.length ? " hidden" : ""}`,
      text: otherNodes.length ? "Không có Node phù hợp." : "Chưa có Node khác để liên kết.",
      style: "margin-top:6px",
    });
    const nbEntries = [];
    for (const other of otherNodes) {
      const cb = el("input", { type: "checkbox" });
      cb.checked = selectedNbs.has(other.id);
      cb.onchange = () => {
        cb.checked ? selectedNbs.add(other.id) : selectedNbs.delete(other.id);
        nbCountBadge.textContent = `${selectedNbs.size} đã chọn`;
      };
      const card = el("label", { className: "check-card" }, [cb, el("span", { text: other.name })]);
      nbWrap.append(card);
      nbEntries.push({ node: other, card });
    }
    nbSearchIn.oninput = () => {
      const q = nbSearchIn.value.trim().toLocaleLowerCase("vi");
      let visibleCount = 0;
      for (const { node, card } of nbEntries) {
        const matched =
          !q ||
          node.name.toLocaleLowerCase("vi").includes(q) ||
          (node.aliases || []).some((a) => a.toLocaleLowerCase("vi").includes(q)) ||
          (node.categories || []).some((c) => c.toLocaleLowerCase("vi").includes(q));
        card.classList.toggle("hidden", !matched);
        if (matched) visibleCount += 1;
      }
      nbEmpty.textContent = otherNodes.length ? "Không có Node phù hợp." : "Chưa có Node khác để liên kết.";
      nbEmpty.classList.toggle("hidden", visibleCount > 0);
    };

    autoIn = el("input", { type: "checkbox" }); autoIn.checked = true;
    const descField = el("label", { className: "field" }, [
      el("span", { text: "Nội dung chính (Description)" }),
      descIn,
      el("div", { className: "tiny", text: "Mẹo: gõ @ để chọn & liên kết Node có sẵn, hoặc gõ new(Tên mới) để tự tạo & liên kết Node mới." }),
    ]);

    box.append(
      field("Tên Node *", nameIn),
      field("Tên gọi khác (Aliases)", aliasIn),
      field("Phân loại (Categories)", catIn),
      field("Tóm tắt (Brief)", briefIn),
      descField,
      codeAnchorGroup,
      el("div", {}, [
        el("div", { className: "row space-between", style: "margin-bottom:6px" }, [
          el("span", { className: "label", text: "Nội dung phụ" }),
          el("button", { type: "button", className: "btn small", text: "+ Thêm nội dung", onClick: () => { sections.push({ title: "", content: "" }); drawSections(); } }),
        ]),
        secWrap,
      ]),
      el("div", {}, [
        el("div", { className: "row space-between", style: "margin-bottom:6px" }, [
          el("span", { className: "label", style: "margin:0", text: "Liên kết thủ công" }),
          nbCountBadge,
        ]),
        nbSearchIn,
        nbWrap,
        nbEmpty,
      ]),
      el("label", { className: "row" }, [autoIn, el("span", { className: "tiny", text: "Tự động quét Description chính để thêm liên kết" })])
    );
  }, async () => {
    closeMentionMenu();
    const payload = {
      name: nameIn.value.trim(),
      aliases: parseCsv(aliasIn.value),
      categories: parseCsv(catIn.value),
      brief: briefIn.value,
      description: descIn.value,
      sections,
      neighbors: [...selectedNbs],
      auto_link: autoIn.checked,
      metadata: {
        ...(existing?.metadata || {}),
        files: parseCsv(filesIn.value),
        symbols: parseCsv(symbolsIn.value),
      },
    };
    const saved = existing
      ? await api("PUT", `/api/v1/repositories/${repo.id}/nodes/${existing.id}`, { ...payload, version: existing.version })
      : await api("POST", `/api/v1/repositories/${repo.id}/nodes`, payload);
    $("editorDialog").close();
    await loadReposAndInitialSnapshot(repo.id, saved.id);
    notifyNodeSaved(saved, payload.name);
  });
}

function openDeleteNodeModal(targetNode = null) {
  const repo = state.snapshot?.repository;
  const node = targetNode || state.snapshot?.nodes.find((n) => n.id === state.activeNodeId);
  if (!repo || !node) return;
  const others = state.snapshot.nodes.filter((n) => n.id !== node.id);
  let modeSel, targetSel;
  openEditor(`Xóa Node "${node.name}"`, "Xác nhận xóa", (box) => {
    modeSel = el("select", { className: "select" }, [
      el("option", { value: "plain", text: "Xóa Node và toàn bộ liên kết của Node này" }),
      ...(others.length && node.neighbors.length
        ? [el("option", { value: "reconnect", text: "Xóa Node và chuyển các liên kết hàng xóm sang Node đích" })]
        : []),
    ]);
    targetSel = el("select", { className: "select" }, others.map((n) => el("option", { value: n.id, text: n.name })));
    const targetWrap = field("Node nhận liên kết (BR-11)", targetSel);
    targetWrap.classList.add("hidden");
    modeSel.onchange = () => targetWrap.classList.toggle("hidden", modeSel.value !== "reconnect");
    box.append(field("Tùy chọn xóa", modeSel), targetWrap);
  }, async () => {
    const body = { version: node.version };
    if (modeSel.value === "reconnect" && targetSel.value) body.reconnect_to = targetSel.value;
    const res = await api("DELETE", `/api/v1/repositories/${repo.id}/nodes/${node.id}`, body);
    $("editorDialog").close();
    await loadReposAndInitialSnapshot(repo.id, res.home_node_id);
    toast(`Đã xóa Node "${node.name}".`);
  });
}

function choiceField(title, name, choices) {
  const rows = choices.map(([value, label], index) =>
    el("label", { className: "choice-row" }, [
      el("input", { type: "radio", name, value, checked: index === 0 }),
      el("span", { text: label }),
    ])
  );
  return el("fieldset", { className: "choice-field" }, [
    el("legend", { text: title }),
    el("div", { className: "choice-list" }, rows),
  ]);
}

function openBulkUnlinkModal() {
  const repo = state.snapshot?.repository;
  if (!repo) return;
  const cats = Object.keys(graph.colors || {});
  let scope = cats.length ? "category" : "all";
  let category = cats[0];
  openEditor("Hủy liên kết hàng loạt", "Xác nhận hủy", (box) => {
    const scopeField = choiceField("Phạm vi", "unlinkScope", [
      ...(cats.length ? [["category", "Theo phân loại (BR-12)"]] : []),
      ["all", "Toàn bộ liên kết trong kho"],
    ]);
    const catWrap = choiceField("Chọn phân loại", "category", cats.map(c => [c, c]));
    const previewWrap = el("div");

    const updatePreview = () => {
      catWrap.classList.toggle("hidden", scope !== "category");
      const nodes = state.snapshot?.nodes || [];
      const edgeKeys = new Set();
      let affectedNodes = [];

      if (scope === "category") {
        const catNodes = nodes.filter((n) => (n.categories || []).includes(category));
        affectedNodes = catNodes.filter((n) => (n.neighbors || []).length > 0);
        for (const n of catNodes) {
          for (const nbId of n.neighbors || []) {
            const key = n.id < nbId ? `${n.id}::${nbId}` : `${nbId}::${n.id}`;
            edgeKeys.add(key);
          }
        }
      } else {
        affectedNodes = nodes.filter((n) => (n.neighbors || []).length > 0);
        for (const n of nodes) {
          for (const nbId of n.neighbors || []) {
            const key = n.id < nbId ? `${n.id}::${nbId}` : `${nbId}::${n.id}`;
            edgeKeys.add(key);
          }
        }
      }

      const names = affectedNodes.map((n) => n.name);
      const previewText = names.slice(0, 20).join(", ") + (names.length > 20 ? `, … (+${names.length - 20})` : "");
      const titleText = scope === "category"
        ? `Ảnh hưởng hủy liên kết phân loại "${category}": ${affectedNodes.length} Node · ${edgeKeys.size} liên kết`
        : `Ảnh hưởng hủy toàn bộ liên kết trong kho: ${affectedNodes.length} Node · ${edgeKeys.size} liên kết`;

      previewWrap.replaceChildren(
        el("div", { className: "io-preview" }, [
          el("strong", { text: titleText }),
          names.length
            ? el("div", { className: "preview-node-list", text: `Các Node bị ảnh hưởng: ${previewText}` })
            : el("div", { className: "tiny", text: "Không có liên kết nào bị ảnh hưởng." }),
        ])
      );
      $("editorSaveBtn").disabled = edgeKeys.size === 0;
    };

    scopeField.onchange = event => {
      scope = event.target.value;
      updatePreview();
    };
    catWrap.onchange = event => {
      category = event.target.value;
      updatePreview();
    };
    box.append(scopeField, catWrap, previewWrap);
    updatePreview();
  }, async () => {
    const body = scope === "category" ? { scope, category } : { scope };
    const res = await api("POST", `/api/v1/repositories/${repo.id}/unlink`, body);
    $("editorDialog").close();
    await openRepoSnapshot(repo.id, state.activeNodeId);
    toast(`Đã hủy ${res.removed_edges} liên kết.`);
  });
}

function openDeleteByCategoryModal() {
  const repo = state.snapshot?.repository;
  if (!repo?.editable) return;
  const cats = [...new Set([
    ...Object.keys(graph.colors || {}),
    ...(state.snapshot?.nodes || []).flatMap((n) => n.categories || []),
  ])].filter(Boolean).sort((a, b) => a.localeCompare(b, "vi"));
  if (!cats.length) {
    toast("Kho hiện tại chưa có phân loại (Category) nào.");
    return;
  }

  let category = cats[0];
  let previewWrap;
  let previewedCategory = null;
  let previewSeq = 0;

  openEditor("Xóa Node theo phân loại (Category)", "Xác nhận xóa vĩnh viễn", (box) => {
    const catField = choiceField("Chọn phân loại cần xóa toàn bộ Node", "category", cats.map(c => [c, c]));
    previewWrap = el("div");

    const runPreview = async (category) => {
      const seq = ++previewSeq;
      previewedCategory = null;
      $("editorError").textContent = "";
      $("editorSaveBtn").disabled = true;
      previewWrap.replaceChildren(el("div", { className: "tiny", text: "Đang tải danh sách Node bị ảnh hưởng…" }));
      try {
        const res = await api("POST", `/api/v1/repositories/${repo.id}/nodes/delete-by-category?dry_run=true`, {
          category,
          dry_run: true,
        });
        if (seq !== previewSeq) return;
        previewedCategory = category;
        const names = Array.isArray(res.node_names) ? res.node_names : [];
        const previewNodes = names.slice(0, 25).join(", ") + (names.length > 25 ? `, … (+${names.length - 25})` : "");
        previewWrap.replaceChildren(
          el("div", { className: "io-preview" }, [
            el("strong", { text: `Ảnh hưởng khi xóa phân loại "${res.category}": ${res.node_count} Node · ${res.edge_count} liên kết` }),
            names.length
              ? el("div", { className: "preview-node-list", text: `Các Node sẽ bị xóa: ${previewNodes}` })
              : el("div", { className: "tiny", text: "Không có Node nào thuộc phân loại này." }),
          ])
        );
        $("editorSaveBtn").disabled = Number(res.node_count || 0) === 0;
      } catch (err) {
        if (seq !== previewSeq) return;
        previewedCategory = null;
        previewWrap.replaceChildren();
        $("editorError").textContent = err.message;
        $("editorSaveBtn").disabled = true;
      }
    };

    catField.onchange = event => {
      category = event.target.value;
      runPreview(category);
    };

    box.append(catField, previewWrap);
    runPreview(category);
  }, async () => {
    if (previewedCategory !== category) {
      throw new Error("Đang tải xem trước ảnh hưởng cho phân loại đã chọn, vui lòng đợi giây lát.");
    }
    const res = await api("POST", `/api/v1/repositories/${repo.id}/nodes/delete-by-category?dry_run=false`, {
      category,
      dry_run: false,
    });
    $("editorDialog").close();
    await loadReposAndInitialSnapshot(repo.id, res.home_node_id);
    toast(`Đã xóa ${res.deleted_nodes} Node và ${res.deleted_edges} liên kết thuộc phân loại "${res.category}".`);
  });
}

/* --- WIRE UI EVENTS --- */
document.querySelectorAll(".nav-btn").forEach((btn) => btn.addEventListener("click", () => setView(btn.dataset.view)));
document.querySelectorAll(".mode-btn[data-mode]").forEach((btn) => btn.addEventListener("click", () => switchGraphMode(btn.dataset.mode)));
document.querySelectorAll("[data-graph-style]").forEach((btn) => {
  btn.addEventListener("click", () => applyGraphStyle(btn.dataset.graphStyle));
});

$("uiSettingsBtn").onclick = () => {
  const pop = $("uiSettingsPopover");
  const opening = pop.classList.contains("hidden");
  pop.classList.toggle("hidden", !opening);
  $("uiSettingsBtn").setAttribute("aria-expanded", opening ? "true" : "false");
};
$("nodeScaleRange").oninput = () => applyNodeScale($("nodeScaleRange").value);
$("nodeLabelsToggle").onchange = (event) => {
  const enabled = event.target.checked;
  graph.setShowLabels(enabled);
  localStorage.setItem(UI_PREF_LABELS_KEY, enabled ? "1" : "0");
};
$("floatToggle").onchange = () => applyFloatSettings($("floatToggle").checked, $("floatPower").value);
$("floatPower").oninput = () => applyFloatSettings($("floatToggle").checked, $("floatPower").value);

$("authOpenBtn").onclick = () => openAuthModal("login");
$("authCloseBtn").onclick = () => $("authDialog").close();
$("googleOAuthBtn").onclick = async () => {
  try {
    const res = await api("GET", "/api/v1/auth/oauth/google/login");
    window.location.href = res.authorize_url;
  } catch (err) { $("authError").textContent = err.message; }
};
$("logoutBtn").onclick = async () => {
  try { await api("POST", "/api/v1/auth/logout"); } catch {}
  clearTokens();
  state.user = null;
  if (state.adminTab === "docker") state.adminTab = "overview";
  adminDockerConfig.reset();
  renderUserHeader();
  await loadReposAndInitialSnapshot();
  toast("Đã đăng xuất.");
};

$("authForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("authError").textContent = "";
  try {
    if (state.authMode === "login") {
      const res = await api("POST", "/api/v1/auth/login", { email: $("aEmail").value.trim(), password: $("aPass").value });
      setTokens(res.access_token, res.refresh_token);
      state.user = res.user;
      $("authDialog").close();
      renderUserHeader();
      await loadReposAndInitialSnapshot();
      toast(`Chào mừng ${res.user.username}!`);
    } else if (state.authMode === "register") {
      const res = await api("POST", "/api/v1/auth/register", {
        email: $("aEmail").value.trim(),
        username: $("aUser").value.trim(),
        password: $("aPass").value,
      });
      state.pendingEmail = res.email;
      openAuthModal("verify");
      if (res.dev_otp) {
        $("authDevHint").textContent = `DEV OTP xác minh email: ${res.dev_otp}`;
        $("authDevHint").classList.remove("hidden");
      }
    } else if (state.authMode === "verify") {
      const res = await api("POST", "/api/v1/auth/verify-email", { email: $("aEmail").value.trim(), otp: $("aOtp").value.trim() });
      setTokens(res.access_token, res.refresh_token);
      state.user = res.user;
      $("authDialog").close();
      renderUserHeader();
      await loadReposAndInitialSnapshot();
      toast("Xác minh email thành công!");
    } else {
      const res = await api("POST", "/api/v1/auth/reset-password", {
        email: $("aEmail").value.trim(),
        otp: $("aOtp").value.trim(),
        new_password: $("aPass").value,
      });
      openAuthModal("login");
      toast(res.message);
    }
  } catch (err) { $("authError").textContent = err.message; }
});

$("editorCloseBtn").onclick = () => { closeMentionMenu(); $("editorDialog").close(); };
$("editorCancelBtn").onclick = () => { closeMentionMenu(); $("editorDialog").close(); };
$("editorDialog").addEventListener("close", closeMentionMenu);
$("editorForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("editorError").textContent = "";
  try { await state.editorSubmit?.(); } catch (err) { $("editorError").textContent = err.message; }
});

$("repoSelect").onchange = () => {
  const repoId = $("repoSelect").value;
  if (!repoId) return;
  if (isMobileDrawerMode()) closeMobileDrawers();
  openRepoSnapshot(repoId);
};
$("mobileLeftToggleBtn").onclick = () => toggleMobileDrawer("left");
$("mobileRightToggleBtn").onclick = () => toggleMobileDrawer("right");
$("mobileLeftCloseBtn").onclick = closeMobileDrawers;
$("mobileRightCloseBtn").onclick = closeMobileDrawers;
$("mobileBackdrop").onclick = closeMobileDrawers;
MOBILE_DRAWER_MQ.addEventListener("change", (e) => {
  if (!e.matches) closeMobileDrawers();
  graph.resize();
});
$("globalSearch").oninput = renderNodeList;
$("toggleNodeListBtn").onclick = () => {
  const nextCollapsed = !$("nodeListBody").classList.contains("collapsed");
  setCollapsibleSection("toggleNodeListBtn", "nodeListBody", "nodeListSection", nextCollapsed, "danh sách Node", UI_PREF_NODELIST_COLLAPSED_KEY, true);
};
$("toggleCatListBtn").onclick = () => {
  const nextCollapsed = !$("catList").classList.contains("collapsed");
  setCollapsibleSection("toggleCatListBtn", "catList", "catListSection", nextCollapsed, "chú giải màu Category", UI_PREF_CATLIST_COLLAPSED_KEY, true);
};
$("linkedSearch").oninput = () => renderLinkedPanel(state.snapshot?.nodes.find((n) => n.id === state.activeNodeId));
$("homeBtn").onclick = () => state.snapshot?.home_node_id && selectNode(state.snapshot.home_node_id);
$("resetBtn").onclick = () => graph.resetView();
$("resetNodesBtn").onclick = () => { graph.resetNodePositions(); toast("Đã đặt lại bố cục Node."); };
$("zoomInBtn").onclick = () => graph.zoom(1.15);
$("zoomOutBtn").onclick = () => graph.zoom(1 / 1.15);

$("createRepoBtn").onclick = () => openRepoEditor(null);
$("emptyCreateRepoBtn").onclick = () => {
  if (!state.snapshot?.repository) openRepoEditor(null);
  else openNodeEditor(null);
};
$("emptyGoCommunityBtn").onclick = () => setView("community");
$("editRepoBtn").onclick = () => state.snapshot && openRepoEditor(state.snapshot.repository);
$("copyRepoBtn").onclick = () => state.snapshot && cloneRepository(state.snapshot.repository);
$("bulkUnlinkBtn").onclick = openBulkUnlinkModal;
$("deleteRepoBtn").onclick = async () => {
  const r = state.snapshot?.repository;
  if (!r || !confirm(`Xóa vĩnh viễn kho "${r.name}"?`)) return;
  try {
    await api("DELETE", `/api/v1/repositories/${r.id}`, { version: r.version });
    await loadReposAndInitialSnapshot();
    toast(`Đã xóa kho "${r.name}".`);
  } catch (err) { toast(err.message); }
};

$("createNodeBtn").onclick = () => openNodeEditor(null);
$("editNodeBtn").onclick = () => {
  const repo = state.snapshot?.repository;
  const node = state.snapshot?.nodes.find((n) => n.id === state.activeNodeId);
  if (!repo?.editable || !node) return;
  state.nodeEditMode = !state.nodeEditMode;
  closeMentionMenu();
  renderNodeDetail();
  if (state.nodeEditMode) $("editNodeName").focus();
};
$("fullEditNodeBtn").onclick = () => {
  const node = state.snapshot?.nodes.find((n) => n.id === state.activeNodeId);
  if (node) openNodeEditor(node);
};
$("cancelNodeEditBtn").onclick = () => {
  closeMentionMenu();
  state.nodeEditMode = false;
  renderNodeDetail();
};
$("openFullFromInlineBtn").onclick = () => {
  const node = state.snapshot?.nodes.find((n) => n.id === state.activeNodeId);
  closeMentionMenu();
  state.nodeEditMode = false;
  renderNodeDetail();
  if (node) openNodeEditor(node);
};
$("nodeEditForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const repo = state.snapshot?.repository;
  const node = state.snapshot?.nodes.find((n) => n.id === state.activeNodeId);
  if (!repo?.editable || !node) return;
  const name = $("editNodeName").value.trim();
  if (!name) {
    $("nodeEditError").textContent = "Tên Node không được để trống.";
    return;
  }
  closeMentionMenu();
  $("nodeEditError").textContent = "";
  $("saveNodeEditBtn").disabled = true;
  try {
    const saved = await api("PUT", `/api/v1/repositories/${repo.id}/nodes/${node.id}`, {
      version: node.version,
      name,
      categories: parseCsv($("editNodeCategories").value),
      brief: $("editNodeBrief").value.trim(),
      description: $("inlineEditDescription").value.trim(),
    });
    state.nodeEditMode = false;
    if (saved?.created_nodes?.length) {
      await loadReposAndInitialSnapshot(repo.id, node.id);
    } else {
      await openRepoSnapshot(repo.id, node.id);
    }
    notifyNodeSaved(saved, name);
  } catch (err) {
    $("nodeEditError").textContent = err.message;
  } finally {
    $("saveNodeEditBtn").disabled = false;
  }
});
$("toggleLinkEditBtn").onclick = () => {
  state.linkEditMode = !state.linkEditMode;
  $("toggleLinkEditBtn").classList.toggle("primary", state.linkEditMode);
  renderLinkedPanel(state.snapshot?.nodes.find((n) => n.id === state.activeNodeId));
  if (state.linkEditMode) $("linkedSearch").focus();
};
$("deleteNodeBtn").onclick = () => openDeleteNodeModal();
$("setHomeNodeBtn").onclick = () => setHomeNodeById(state.activeNodeId);
$("autoLinkBtn").onclick = () => runAutoLinkById(state.activeNodeId);

$("aiDrawerToggleBtn").onclick = () => {
  closeMobileDrawers();
  aiPanel.toggle();
};
$("ioOpenBtn").onclick = () => ioModal.open();
$("accountOpenBtn").onclick = () => accountModal.open("profile");
$("userBadge").onclick = () => {
  if (state.user) accountModal.open("profile");
  else openAuthModal("login");
};
$("userBadge").addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    if (state.user) accountModal.open("profile");
    else openAuthModal("login");
  }
});
$("deleteByCatBtn").onclick = openDeleteByCategoryModal;

$("communitySearch").oninput = () => loadCommunity();
$("communityRefreshBtn").onclick = () => loadCommunity();
document.querySelectorAll("[data-admin-tab]").forEach((btn) => {
  btn.addEventListener("click", () => setAdminTab(btn.dataset.adminTab));
});
document.querySelectorAll("[data-monitor-range]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const nextRange = btn.dataset.monitorRange || "7d";
    if (state.adminMonitorRange === nextRange) return;
    state.adminMonitorRange = nextRange;
    document.querySelectorAll("[data-monitor-range]").forEach((b) => {
      b.classList.toggle("active", b.dataset.monitorRange === nextRange);
    });
    loadAdminMonitor({ silent: false, includeAnalytics: true });
  });
});
$("adminRefreshMonitorBtn").onclick = () => loadAdminMonitor({ silent: false, includeAnalytics: true });
$("adminReportStatusFilter").onchange = () => loadAdminReports();
$("adminRefreshReportsBtn").onclick = () => loadAdminReports();
$("adminRefreshLogsBtn").onclick = () => loadAdminLogs();
$("adminRefreshStatsBtn").onclick = async () => {
  try {
    const res = await api("POST", "/api/v1/admin/statistics/refresh");
    renderAdminStats(res.latest);
    toast("Đã làm mới admin_statistics.");
  } catch (err) { toast(err.message); }
};
$("adminCreateSampleBtn").onclick = () => openRepoEditor(null, { isSample: true });

bootstrapSession().catch(err => toast(err.message));
$("brandHome").onclick = () => {
  if (!$("aboutDialog").open) $("aboutDialog").showModal();
};
$("aboutCloseBtn").onclick = () => $("aboutDialog").close();
$("retryServerBtn").onclick = () => retryServerConnection();

for (const button of document.querySelectorAll(".panel-toggle")) {
  const left = button.getAttribute("aria-controls") === "leftPanel";
  button.addEventListener("click", () => {
    const closed = $("view-workspace").classList.toggle(left ? "left-closed" : "right-closed");
    button.setAttribute("aria-expanded", String(!closed));
    button.textContent = left === closed ? "»" : "«";
    button.title = `${closed ? "Mở" : "Thu gọn"} ${left ? "Kho đang mở" : "Node đang chọn"}`;
    button.setAttribute("aria-label", button.title);
    graph.resize();
  });
}
