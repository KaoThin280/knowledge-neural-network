/* AI Assistant & BR-17 Change Proposals slide-over drawer controller. */

import { copyTextToClipboard, renderRichMarkdown } from "./markdown_renderer.js";

const AI_DRAWER_WIDE_PREF_KEY = "knn_ai_drawer_wide";

const PROPOSAL_OP_LABELS = {
  create_node: "Tạo Node mới",
  update_node: "Cập nhật Node",
  delete_node: "Xóa Node",
  create_edge: "Tạo liên kết",
  remove_edge: "Gỡ liên kết",
};

const PROPOSAL_STATUS_LABELS = {
  draft: "Bản nháp",
  applied: "Đã áp dụng",
  rejected: "Đã từ chối",
  expired: "Hết hạn",
};

const TOOL_CALL_LABELS = {
  get_center_and_neighbors: "Node tâm & 5 láng giềng",
  create_node: "Tạo Node",
  patch_node_section: "Cập nhật phần phụ",
};

const REVISION_OP_LABELS = {
  create_node: "Tạo Node",
  update_node: "Cập nhật Node",
  delete_node: "Xóa Node",
  patch_node_section: "Cập nhật phần phụ",
  create_edge: "Tạo liên kết",
  remove_edge: "Gỡ liên kết",
  connect_nodes: "Kết nối Node",
  disconnect_nodes: "Gỡ kết nối",
  batch_merge_graph: "Gộp đồ thị hàng loạt",
  revert: "Hoàn tác phiên bản",
};

const REVISION_SOURCE_LABELS = {
  mcp: "MCP",
  ai: "Trợ lý AI",
  web: "Web",
  import: "Import",
};

const FALLBACK_THINKING_LEVELS = [
  { key: "none", label: "Tắt" },
  { key: "low", label: "Thấp" },
  { key: "medium", label: "Trung bình" },
  { key: "high", label: "Cao" },
];

const FALLBACK_MODELS = [
  {
    key: "deepseek",
    model_id: "deepseek/deepseek-v4-flash",
    label: "DeepSeek V4 Flash",
    daily_limit: 10,
    used_today: 0,
    remaining_today: 10,
    is_default: true,
  },
  {
    key: "gpt6_luna",
    model_id: "openai/gpt-6-luna",
    label: "GPT-6 Luna",
    daily_limit: 3,
    used_today: 0,
    remaining_today: 3,
    is_default: false,
  },
  {
    key: "haiku_5_5",
    model_id: "anthropic/claude-haiku-5.5",
    label: "Claude Haiku 5.5",
    daily_limit: 3,
    used_today: 0,
    remaining_today: 3,
    is_default: false,
  },
];

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "className") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") {
      node.addEventListener(k.slice(2).toLowerCase(), v);
    } else if (v === true) {
      node.setAttribute(k, "");
    } else {
      node.setAttribute(k, String(v));
    }
  }
  for (const c of children) {
    if (c !== null && c !== undefined) node.append(c);
  }
  return node;
}

function formatDateTime(raw) {
  if (!raw) return "";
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

function truncateText(text, maxLen = 42) {
  const cleaned = String(text || "").replace(/\s+/g, " ").trim();
  if (!cleaned) return "";
  return cleaned.length > maxLen ? `${cleaned.slice(0, maxLen - 1)}…` : cleaned;
}

function formatInt(raw) {
  const n = Math.round(Number(raw) || 0);
  return n.toLocaleString("vi-VN");
}

/* Preserve up to 8 decimal places so micro-credit OpenRouter costs never round to 0.00. */
function formatCredits(raw) {
  const num = Number(raw);
  if (!Number.isFinite(num) || num <= 0) return "0";
  if (num < 1e-8) return "<0.00000001";
  const decimals = num >= 1 ? 6 : 8;
  return num
    .toFixed(decimals)
    .replace(/(\.\d*?[1-9])0+$/, "$1")
    .replace(/\.0+$/, "");
}

function resolveEffectiveProposalStatus(proposal) {
  if (proposal?.status === "draft" && proposal.expires_at) {
    const exp = new Date(proposal.expires_at);
    if (!Number.isNaN(exp.getTime()) && exp.getTime() < Date.now()) {
      return "expired";
    }
  }
  return proposal?.status || "draft";
}

function summarizeProposalTarget(proposal, nodes) {
  const payload = proposal?.payload || {};
  const op = payload.op;
  const nodeNameById = (id) => {
    if (!id) return "";
    const found = (nodes || []).find((n) => n.id === id);
    return found ? found.name : String(id).slice(0, 8);
  };

  if (op === "create_node") {
    const brief = payload.brief ? ` — ${truncateText(payload.brief, 70)}` : "";
    return `Node: "${payload.name || "(chưa đặt tên)"}"${brief}`;
  }
  if (op === "update_node") {
    const targetName = nodeNameById(payload.node_id);
    const changedFields = Object.keys(payload).filter((k) => k !== "op" && k !== "node_id");
    const suffix = changedFields.length ? ` (${changedFields.join(", ")})` : "";
    return `Node: "${targetName}"${suffix}`;
  }
  if (op === "delete_node") {
    const targetName = nodeNameById(payload.node_id);
    const reconnect = payload.reconnect_to ? ` → nối lại vào "${nodeNameById(payload.reconnect_to)}"` : "";
    return `Node: "${targetName}"${reconnect}`;
  }
  if (op === "create_edge" || op === "remove_edge") {
    const src = nodeNameById(payload.source_node_id || payload.node_a_id);
    const dst = nodeNameById(payload.target_node_id || payload.node_b_id);
    const arrow = op === "create_edge" ? "↔" : "✕";
    return `"${src}" ${arrow} "${dst}"`;
  }
  return truncateText(JSON.stringify(payload), 100);
}

function formatConversationLabel(conv, maxLen = 36) {
  if (!conv) return "Phiên trò chuyện";
  const rawTitle = String(conv.title || "").trim();
  const isDefaultTitle =
    !rawTitle || rawTitle === "Cuộc hội thoại mới" || rawTitle === "Hội thoại mới";
  const base =
    (!isDefaultTitle ? truncateText(rawTitle, maxLen) : "") ||
    truncateText(conv.last_message, maxLen - 2) ||
    truncateText(rawTitle, maxLen) ||
    formatDateTime(conv.created_at) ||
    "Hội thoại";
  return base;
}

function formatShortModelBadge(modelId, modelKey, modelsList) {
  const rawId = String(modelId || "").trim();
  if (!rawId || rawId === "grounded_local") {
    if (modelKey) {
      const matched = (modelsList || []).find((m) => m.key === modelKey);
      if (matched && rawId) return matched.label;
    }
    return "Grounded Local";
  }
  const byId = (modelsList || []).find((m) => m.model_id === rawId || m.key === modelKey);
  if (byId?.label) return byId.label;
  return rawId.includes("/") ? rawId.split("/").slice(1).join("/") : rawId;
}

function normalizeMessage(raw, fallbackRefs = []) {
  const usage = raw?.usage || {};
  const promptTokens = Number(raw?.prompt_tokens ?? usage.prompt_tokens ?? 0) || 0;
  const completionTokens = Number(raw?.completion_tokens ?? usage.completion_tokens ?? 0) || 0;
  const reasoningTokens = Number(raw?.reasoning_tokens ?? usage.reasoning_tokens ?? 0) || 0;
  const totalTokens =
    Number(raw?.total_tokens ?? usage.total_tokens ?? promptTokens + completionTokens) || 0;
  const costCredits = Number(raw?.cost_credits ?? usage.cost_credits ?? 0) || 0;
  const rawModelId = String(raw?.model_id || "").trim();

  let mode = raw?.mode || "";
  if (!mode && raw?.role === "assistant") {
    if (rawModelId === "grounded_local") mode = "grounded_local";
    else if (rawModelId || totalTokens > 0 || costCredits > 0) mode = "llm";
  }

  const dbRefs = Array.isArray(raw?.referenced_nodes) ? raw.referenced_nodes : [];
  const refs = dbRefs.length > 0 ? dbRefs : fallbackRefs;
  const rawProposals = Array.isArray(raw?.proposals)
    ? raw.proposals
    : Array.isArray(raw?.created_proposals)
      ? raw.created_proposals
      : [];

  return {
    id: raw?.id || raw?.message_id || "",
    role: raw?.role || "assistant",
    content: raw?.content ?? raw?.reply ?? "",
    mode,
    model_key: raw?.model_key || "",
    model_id: rawModelId,
    thinking_level: raw?.thinking_level || "none",
    prompt_tokens: promptTokens,
    completion_tokens: completionTokens,
    reasoning_tokens: reasoningTokens,
    total_tokens: totalTokens,
    cost_credits: costCredits,
    tool_calls: Array.isArray(raw?.tool_calls) ? raw.tool_calls : [],
    referenced_nodes: refs,
    proposals: rawProposals,
    created_at: raw?.created_at || new Date().toISOString(),
    is_error: Boolean(raw?.is_error),
  };
}

export function createAiPanel({ containerEl, api, toast, getState, onJumpToNode, onRepoMutated }) {
  if (!containerEl) {
    throw new Error("createAiPanel requires a valid containerEl");
  }

  let isOpen = false;
  let isWideDrawer = false;
  try {
    isWideDrawer = globalThis.localStorage?.getItem(AI_DRAWER_WIDE_PREF_KEY) === "1";
  } catch {
    isWideDrawer = false;
  }
  if (isWideDrawer) containerEl.classList.add("wide");

  let activeTab = "chat";
  let lastRepoId = null;

  let llmConfigured = false;
  let modelsLoaded = false;
  let models = FALLBACK_MODELS.map((m) => ({ ...m }));
  let thinkingLevels = FALLBACK_THINKING_LEVELS.map((t) => ({ ...t }));
  let defaultModelKey = "deepseek";
  let defaultThinkingLevel = "none";
  let selectedModelKey = "deepseek";
  let selectedThinkingLevel = "none";
  let selectedApprovalMode = "review"; // "review" | "auto"

  let conversations = [];
  let activeConversationId = "";
  let activeConvTotals = { total_tokens: 0, total_cost_credits: 0 };
  let messages = [];
  let proposals = [];
  let revisions = [];

  let sessionBarMode = null; // null | "create" | "rename" | "delete"
  let sessionTitleDraft = "";
  let busySessionOp = false;
  let composerDraft = "";

  let loadingChat = false;
  let sendingChat = false;
  let loadingProposals = false;
  let busyProposalId = null;
  let loadingRevisions = false;
  let busyRevisionId = null;
  let lastRenderedCenterId = null;

  const refsByConversation = new Map();
  const appliedNodeByProposal = new Map();
  const rawModeMessages = new Set();

  function saveWideDrawerPref(wide) {
    try {
      globalThis.localStorage?.setItem(AI_DRAWER_WIDE_PREF_KEY, wide ? "1" : "0");
    } catch {
      // Ignore storage quota or sandbox restrictions.
    }
  }

  function getContext() {
    const st = (typeof getState === "function" ? getState() : {}) || {};
    const nodes = st.snapshot?.nodes || [];
    const centerNodeId = st.activeNodeId || st.snapshot?.home_node_id || null;
    const centerNode = centerNodeId ? nodes.find((n) => n.id === centerNodeId) || null : null;
    return {
      user: st.user || null,
      repo: st.snapshot?.repository || null,
      nodes,
      centerNodeId,
      centerNode,
    };
  }

  function isRepoEditable(repo) {
    return Boolean(repo && repo.editable);
  }

  function notify(msg) {
    if (typeof toast === "function") toast(msg);
  }

  function scrollMessagesToBottom() {
    const box = containerEl.querySelector(".ai-messages");
    if (box) box.scrollTop = box.scrollHeight;
  }

  function isUnlimitedQuota(modelItem) {
    if (!modelItem) return false;
    const lim = Number(modelItem.daily_limit);
    return Number.isFinite(lim) && lim <= 0;
  }

  function isModelDisabled(modelItem) {
    if (!llmConfigured || !modelItem) return false;
    if (isUnlimitedQuota(modelItem)) return false;
    if (modelItem.available === true && modelItem.remaining_today === null) return false;
    const rem = Number(modelItem.remaining_today ?? modelItem.daily_limit ?? 0);
    if (rem > 0) return false;
    const anyAvailable = models.some((m) => isUnlimitedQuota(m) || Number(m.remaining_today ?? 0) > 0);
    if (anyAvailable) return true;
    const fallbackKey = defaultModelKey || models[0]?.key;
    return models.length > 1 && modelItem.key !== fallbackKey;
  }

  function ensureSelectableModel(preferredKey = null) {
    const candidate = preferredKey || selectedModelKey || defaultModelKey;
    const found = models.find((m) => m.key === candidate);
    if (found && !isModelDisabled(found)) {
      selectedModelKey = found.key;
      return;
    }
    const def = models.find((m) => m.key === defaultModelKey && !isModelDisabled(m));
    if (def) {
      selectedModelKey = def.key;
      return;
    }
    const firstOpen = models.find((m) => !isModelDisabled(m));
    if (firstOpen) {
      selectedModelKey = firstOpen.key;
      return;
    }
    if (models[0]) {
      selectedModelKey = models[0].key;
    }
  }

  function ensureValidThinking(preferredLevel = null) {
    const candidate = preferredLevel || selectedThinkingLevel || defaultThinkingLevel || "none";
    if (thinkingLevels.some((t) => t.key === candidate)) {
      selectedThinkingLevel = candidate;
    } else {
      selectedThinkingLevel = defaultThinkingLevel || "none";
    }
  }

  function mergeProposalsIntoState(incoming) {
    if (!Array.isArray(incoming) || !incoming.length) return;
    const validObjects = incoming.filter((p) => p && typeof p === "object" && p.id);
    if (!validObjects.length) return;
    const byId = new Map(validObjects.map((p) => [p.id, p]));
    const updatedExisting = proposals.map((p) => (byId.has(p.id) ? { ...p, ...byId.get(p.id) } : p));
    const existingIds = new Set(proposals.map((p) => p.id));
    const brandNew = validObjects.filter((p) => !existingIds.has(p.id));
    proposals = [...brandNew, ...updatedExisting];
  }

  function syncCenterNodePillInPlace() {
    if (!isOpen || activeTab !== "chat") return;
    const { centerNodeId, centerNode } = getContext();
    if (centerNodeId === lastRenderedCenterId) return;
    lastRenderedCenterId = centerNodeId;
    const pillEl = containerEl.querySelector(".ai-center-pill");
    if (!pillEl) return;
    const labelSpan = pillEl.querySelector("span");
    const text = centerNode
      ? `◎ Tâm hiện tại: ${centerNode.name}`
      : "◎ Tâm hiện tại: (chưa chọn Node)";
    if (labelSpan) labelSpan.textContent = text;
    else pillEl.textContent = text;
    pillEl.title = centerNode
      ? `Công cụ tra cứu sẽ đọc Node tâm "${centerNode.name}" và tối đa 5 láng giềng. Bấm để căn giữa đồ thị.`
      : "Chưa có Node tâm nào được chọn trên đồ thị.";
    pillEl.disabled = !centerNode;
  }

  // Keep center node hint pill synced when user clicks nodes on 2D/3D canvas while drawer is open.
  if (typeof window !== "undefined") {
    window.addEventListener("click", () => {
      if (isOpen) syncCenterNodePillInPlace();
    });
    window.addEventListener("keyup", () => {
      if (isOpen) syncCenterNodePillInPlace();
    });
  }

  async function loadModels({ silent = true } = {}) {
    const { user } = getContext();
    if (!user) {
      modelsLoaded = false;
      llmConfigured = false;
      models = FALLBACK_MODELS.map((m) => ({ ...m }));
      thinkingLevels = FALLBACK_THINKING_LEVELS.map((t) => ({ ...t }));
      selectedModelKey = "deepseek";
      selectedThinkingLevel = "none";
      return;
    }

    try {
      const data = await api("GET", "/api/v1/ai/models");
      llmConfigured = Boolean(data?.llm_configured);
      if (Array.isArray(data?.models) && data.models.length > 0) {
        models = data.models;
      }
      if (Array.isArray(data?.thinking_levels) && data.thinking_levels.length > 0) {
        thinkingLevels = data.thinking_levels;
      }
      if (data?.default_model_key || data?.default_model) {
        defaultModelKey = data.default_model_key || data.default_model;
      }
      if (data?.default_thinking_level) defaultThinkingLevel = data.default_thinking_level;
      modelsLoaded = true;
      ensureSelectableModel();
      ensureValidThinking();
      if (isOpen) render();
    } catch (err) {
      if (!silent) {
        notify(err.message || "Không thể tải danh sách model AI.");
      }
    }
  }

  async function loadConversations({ loadSelectedMessages = true, scrollBottom = false } = {}) {
    const { user, repo } = getContext();
    if (!user || !repo) {
      conversations = [];
      activeConversationId = "";
      activeConvTotals = { total_tokens: 0, total_cost_credits: 0 };
      messages = [];
      render();
      return;
    }

    loadingChat = true;
    render();
    try {
      const list = await api("GET", `/api/v1/repositories/${repo.id}/ai/conversations`);
      conversations = Array.isArray(list) ? list : [];

      if (activeConversationId && !conversations.some((c) => c.id === activeConversationId)) {
        activeConversationId = "";
        activeConvTotals = { total_tokens: 0, total_cost_credits: 0 };
        messages = [];
      }

      if (loadSelectedMessages && activeConversationId) {
        await loadConversationMessages(activeConversationId, { rerender: false });
      }
    } catch (err) {
      notify(err.message || "Không thể tải danh sách hội thoại AI.");
    } finally {
      loadingChat = false;
      render();
      if (scrollBottom) scrollMessagesToBottom();
    }
  }

  async function loadConversationMessages(conversationId, { rerender = true } = {}) {
    rawModeMessages.clear();
    if (!conversationId) {
      activeConversationId = "";
      activeConvTotals = { total_tokens: 0, total_cost_credits: 0 };
      messages = [];
      if (rerender) render();
      return;
    }

    if (rerender) {
      loadingChat = true;
      render();
    }
    try {
      const detail = await api("GET", `/api/v1/ai/conversations/${conversationId}`);
      const cid = detail?.id || conversationId;
      activeConversationId = cid;
      activeConvTotals = {
        total_tokens: Number(detail?.total_tokens) || 0,
        total_cost_credits: Number(detail?.total_cost_credits) || 0,
      };

      if (detail?.model_key) ensureSelectableModel(detail.model_key);
      if (detail?.thinking_level) ensureValidThinking(detail.thinking_level);
      if (detail?.approval_mode === "auto" || detail?.approval_mode === "review") {
        selectedApprovalMode = detail.approval_mode;
      }

      conversations = conversations.map((c) =>
        c.id === cid
          ? {
              ...c,
              title: detail?.title ?? c.title,
              model_key: detail?.model_key ?? c.model_key,
              thinking_level: detail?.thinking_level ?? c.thinking_level,
              approval_mode: detail?.approval_mode ?? c.approval_mode,
              total_tokens: detail?.total_tokens ?? c.total_tokens,
              total_cost_credits: detail?.total_cost_credits ?? c.total_cost_credits,
            }
          : c
      );

      const cachedRefs = refsByConversation.get(cid) || new Map();
      const rawMessages = Array.isArray(detail?.messages) ? detail.messages : [];
      messages = rawMessages.map((m, idx) => normalizeMessage(m, cachedRefs.get(idx) || []));

      for (const m of messages) {
        if (m.proposals?.length) mergeProposalsIntoState(m.proposals);
      }
    } catch (err) {
      notify(err.message || "Không thể tải nội dung hội thoại AI.");
    } finally {
      if (rerender) {
        loadingChat = false;
        render();
        scrollMessagesToBottom();
      }
    }
  }

  async function loadProposals({ silent = false } = {}) {
    const { user, repo } = getContext();
    if (!user || !isRepoEditable(repo)) {
      proposals = [];
      if (!silent) render();
      return;
    }

    if (!silent) {
      loadingProposals = true;
      render();
    }
    try {
      const list = await api("GET", `/api/v1/repositories/${repo.id}/proposals`);
      proposals = Array.isArray(list) ? list : [];
    } catch (err) {
      if (!silent) {
        notify(err.message || "Không thể tải danh sách đề xuất thay đổi.");
      }
    } finally {
      if (!silent) loadingProposals = false;
      if (isOpen) render();
    }
  }

  async function loadRevisions({ silent = false } = {}) {
    const { user, repo } = getContext();
    if (!user || !isRepoEditable(repo)) {
      revisions = [];
      if (!silent) render();
      return;
    }

    if (!silent) {
      loadingRevisions = true;
      render();
    }
    try {
      const data = await api("GET", `/api/v1/repositories/${repo.id}/revisions?limit=50`);
      revisions = Array.isArray(data)
        ? data
        : Array.isArray(data?.items)
          ? data.items
          : [];
    } catch (err) {
      if (!silent) {
        notify(err.message || "Không thể tải lịch sử thay đổi.");
      }
    } finally {
      if (!silent) loadingRevisions = false;
      if (isOpen) render();
    }
  }

  async function handleRevertRevision(revId) {
    const { repo } = getContext();
    if (!repo || !revId || busyRevisionId) return;

    busyRevisionId = revId;
    render();
    try {
      await api("POST", `/api/v1/repositories/${repo.id}/revisions/${revId}/revert`, {});
      notify("Đã hoàn tác thay đổi thành công.");
      if (typeof onRepoMutated === "function") {
        await onRepoMutated();
      }
      await loadRevisions({ silent: true });
    } catch (err) {
      notify(err.message || "Không thể hoàn tác thay đổi này.");
    } finally {
      busyRevisionId = null;
      render();
    }
  }

  function persistConversationPrefs(patch) {
    if (!activeConversationId) return;
    conversations = conversations.map((c) =>
      c.id === activeConversationId ? { ...c, ...patch } : c
    );
    api("PATCH", `/api/v1/ai/conversations/${activeConversationId}`, patch).catch(() => {});
  }

  async function handleCreateSession(rawTitle) {
    const { user, repo } = getContext();
    if (!user || !repo || busySessionOp || sendingChat) return;

    busySessionOp = true;
    render();
    try {
      const payload = {
        model_key: selectedModelKey,
        thinking_level: selectedThinkingLevel,
        approval_mode: selectedApprovalMode,
      };
      const title = String(rawTitle || "").trim();
      if (title) payload.title = title;

      const created = await api("POST", `/api/v1/repositories/${repo.id}/ai/conversations`, payload);
      const cid = created?.id || "";
      activeConversationId = cid;
      activeConvTotals = {
        total_tokens: Number(created?.total_tokens) || 0,
        total_cost_credits: Number(created?.total_cost_credits) || 0,
      };
      messages = [];
      rawModeMessages.clear();
      sessionBarMode = null;
      sessionTitleDraft = "";

      if (created?.id) {
        conversations = [
          {
            message_count: 0,
            total_tokens: 0,
            total_cost_credits: 0,
            ...created,
          },
          ...conversations.filter((c) => c.id !== created.id),
        ];
      }
      notify("Đã tạo phiên trò chuyện mới.");
    } catch (err) {
      notify(err.message || "Không thể tạo phiên trò chuyện mới.");
    } finally {
      busySessionOp = false;
      render();
      const inputEl = containerEl.querySelector(".ai-composer textarea");
      if (inputEl) inputEl.focus();
    }
  }

  async function handleRenameSession(rawTitle) {
    const { user } = getContext();
    if (!user || !activeConversationId || busySessionOp) return;
    const title = String(rawTitle || "").trim();
    if (!title) {
      notify("Tên phiên trò chuyện không được để trống.");
      const inputEl = containerEl.querySelector(".ai-session-inline input");
      if (inputEl) inputEl.focus();
      return;
    }

    busySessionOp = true;
    render();
    try {
      const updated = await api("PATCH", `/api/v1/ai/conversations/${activeConversationId}`, {
        title,
      });
      conversations = conversations.map((c) =>
        c.id === activeConversationId
          ? { ...c, ...updated, title: updated?.title || title }
          : c
      );
      sessionBarMode = null;
      sessionTitleDraft = "";
      notify("Đã đổi tên phiên trò chuyện.");
    } catch (err) {
      notify(err.message || "Không thể đổi tên phiên trò chuyện.");
    } finally {
      busySessionOp = false;
      render();
    }
  }

  async function handleDeleteSession() {
    const { user } = getContext();
    if (!user || !activeConversationId || busySessionOp || sendingChat) return;

    const targetId = activeConversationId;
    busySessionOp = true;
    render();
    try {
      await api("DELETE", `/api/v1/ai/conversations/${targetId}`);
      conversations = conversations.filter((c) => c.id !== targetId);
      refsByConversation.delete(targetId);
      activeConversationId = "";
      activeConvTotals = { total_tokens: 0, total_cost_credits: 0 };
      messages = [];
      rawModeMessages.clear();
      sessionBarMode = null;
      sessionTitleDraft = "";
      notify("Đã xóa phiên trò chuyện.");
    } catch (err) {
      notify(err.message || "Không thể xóa phiên trò chuyện.");
    } finally {
      busySessionOp = false;
      render();
    }
  }

  async function handleSendChat(rawText) {
    const text = String(rawText || "").trim();
    const { user, repo, centerNodeId } = getContext();
    if (!text || !user || !repo || sendingChat) return;

    sessionBarMode = null;
    sendingChat = true;
    messages = [
      ...messages,
      normalizeMessage({
        role: "user",
        content: text,
        created_at: new Date().toISOString(),
      }),
    ];
    render();
    scrollMessagesToBottom();

    try {
      const payload = {
        message: text,
        model_key: selectedModelKey,
        thinking_level: selectedThinkingLevel,
        approval_mode: selectedApprovalMode,
      };
      if (activeConversationId) payload.conversation_id = activeConversationId;
      if (centerNodeId) payload.center_node_id = centerNodeId;

      const resp = await api("POST", `/api/v1/repositories/${repo.id}/ai/chat`, payload);
      const cid = resp?.conversation_id || activeConversationId;
      activeConversationId = cid;

      if (resp?.quota?.model_key) {
        models = models.map((m) =>
          m.key === resp.quota.model_key
            ? {
                ...m,
                daily_limit: resp.quota.daily_limit ?? m.daily_limit,
                used_today: resp.quota.used_today ?? m.used_today,
                remaining_today: resp.quota.remaining_today ?? m.remaining_today,
              }
            : m
        );
        ensureSelectableModel(selectedModelKey);
      }

      const refs = Array.isArray(resp?.referenced_nodes) ? resp.referenced_nodes : [];
      const assistantIdx = messages.length;
      if (cid && refs.length) {
        if (!refsByConversation.has(cid)) refsByConversation.set(cid, new Map());
        refsByConversation.get(cid).set(assistantIdx, refs);
      }

      const createdProposals = Array.isArray(resp?.created_proposals)
        ? resp.created_proposals
        : [];
      if (createdProposals.length > 0) {
        mergeProposalsIntoState(createdProposals);
        if (isRepoEditable(repo)) {
          loadProposals({ silent: true });
        }
      }

      const appliedRevisions = Array.isArray(resp?.revisions)
        ? resp.revisions
        : resp?.revision_id
          ? [{ id: resp.revision_id }]
          : [];
      if (
        (appliedRevisions.length > 0 || resp?.auto_applied) &&
        isRepoEditable(repo)
      ) {
        if (typeof onRepoMutated === "function") {
          await onRepoMutated();
        }
        loadRevisions({ silent: true });
      }

      const assistantMsg = normalizeMessage({
        id: resp?.message_id || "",
        role: "assistant",
        reply: resp?.reply || "",
        mode: resp?.mode,
        model_key: resp?.model_key || selectedModelKey,
        model_id: resp?.model_id || "",
        thinking_level: resp?.thinking_level || selectedThinkingLevel,
        usage: resp?.usage || {},
        tool_calls: resp?.tool_calls || [],
        referenced_nodes: refs,
        created_proposals: createdProposals,
        created_at: new Date().toISOString(),
      });

      messages = [...messages, assistantMsg];
      activeConvTotals = {
        total_tokens: (Number(activeConvTotals.total_tokens) || 0) + assistantMsg.total_tokens,
        total_cost_credits:
          (Number(activeConvTotals.total_cost_credits) || 0) + assistantMsg.cost_credits,
      };

      try {
        const list = await api("GET", `/api/v1/repositories/${repo.id}/ai/conversations`);
        if (Array.isArray(list)) {
          conversations = list;
          const matched = list.find((c) => c.id === cid);
          if (matched) {
            activeConvTotals = {
              total_tokens: Number(matched.total_tokens) || activeConvTotals.total_tokens,
              total_cost_credits:
                Number(matched.total_cost_credits) || activeConvTotals.total_cost_credits,
            };
          }
        }
      } catch {
        // Non-blocking conversation list refresh.
      }
    } catch (err) {
      const msgText = err.message || "Không thể gửi tin nhắn tới trợ lý AI.";
      notify(msgText);
      messages = [
        ...messages,
        normalizeMessage({
          role: "assistant",
          content: `Lỗi: ${msgText}`,
          created_at: new Date().toISOString(),
          is_error: true,
        }),
      ];
      if (err.status === 429 || err.code === "quota_exceeded") {
        loadModels({ silent: true });
      }
    } finally {
      sendingChat = false;
      render();
      scrollMessagesToBottom();
      const inputEl = containerEl.querySelector(".ai-composer textarea");
      if (inputEl) inputEl.focus();
    }
  }

  async function handleProposalAction(proposalId, action) {
    const { repo } = getContext();
    if (!repo || !proposalId || busyProposalId) return;

    busyProposalId = proposalId;
    render();
    try {
      if (action === "approve") {
        const res = await api(
          "POST",
          `/api/v1/repositories/${repo.id}/proposals/${proposalId}/approve`,
          {}
        );
        if (res?.proposal) {
          mergeProposalsIntoState([res.proposal]);
        }
        if (res?.result?.id) {
          appliedNodeByProposal.set(proposalId, {
            id: res.result.id,
            name: res.result.name || res.proposal?.payload?.name || "Node mới",
          });
        }
        const isCreateNode = res?.proposal?.payload?.op === "create_node";
        notify(
          isCreateNode
            ? `Đã duyệt và tạo Node "${res?.result?.name || res?.proposal?.payload?.name || ""}" vào đồ thị.`
            : "Đã duyệt và áp dụng đề xuất vào đồ thị tri thức."
        );
        if (typeof onRepoMutated === "function") {
          await onRepoMutated();
        }
      } else {
        const rejected = await api(
          "POST",
          `/api/v1/repositories/${repo.id}/proposals/${proposalId}/reject`,
          {}
        );
        if (rejected?.id) {
          mergeProposalsIntoState([rejected]);
        }
        notify("Đã từ chối đề xuất thay đổi.");
      }
      await loadProposals({ silent: true });
    } catch (err) {
      notify(err.message || "Không thể xử lý đề xuất thay đổi.");
      if (err.status === 409 || err.code === "conflict") {
        await loadProposals({ silent: true });
      }
    } finally {
      busyProposalId = null;
      render();
    }
  }

  function renderInlineSessionAction(activeConv) {
    if (!sessionBarMode) return null;

    if (sessionBarMode === "delete") {
      const label = formatConversationLabel(activeConv, 32);
      return el("div", { className: "ai-session-inline delete" }, [
        el("span", {
          className: "ai-session-inline-text",
          text: `Xóa phiên "${label}" và toàn bộ lịch sử tin nhắn?`,
        }),
        el("button", {
          type: "button",
          className: "btn danger small",
          text: busySessionOp ? "Đang xóa…" : "Xác nhận xóa",
          disabled: busySessionOp,
          onClick: () => handleDeleteSession(),
        }),
        el("button", {
          type: "button",
          className: "btn small ghost",
          text: "Hủy",
          disabled: busySessionOp,
          onClick: () => {
            sessionBarMode = null;
            render();
          },
        }),
      ]);
    }

    const isRename = sessionBarMode === "rename";
    const input = el("input", {
      type: "text",
      className: "input smallInput",
      maxlength: "120",
      placeholder: isRename
        ? "Nhập tên mới cho phiên trò chuyện…"
        : "Tên phiên mới (để trống để tự đặt)…",
      "aria-label": isRename ? "Tên mới của phiên trò chuyện" : "Tên phiên trò chuyện mới",
      disabled: busySessionOp,
      onInput: (e) => {
        sessionTitleDraft = e.target.value;
      },
      onKeydown: (e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          sessionBarMode = null;
          sessionTitleDraft = "";
          render();
        }
      },
    });
    input.value = sessionTitleDraft;

    return el(
      "form",
      {
        className: "ai-session-inline",
        onSubmit: (e) => {
          e.preventDefault();
          if (isRename) handleRenameSession(input.value);
          else handleCreateSession(input.value);
        },
      },
      [
        input,
        el("button", {
          type: "submit",
          className: "btn primary small",
          text: busySessionOp ? "Đang lưu…" : isRename ? "Lưu" : "Tạo",
          disabled: busySessionOp,
        }),
        el("button", {
          type: "button",
          className: "btn small ghost",
          text: "Hủy",
          disabled: busySessionOp,
          onClick: () => {
            sessionBarMode = null;
            sessionTitleDraft = "";
            render();
          },
        }),
      ]
    );
  }

  function renderInlineProposalsForMessage(msgProposals, repo, nodes) {
    if (!Array.isArray(msgProposals) || !msgProposals.length) return null;
    const editable = isRepoEditable(repo);
    const cards = [];

    for (const rawItem of msgProposals) {
      const propId =
        typeof rawItem === "string"
          ? rawItem
          : rawItem?.id || rawItem?.proposal_id || "";
      const liveProp =
        (propId ? proposals.find((p) => p.id === propId) : null) ||
        (rawItem && typeof rawItem === "object" ? rawItem : null);
      if (!liveProp) continue;

      const effectiveId = liveProp.id || propId;
      const effStatus = resolveEffectiveProposalStatus(liveProp);
      const opCode = liveProp.payload?.op || "create_node";
      const opLabel = PROPOSAL_OP_LABELS[opCode] || opCode;
      const statusLabel = PROPOSAL_STATUS_LABELS[effStatus] || effStatus;
      const isBusy = Boolean(effectiveId && busyProposalId === effectiveId);

      const cardChildren = [
        el("div", { className: "row space-between", style: "gap: 6px; flex-wrap: wrap;" }, [
          el("strong", { className: "tiny", style: "color: #e6f0ff;", text: `✦ Đề xuất: ${opLabel}` }),
          el("span", {
            className: `proposal-status ${effStatus}`,
            "data-status": effStatus,
            text: statusLabel,
          }),
        ]),
        el("div", {
          className: "tiny",
          style: "color: var(--text);",
          text: summarizeProposalTarget(liveProp, nodes),
        }),
      ];

      if (effStatus === "draft" && editable && effectiveId) {
        const approveLabel =
          opCode === "create_node" ? "✓ Duyệt & Tạo Node" : "✓ Duyệt & Áp dụng";
        cardChildren.push(
          el("div", { className: "toolbar", style: "margin-top: 2px;" }, [
            el("button", {
              type: "button",
              className: "btn primary small",
              text: isBusy ? "Đang xử lý…" : approveLabel,
              disabled: Boolean(busyProposalId),
              onClick: () => handleProposalAction(effectiveId, "approve"),
            }),
            el("button", {
              type: "button",
              className: "btn danger small",
              text: "✕ Từ chối",
              disabled: Boolean(busyProposalId),
              onClick: () => handleProposalAction(effectiveId, "reject"),
            }),
          ])
        );
      } else if (effStatus === "applied") {
        const createdInfo = effectiveId ? appliedNodeByProposal.get(effectiveId) : null;
        const targetName = createdInfo?.name || liveProp.payload?.name || "";
        const matchedNode =
          (createdInfo?.id ? nodes.find((n) => n.id === createdInfo.id) : null) ||
          (targetName
            ? nodes.find(
                (n) => n.name.toLocaleLowerCase("vi") === targetName.toLocaleLowerCase("vi")
              )
            : null);
        if (matchedNode) {
          cardChildren.push(
            el("div", { className: "toolbar", style: "margin-top: 2px;" }, [
              el("button", {
                type: "button",
                className: "ai-ref-pill pill",
                text: `◎ Mở Node: ${matchedNode.name}`,
                onClick: () => {
                  if (typeof onJumpToNode === "function") {
                    onJumpToNode(matchedNode.id);
                    syncCenterNodePillInPlace();
                  }
                },
              }),
            ])
          );
        }
      }

      cards.push(el("div", { className: "ai-inline-proposal-card" }, cardChildren));
    }

    if (!cards.length) return null;
    return el("div", { className: "ai-inline-proposals" }, cards);
  }

  function renderMessageUsageFooter(msg) {
    if (msg.is_error) return null;
    const hasTokenOrCost =
      msg.total_tokens > 0 ||
      msg.prompt_tokens > 0 ||
      msg.completion_tokens > 0 ||
      msg.cost_credits > 0;
    const showFooter =
      hasTokenOrCost ||
      msg.mode === "llm" ||
      msg.mode === "grounded_local" ||
      Boolean(msg.model_id);
    if (!showFooter) return null;

    const shortModel = formatShortModelBadge(msg.model_id, msg.model_key, models);
    const items = [
      el("span", {
        className: "ai-usage-badge",
        title: msg.model_id || shortModel,
        text: shortModel,
      }),
    ];

    if (msg.thinking_level && msg.thinking_level !== "none") {
      const thinkObj = thinkingLevels.find((t) => t.key === msg.thinking_level);
      const thinkLabel = thinkObj ? thinkObj.label : msg.thinking_level;
      items.push(
        el("span", {
          className: "ai-usage-badge thinking",
          text: `Thinking: ${thinkLabel}`,
        })
      );
    }

    if (hasTokenOrCost || msg.mode === "llm" || (msg.model_id && msg.model_id !== "grounded_local")) {
      const thinkSegment =
        msg.reasoning_tokens > 0 ? ` · think ${formatInt(msg.reasoning_tokens)}` : "";
      items.push(
        el("span", {
          text: `Tokens: ${formatInt(msg.total_tokens)} (in ${formatInt(msg.prompt_tokens)} · out ${formatInt(msg.completion_tokens)}${thinkSegment})`,
        }),
        el("span", {
          text: `Credit: ${formatCredits(msg.cost_credits)}`,
        })
      );
    } else {
      items.push(el("span", { text: "Tra cứu cục bộ · 0 credit" }));
    }

    return el("div", { className: "ai-usage-footer" }, items);
  }

  function renderChatTab(user, repo, nodes, centerNodeId, centerNode) {
    const frag = document.createDocumentFragment();
    const activeConv = conversations.find((c) => c.id === activeConversationId) || null;

    /* 1. Session Management Bar */
    const sessionSelect = el(
      "select",
      {
        className: "select smallInput ai-session-select",
        "aria-label": "Chọn phiên trò chuyện AI",
        disabled: loadingChat || sendingChat || busySessionOp,
        onChange: (e) => {
          const cid = e.target.value;
          sessionBarMode = null;
          sessionTitleDraft = "";
          if (!cid) {
            activeConversationId = "";
            activeConvTotals = { total_tokens: 0, total_cost_credits: 0 };
            messages = [];
            rawModeMessages.clear();
            render();
          } else {
            loadConversationMessages(cid);
          }
        },
      },
      [
        el("option", { value: "", text: "-- Phiên trò chuyện mới --" }),
        ...conversations.map((c) => {
          const label = formatConversationLabel(c, 34);
          const countNum = Number(c.message_count);
          const countText = Number.isFinite(countNum) ? ` (${countNum})` : "";
          const opt = el("option", { value: c.id, text: `${label}${countText}` });
          if (c.id === activeConversationId) opt.selected = true;
          return opt;
        }),
      ]
    );

    const newSessionBtn = el("button", {
      type: "button",
      className: `btn small${sessionBarMode === "create" ? " primary" : " ghost"}`,
      title: "Tạo phiên trò chuyện mới",
      text: "+ Mới",
      disabled: sendingChat || busySessionOp,
      onClick: () => {
        if (sessionBarMode === "create") {
          sessionBarMode = null;
          sessionTitleDraft = "";
        } else {
          sessionBarMode = "create";
          sessionTitleDraft = "";
        }
        render();
        const inputEl = containerEl.querySelector(".ai-session-inline input");
        if (inputEl) inputEl.focus();
      },
    });

    const renameSessionBtn = el("button", {
      type: "button",
      className: `btn small${sessionBarMode === "rename" ? " primary" : " ghost"}`,
      title: "Đổi tên phiên trò chuyện đang chọn",
      text: "✎ Đổi tên",
      disabled: !activeConversationId || sendingChat || busySessionOp,
      onClick: () => {
        if (!activeConversationId) return;
        if (sessionBarMode === "rename") {
          sessionBarMode = null;
          sessionTitleDraft = "";
        } else {
          sessionBarMode = "rename";
          sessionTitleDraft = activeConv?.title || "";
        }
        render();
        const inputEl = containerEl.querySelector(".ai-session-inline input");
        if (inputEl) {
          inputEl.focus();
          inputEl.select();
        }
      },
    });

    const deleteSessionBtn = el("button", {
      type: "button",
      className: `btn small${sessionBarMode === "delete" ? " danger" : " ghost"}`,
      title: "Xóa phiên trò chuyện đang chọn",
      text: "🗑 Xóa",
      disabled: !activeConversationId || sendingChat || busySessionOp,
      onClick: () => {
        if (!activeConversationId) return;
        sessionBarMode = sessionBarMode === "delete" ? null : "delete";
        render();
      },
    });

    frag.append(
      el("div", { className: "ai-session-bar" }, [
        sessionSelect,
        el("div", { className: "ai-session-actions" }, [
          newSessionBtn,
          renameSessionBtn,
          deleteSessionBtn,
        ]),
      ])
    );

    const inlineBar = renderInlineSessionAction(activeConv);
    if (inlineBar) frag.append(inlineBar);

    /* Session Summary Strip (when active session has usage) */
    if (activeConversationId) {
      const msgTokensSum = messages.reduce((acc, m) => acc + (Number(m.total_tokens) || 0), 0);
      const msgCreditsSum = messages.reduce((acc, m) => acc + (Number(m.cost_credits) || 0), 0);
      const sessionTokens = Math.max(
        Number(activeConv?.total_tokens) || 0,
        Number(activeConvTotals.total_tokens) || 0,
        msgTokensSum
      );
      const sessionCredits = Math.max(
        Number(activeConv?.total_cost_credits) || 0,
        Number(activeConvTotals.total_cost_credits) || 0,
        msgCreditsSum
      );
      if (sessionTokens > 0 || sessionCredits > 0) {
        frag.append(
          el("div", { className: "ai-session-summary" }, [
            el("span", {
              text: `Tổng phiên: ${formatInt(sessionTokens)} token · ${formatCredits(sessionCredits)} credits`,
            }),
          ])
        );
      }
    }

    /* 2. Model, Thinking & Current Center Node Controls */
    const modelSelect = el(
      "select",
      {
        className: "select smallInput",
        "aria-label": "Chọn model AI",
        title: "Model AI và hạn mức câu hỏi còn lại trong ngày",
        disabled: sendingChat,
        onChange: (e) => {
          selectedModelKey = e.target.value;
          persistConversationPrefs({ model_key: selectedModelKey });
          render();
        },
      },
      models.map((m) => {
        const lim = Number(m.daily_limit ?? 0);
        const rem = Math.max(0, Number(m.remaining_today ?? m.daily_limit ?? 0));
        const quotaSuffix = lim <= 0 ? " (Không giới hạn)" : ` (còn ${rem}/${lim})`;
        const disabled = isModelDisabled(m);
        const opt = el("option", {
          value: m.key,
          disabled,
          text: `${m.label || m.key}${quotaSuffix}`,
        });
        if (m.key === selectedModelKey) opt.selected = true;
        return opt;
      })
    );

    const thinkingSelect = el(
      "select",
      {
        className: "select smallInput",
        "aria-label": "Mức suy luận (Thinking)",
        title: "Mức độ suy luận (Reasoning / Thinking effort)",
        disabled: sendingChat,
        onChange: (e) => {
          selectedThinkingLevel = e.target.value;
          persistConversationPrefs({ thinking_level: selectedThinkingLevel });
          render();
        },
      },
      thinkingLevels.map((lvl) => {
        const opt = el("option", {
          value: lvl.key,
          text: `Thinking: ${lvl.label}`,
        });
        if (lvl.key === selectedThinkingLevel) opt.selected = true;
        return opt;
      })
    );

    lastRenderedCenterId = centerNodeId;
    const centerPill = el(
      "button",
      {
        type: "button",
        className: "ai-center-pill",
        disabled: !centerNode,
        title: centerNode
          ? `Công cụ tra cứu sẽ đọc Node tâm "${centerNode.name}" và tối đa 5 láng giềng. Bấm để căn giữa đồ thị.`
          : "Chưa có Node tâm nào được chọn trên đồ thị.",
        onClick: () => {
          if (centerNode?.id && typeof onJumpToNode === "function") {
            onJumpToNode(centerNode.id);
          }
        },
      },
      [
        el("span", {
          text: centerNode
            ? `◎ Tâm hiện tại: ${centerNode.name}`
            : "◎ Tâm hiện tại: (chưa chọn Node)",
        }),
      ]
    );

    const contextRowChildren = [centerPill];
    if (isRepoEditable(repo)) {
      const isAuto = selectedApprovalMode === "auto";
      contextRowChildren.push(
        el("button", {
          type: "button",
          className: `btn small mode-toggle-btn ai-approval-toggle ${isAuto ? "auto" : "review"}`,
          "aria-pressed": String(isAuto),
          disabled: sendingChat || busySessionOp,
          title: isAuto
            ? "Đang ở chế độ Toàn quyền: AI áp dụng trực tiếp vào đồ thị & ghi lịch sử hoàn tác. Nhấn để chuyển về Cần duyệt."
            : "Đang ở chế độ Cần duyệt (BR-17): AI tạo đề xuất chờ bạn phê duyệt. Nhấn để bật Toàn quyền.",
          text: isAuto ? "⚡ Toàn quyền" : "🛡 Cần duyệt",
          onClick: () => {
            selectedApprovalMode = isAuto ? "review" : "auto";
            persistConversationPrefs({ approval_mode: selectedApprovalMode });
            notify(
              selectedApprovalMode === "auto"
                ? "Đã bật chế độ ⚡ Toàn quyền cho phiên AI (có thể hoàn tác trong tab ↶ Lịch sử)."
                : "Đã chuyển về chế độ 🛡 Cần duyệt (BR-17) cho phiên AI."
            );
            render();
          },
        })
      );
    }
    if (modelsLoaded && !llmConfigured) {
      contextRowChildren.push(
        el("span", {
          className: "ai-mode-pill",
          title: "Chưa cấu hình khóa OpenRouter — trợ lý đang trả lời bằng bộ tra cứu cục bộ",
          text: "Local",
        })
      );
    }

    frag.append(
      el("div", { className: "ai-controls-bar" }, [
        el("div", { className: "ai-model-row" }, [modelSelect, thinkingSelect]),
        el("div", { className: "ai-context-row" }, contextRowChildren),
      ])
    );

    /* 3. Messages Stream */
    const msgList = el("div", { className: "ai-messages", role: "log", "aria-live": "polite" });

    if (loadingChat && !messages.length) {
      msgList.append(el("div", { className: "muted tiny", text: "Đang tải lịch sử hội thoại…" }));
    } else if (!messages.length) {
      msgList.append(
        el("div", {
          className: "notice",
          style: "margin: 0;",
          text: repo.editable
            ? `Hỏi trợ lý AI về Node tâm, các láng giềng hoặc yêu cầu tạo Node mới trong kho "${repo.name}".`
            : `Kho "${repo.name}" đang ở chế độ chỉ đọc. Bạn có thể hỏi đáp và tra cứu nội dung quanh Node tâm.`,
        })
      );
    } else {
      for (let msgIdx = 0; msgIdx < messages.length; msgIdx += 1) {
        const msg = messages[msgIdx];
        const isUser = msg.role === "user";
        const msgKey = msg.id ? String(msg.id) : `idx_${msgIdx}`;
        const isRaw = !isUser && rawModeMessages.has(msgKey);

        const headChildren = [
          el("span", { className: "tiny ai-msg-role", text: isUser ? "Bạn" : "Trợ lý AI" }),
        ];

        if (!isUser) {
          const modeBtn = el("button", {
            type: "button",
            className: `ai-msg-action-btn${isRaw ? " active" : ""}`,
            "aria-pressed": String(isRaw),
            title: isRaw
              ? "Hiển thị bản định dạng phong phú (Markdown, Bảng, Code)"
              : "Xem văn bản Markdown gốc chưa định dạng (Thô)",
            text: isRaw ? "Định dạng" : "Thô",
            onClick: () => {
              if (rawModeMessages.has(msgKey)) rawModeMessages.delete(msgKey);
              else rawModeMessages.add(msgKey);
              render();
            },
          });

          const copyBtn = el("button", {
            type: "button",
            className: "ai-msg-action-btn ai-copy-btn",
            title: "Sao chép toàn bộ nội dung phản hồi",
            text: "📋 Chép",
          });
          copyBtn.addEventListener("click", async () => {
            const ok = await copyTextToClipboard(msg.content || "");
            if (!ok) {
              notify("Không thể sao chép tự động trên trình duyệt này.");
              return;
            }
            copyBtn.textContent = "✓ Đã chép";
            if (copyBtn.classList) copyBtn.classList.add("copied");
            if (copyBtn._copyResetTimer) clearTimeout(copyBtn._copyResetTimer);
            copyBtn._copyResetTimer = setTimeout(() => {
              copyBtn.textContent = "📋 Chép";
              if (copyBtn.classList) copyBtn.classList.remove("copied");
            }, 1800);
          });

          headChildren.push(el("div", { className: "ai-msg-actions" }, [modeBtn, copyBtn]));
        }

        let bodyEl;
        if (isRaw || msg.is_error) {
          bodyEl = el(
            "div",
            { className: `ai-msg-body${isRaw ? " is-raw" : ""}` },
            isRaw
              ? [el("pre", { className: "ai-msg-raw", text: msg.content || "" })]
              : [document.createTextNode(msg.content || "")]
          );
        } else {
          const richEl = renderRichMarkdown(msg.content || "", {
            nodes,
            referencedNodes: msg.referenced_nodes,
            onJumpToNode: (nodeId) => {
              if (typeof onJumpToNode === "function" && nodeId) {
                onJumpToNode(nodeId);
                syncCenterNodePillInPlace();
              }
            },
            onCopy: (_copied, ok) => {
              if (!ok) notify("Không thể sao chép tự động trên trình duyệt này.");
            },
          });
          bodyEl = el("div", { className: "ai-msg-body is-rich" }, [richEl]);
        }

        const bubbleChildren = [
          el("div", { className: "ai-msg-head" }, headChildren),
          bodyEl,
        ];

        /* Executed Agent Tool Call Badges */
        if (!isUser && Array.isArray(msg.tool_calls) && msg.tool_calls.length > 0) {
          const toolsWrap = el("div", { className: "ai-tools" });
          for (const tc of msg.tool_calls) {
            const label = TOOL_CALL_LABELS[tc?.name] || tc?.name || "Công cụ";
            toolsWrap.append(
              el("span", {
                className: "ai-tool-badge",
                title: tc?.summary || label,
                text: `🛠 ${label}`,
              })
            );
          }
          bubbleChildren.push(toolsWrap);
        }

        /* Inline BR-17 Proposal Action Cards (e.g. create_node) */
        if (!isUser && msg.proposals?.length) {
          const inlinePropsEl = renderInlineProposalsForMessage(msg.proposals, repo, nodes);
          if (inlinePropsEl) bubbleChildren.push(inlinePropsEl);
        }

        /* Referenced Node Jump Pills */
        if (!isUser && Array.isArray(msg.referenced_nodes) && msg.referenced_nodes.length > 0) {
          const refsWrap = el("div", { className: "ai-refs" });
          for (const refNode of msg.referenced_nodes) {
            if (!refNode?.name) continue;
            refsWrap.append(
              el("button", {
                type: "button",
                className: "ai-ref-pill pill",
                title: refNode.brief
                  ? `${refNode.name}: ${refNode.brief}`
                  : `Chuyển tới Node ${refNode.name}`,
                text: `◎ ${refNode.name}`,
                onClick: () => {
                  if (typeof onJumpToNode === "function" && refNode.id) {
                    onJumpToNode(refNode.id);
                    syncCenterNodePillInPlace();
                  }
                },
              })
            );
          }
          if (refsWrap.childNodes.length > 0) {
            bubbleChildren.push(refsWrap);
          }
        }

        /* Per-Turn Usage & Credit Footer */
        if (!isUser) {
          const usageFooter = renderMessageUsageFooter(msg);
          if (usageFooter) bubbleChildren.push(usageFooter);
        }

        const msgCls = `ai-msg ${isUser ? "user" : "assistant"}${msg.is_error ? " error" : ""}`;
        msgList.append(el("div", { className: msgCls }, bubbleChildren));
      }
    }

    if (sendingChat) {
      const activeModel = models.find((m) => m.key === selectedModelKey);
      const modelHint = activeModel ? ` (${activeModel.label})` : "";
      msgList.append(
        el("div", { className: "ai-msg assistant" }, [
          el("div", { className: "tiny", text: `Trợ lý AI${modelHint}` }),
          el("div", {
            className: "muted",
            style: "margin-top: 3px;",
            text: "Đang phân tích ngữ cảnh đồ thị & suy luận…",
          }),
        ])
      );
    }

    frag.append(msgList);

    /* 4. Message Composer */
    const textarea = el("textarea", {
      className: "textarea smallInput",
      rows: "2",
      placeholder: repo.editable
        ? "Hỏi về Node tâm, láng giềng hoặc yêu cầu tạo Node mới… (Enter để gửi)"
        : "Hỏi về Node tâm, liên kết hoặc nội dung trong kho… (Enter để gửi)",
      disabled: sendingChat,
      onInput: (e) => {
        composerDraft = e.target.value;
      },
    });
    textarea.value = composerDraft;

    const sendBtn = el("button", {
      type: "submit",
      className: "btn primary",
      text: sendingChat ? "Đang gửi…" : "Gửi",
      disabled: sendingChat,
    });

    const composer = el(
      "form",
      {
        className: "ai-composer",
        onSubmit: (e) => {
          e.preventDefault();
          const val = textarea.value;
          if (!val.trim()) return;
          composerDraft = "";
          textarea.value = "";
          handleSendChat(val);
        },
      },
      [textarea, sendBtn]
    );

    textarea.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        composer.requestSubmit();
      }
    });

    frag.append(composer);
    return frag;
  }

  function renderProposalsTab(repo, nodes) {
    const frag = document.createDocumentFragment();
    const body = el("div", { className: "proposal-list" });

    const topRow = el("div", { className: "row space-between" }, [
      el("span", {
        className: "tiny",
        text: "BR-17: Mọi đề xuất từ AI/MCP cần chủ kho phê duyệt trước khi ghi vào đồ thị.",
      }),
      el("button", {
        type: "button",
        className: "btn small ghost",
        text: loadingProposals ? "Đang tải…" : "↻ Làm mới",
        disabled: loadingProposals,
        onClick: () => loadProposals(),
      }),
    ]);
    body.append(topRow);

    if (!isRepoEditable(repo)) {
      body.append(
        el("div", {
          className: "notice",
          style: "margin: 0;",
          text: "Kho hiện tại chỉ đọc nên không có quyền duyệt đề xuất thay đổi.",
        })
      );
      frag.append(body);
      return frag;
    }

    if (loadingProposals && !proposals.length) {
      body.append(el("div", { className: "muted tiny", text: "Đang tải danh sách đề xuất…" }));
    } else if (!proposals.length) {
      body.append(
        el("div", {
          className: "notice",
          style: "margin: 0;",
          text: "Chưa có đề xuất thay đổi nào cho kho tri thức này.",
        })
      );
    } else {
      for (const p of proposals) {
        const effStatus = resolveEffectiveProposalStatus(p);
        const opCode = p.payload?.op || "unknown";
        const opLabel = PROPOSAL_OP_LABELS[opCode] || opCode;
        const statusLabel = PROPOSAL_STATUS_LABELS[effStatus] || effStatus;
        const isBusy = busyProposalId === p.id;
        const approveText =
          opCode === "create_node" ? "✓ Duyệt & Tạo Node" : "✓ Duyệt & Áp dụng";

        const cardChildren = [
          el("div", { className: "proposal-card-head row space-between" }, [
            el("strong", { text: opLabel }),
            el("span", {
              className: `proposal-status ${effStatus}`,
              "data-status": effStatus,
              text: statusLabel,
            }),
          ]),
          el("div", {
            className: "tiny",
            style: "margin-top: 4px; color: var(--text);",
            text: summarizeProposalTarget(p, nodes),
          }),
          el("div", {
            className: "tiny",
            style: "margin-top: 4px;",
            text:
              effStatus === "draft" && p.expires_at
                ? `Tạo lúc ${formatDateTime(p.created_at)} · Hết hạn ${formatDateTime(p.expires_at)}`
                : `Tạo lúc ${formatDateTime(p.created_at)}`,
          }),
        ];

        if (effStatus === "draft") {
          cardChildren.push(
            el("div", { className: "toolbar", style: "margin-top: 8px;" }, [
              el("button", {
                type: "button",
                className: "btn primary small",
                text: isBusy ? "Đang xử lý…" : approveText,
                disabled: Boolean(busyProposalId),
                onClick: () => handleProposalAction(p.id, "approve"),
              }),
              el("button", {
                type: "button",
                className: "btn danger small",
                text: "✕ Từ chối",
                disabled: Boolean(busyProposalId),
                onClick: () => handleProposalAction(p.id, "reject"),
              }),
            ])
          );
        }

        body.append(el("div", { className: "proposal-card" }, cardChildren));
      }
    }

    frag.append(body);
    return frag;
  }

  function renderRevisionsTab(repo, nodes) {
    const frag = document.createDocumentFragment();
    const body = el("div", { className: "revision-list" });

    const topRow = el("div", { className: "row space-between" }, [
      el("span", {
        className: "tiny",
        text: "Lịch sử thay đổi tự động từ AI/MCP — nhấn Hoàn tác để khôi phục trạng thái trước đó.",
      }),
      el("button", {
        type: "button",
        className: "btn small ghost",
        text: loadingRevisions ? "Đang tải…" : "↻ Làm mới",
        disabled: loadingRevisions,
        onClick: () => loadRevisions(),
      }),
    ]);
    body.append(topRow);

    if (!isRepoEditable(repo)) {
      body.append(
        el("div", {
          className: "notice",
          style: "margin: 0;",
          text: "Kho hiện tại chỉ đọc nên không thể xem hoặc hoàn tác lịch sử chỉnh sửa.",
        })
      );
      frag.append(body);
      return frag;
    }

    if (loadingRevisions && !revisions.length) {
      body.append(el("div", { className: "muted tiny", text: "Đang tải lịch sử thay đổi…" }));
    } else if (!revisions.length) {
      body.append(
        el("div", {
          className: "notice",
          style: "margin: 0;",
          text: "Chưa có bản ghi lịch sử chỉnh sửa tự động nào cho kho này.",
        })
      );
    } else {
      for (const rev of revisions) {
        const opCode = rev.operation || "update_node";
        const opLabel = REVISION_OP_LABELS[opCode] || opCode;
        const srcKey = String(rev.source || "ai").toLowerCase();
        const srcLabel = REVISION_SOURCE_LABELS[srcKey] || String(rev.source || "AI").toUpperCase();
        const isReverted = Boolean(rev.reverted_at);
        const isBusy = busyRevisionId === rev.id;

        const snapName =
          rev.after_snapshot?.name ||
          rev.before_snapshot?.name ||
          (rev.node_id
            ? (nodes || []).find((n) => n.id === rev.node_id)?.name || String(rev.node_id).slice(0, 8)
            : "");

        const cardChildren = [
          el("div", { className: "revision-card-head" }, [
            el("div", { className: "row", style: "gap: 6px; flex-wrap: wrap;" }, [
              el("strong", { text: opLabel }),
              el("span", {
                className: `revision-source-badge ${srcKey === "mcp" ? "mcp" : srcKey === "ai" ? "ai" : ""}`,
                text: srcLabel,
              }),
            ]),
            el("span", {
              className: `proposal-status ${isReverted ? "expired" : "applied"}`,
              text: isReverted ? "Đã hoàn tác" : "Đã áp dụng",
            }),
          ]),
          snapName
            ? el("div", {
                className: "tiny",
                style: "color: var(--text);",
                text: `Node: "${snapName}"`,
              })
            : null,
          el("div", {
            className: "tiny",
            text: isReverted
              ? `Áp dụng: ${formatDateTime(rev.created_at)} · Hoàn tác: ${formatDateTime(rev.reverted_at)}`
              : `Áp dụng lúc ${formatDateTime(rev.created_at)}`,
          }),
          el("div", { className: "toolbar", style: "margin-top: 4px;" }, [
            el("button", {
              type: "button",
              className: "btn small",
              text: isReverted ? "✓ Đã hoàn tác" : isBusy ? "Đang hoàn tác…" : "↶ Hoàn tác",
              disabled: isReverted || Boolean(busyRevisionId),
              onClick: () => handleRevertRevision(rev.id),
            }),
          ]),
        ];

        body.append(
          el("div", { className: `revision-card${isReverted ? " reverted" : ""}` }, cardChildren)
        );
      }
    }

    frag.append(body);
    return frag;
  }

  function render() {
    const { user, repo, nodes, centerNodeId, centerNode } = getContext();
    const editable = isRepoEditable(repo);
    if (!editable && (activeTab === "proposals" || activeTab === "revisions")) {
      activeTab = "chat";
    }

    const prevMsgBox = containerEl.querySelector(".ai-messages");
    const prevScrollTop = prevMsgBox ? prevMsgBox.scrollTop : null;

    const draftCount = proposals.filter((p) => resolveEffectiveProposalStatus(p) === "draft").length;

    containerEl.classList.toggle("wide", isWideDrawer);
    containerEl.replaceChildren();

    const headLeft = el("div", { style: "min-width: 0;" }, [
      el("div", { className: "row", style: "gap: 6px; flex-wrap: wrap;" }, [
        el("strong", { text: "✨ Trợ lý AI" }),
        repo && !editable ? el("span", { className: "badge", text: "Chỉ đọc" }) : null,
      ]),
      el("div", {
        className: "tiny",
        style: "overflow: hidden; text-overflow: ellipsis; white-space: nowrap;",
        text: repo ? repo.name : "Chưa chọn kho tri thức",
      }),
    ]);

    const wideToggleBtn = el("button", {
      type: "button",
      className: `btn small ghost ai-wide-toggle-btn${isWideDrawer ? " active" : ""}`,
      "aria-pressed": String(isWideDrawer),
      "aria-label": isWideDrawer
        ? "Thu gọn chiều rộng bảng Trợ lý AI"
        : "Mở rộng chiều rộng bảng Trợ lý AI",
      title: isWideDrawer
        ? "Thu gọn chiều rộng bảng Trợ lý AI"
        : "Mở rộng chiều rộng (~680px) để xem bảng dữ liệu và khối mã thoải mái hơn",
      text: isWideDrawer ? "⤡ Thu gọn" : "⤢ Mở rộng",
      onClick: () => {
        isWideDrawer = !isWideDrawer;
        containerEl.classList.toggle("wide", isWideDrawer);
        saveWideDrawerPref(isWideDrawer);
        render();
      },
    });

    const head = el("div", { className: "ai-drawer-head row space-between" }, [
      headLeft,
      el("div", { className: "ai-drawer-head-actions row" }, [
        wideToggleBtn,
        el("button", {
          type: "button",
          className: "btn small ghost",
          "aria-label": "Đóng bảng Trợ lý AI",
          text: "✕",
          onClick: () => close(),
        }),
      ]),
    ]);
    containerEl.append(head);

    const tabs = el("div", { className: "ai-tabs", role: "tablist" }, [
      el("button", {
        type: "button",
        role: "tab",
        "aria-selected": String(activeTab === "chat"),
        className: `ai-tab btn small${activeTab === "chat" ? " active" : " ghost"}`,
        text: "💬 Trợ lý AI",
        onClick: () => {
          if (activeTab === "chat") return;
          activeTab = "chat";
          render();
          loadConversations({ loadSelectedMessages: false });
        },
      }),
      el("button", {
        type: "button",
        role: "tab",
        "aria-selected": String(activeTab === "proposals"),
        className: `ai-tab btn small${activeTab === "proposals" ? " active" : " ghost"}`,
        text: draftCount > 0 ? `✎ Đề xuất (${draftCount})` : "✎ Đề xuất",
        disabled: !user || !editable,
        title: !editable
          ? "Chỉ khả dụng cho kho bạn có quyền chỉnh sửa"
          : "Duyệt đề xuất thay đổi (BR-17)",
        onClick: () => {
          if (!user || !editable || activeTab === "proposals") return;
          activeTab = "proposals";
          render();
          loadProposals();
        },
      }),
      el("button", {
        type: "button",
        role: "tab",
        "aria-selected": String(activeTab === "revisions"),
        className: `ai-tab btn small${activeTab === "revisions" ? " active" : " ghost"}`,
        text: "↶ Lịch sử",
        disabled: !user || !editable,
        title: !editable
          ? "Chỉ khả dụng cho kho bạn có quyền chỉnh sửa"
          : "Xem lịch sử thay đổi tự động và hoàn tác",
        onClick: () => {
          if (!user || !editable || activeTab === "revisions") return;
          activeTab = "revisions";
          render();
          loadRevisions();
        },
      }),
    ]);
    containerEl.append(tabs);

    if (!user) {
      containerEl.append(
        el("div", { className: "ai-messages" }, [
          el("div", {
            className: "notice",
            style: "margin: 0;",
            text: "Vui lòng đăng nhập để trò chuyện với Trợ lý AI và duyệt đề xuất thay đổi.",
          }),
        ])
      );
      return;
    }

    if (!repo) {
      containerEl.append(
        el("div", { className: "ai-messages" }, [
          el("div", {
            className: "notice",
            style: "margin: 0;",
            text: "Hãy chọn một kho tri thức để bắt đầu hỏi đáp cùng Trợ lý AI.",
          }),
        ])
      );
      return;
    }

    if (activeTab === "proposals") {
      containerEl.append(renderProposalsTab(repo, nodes));
    } else if (activeTab === "revisions") {
      containerEl.append(renderRevisionsTab(repo, nodes));
    } else {
      containerEl.append(renderChatTab(user, repo, nodes, centerNodeId, centerNode));
      if (prevScrollTop !== null) {
        const nextMsgBox = containerEl.querySelector(".ai-messages");
        if (nextMsgBox) nextMsgBox.scrollTop = prevScrollTop;
      }
    }
  }

  async function refresh() {
    const { user, repo } = getContext();
    const currentRepoId = repo?.id || null;
    const repoChanged = currentRepoId !== lastRepoId;
    if (repoChanged) {
      lastRepoId = currentRepoId;
      conversations = [];
      activeConversationId = "";
      activeConvTotals = { total_tokens: 0, total_cost_credits: 0 };
      selectedApprovalMode = "review";
      messages = [];
      rawModeMessages.clear();
      proposals = [];
      revisions = [];
      sessionBarMode = null;
      sessionTitleDraft = "";
      composerDraft = "";
      if (!isRepoEditable(repo)) activeTab = "chat";
    }

    if (!user) {
      modelsLoaded = false;
      llmConfigured = false;
    }

    render();
    if (!isOpen || !user || !repo) return;

    loadModels({ silent: true });

    if (sendingChat && !repoChanged) {
      if (isRepoEditable(repo)) loadProposals({ silent: true });
      return;
    }

    if (activeTab === "proposals" && isRepoEditable(repo)) {
      await loadProposals();
    } else if (activeTab === "revisions" && isRepoEditable(repo)) {
      await loadRevisions();
    } else {
      await loadConversations({ loadSelectedMessages: Boolean(activeConversationId) });
      if (isRepoEditable(repo)) {
        loadProposals({ silent: true });
      }
    }
  }

  function open() {
    isOpen = true;
    containerEl.classList.remove("hidden");
    containerEl.classList.toggle("wide", isWideDrawer);
    containerEl.classList.add("open");
    containerEl.setAttribute("aria-hidden", "false");
    refresh();
  }

  function close() {
    isOpen = false;
    containerEl.classList.remove("open");
    containerEl.classList.add("hidden");
    containerEl.setAttribute("aria-hidden", "true");
  }

  function toggle() {
    if (isOpen) close();
    else open();
  }

  return { open, close, toggle, refresh, refreshModels: () => loadModels({ silent: true }) };
}
