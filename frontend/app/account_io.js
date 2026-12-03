/* Import/Export JSON/CSV/XLSX modal and 4-tab Account / MCP Token modal controllers. */

import { API_BASE, getAccessToken } from "./api.js";

const IMPORT_CONFLICT_STRATEGIES = [
  {
    value: "merge_append",
    label: "Gộp bổ sung (giữ cũ, thêm mới & gộp liên kết)",
  },
  {
    value: "skip",
    label: "Bỏ qua Node trùng tên (chỉ thêm Node mới & nối cạnh)",
  },
  {
    value: "overwrite",
    label: "Ghi đè Node trùng tên (giữ nguyên liên kết cũ)",
  },
  {
    value: "fail",
    label: "Báo lỗi nếu có Node trùng tên",
  },
];

function resolveApiPath(path) {
  if (API_BASE && typeof path === "string" && (path.startsWith("/api/") || path.startsWith("/mcp"))) {
    return `${API_BASE}${path}`;
  }
  return path;
}

function buildAuthHeaders(extra = {}) {
  const headers = { ...extra };
  const token = getAccessToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

function parseDownloadFilename(contentDisposition, fallbackName) {
  const raw = String(contentDisposition || "");
  const utf8Match = /filename\*=UTF-8''([^;\r\n]+)/i.exec(raw);
  if (utf8Match) {
    try {
      return decodeURIComponent(utf8Match[1].trim());
    } catch {
      return utf8Match[1].trim();
    }
  }
  const basicMatch = /filename="?([^";\r\n]+)"?/i.exec(raw);
  return basicMatch ? basicMatch[1].trim() : fallbackName;
}

const MCP_SCOPES = [
  { value: "repository:read", label: "repository:read", desc: "Đọc thông tin kho" },
  { value: "repository:write", label: "repository:write", desc: "Tạo & cập nhật kho Dự án P" },
  { value: "node:read", label: "node:read", desc: "Tìm & đọc chi tiết Node" },
  { value: "graph:read", label: "graph:read", desc: "Đọc ngữ cảnh & láng giềng" },
  { value: "proposal:create", label: "proposal:create", desc: "Tạo đề xuất thay đổi (BR-17)" },
  { value: "graph:write", label: "graph:write", desc: "Ghi trực tiếp đồ thị (khi bật Toàn quyền)" },
];

// Sentinel select value: account-level Key X (repository_id: null) letting the Agent create its own repo.
const MCP_AUTO_REPO_VALUE = "auto";

function buildQuickConnectSnippets(endpointUrl, token) {
  const claudeCli = `claude mcp add --transport http knn ${endpointUrl} --header "Authorization: Bearer ${token}"`;
  const mcpJson = JSON.stringify({
    mcpServers: {
      knn: {
        serverUrl: endpointUrl,
        url: endpointUrl,
        headers: { Authorization: `Bearer ${token}` },
      },
    },
  });
  const initPrompt =
    "Use the knn MCP server to call get_project_digest (or ingest_project_blueprint if the repository is empty) to scan this project's codebase and sync its architecture, modules, data models, APIs, and business rules with file path anchors (metadata.files) to the Knowledge Graph.";
  return [
    { key: "claude", label: "📋 Lệnh Claude Code CLI", text: claudeCli },
    { key: "json", label: "📋 Cấu hình Antigravity / Cursor (mcp.json)", text: mcpJson },
    { key: "prompt", label: "📋 Prompt khởi tạo Dự án P", text: initPrompt },
  ];
}

const MCP_APPROVAL_MODES = [
  {
    value: "review",
    label: "🛡 Cần phê duyệt (An toàn - Mặc định, BR-17)",
  },
  {
    value: "auto",
    label: "⚡ Giao toàn quyền (Tự động áp dụng + Có lịch sử hoàn tác)",
  },
];

const GENDER_OPTIONS = [
  { value: "", label: "Không chọn" },
  { value: "male", label: "Nam" },
  { value: "female", label: "Nữ" },
  { value: "other", label: "Khác" },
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

function showDialog(dialogEl) {
  if (!dialogEl) return;
  if (typeof dialogEl.showModal === "function") {
    if (!dialogEl.open) dialogEl.showModal();
  } else {
    dialogEl.setAttribute("open", "");
  }
}

function closeDialog(dialogEl) {
  if (!dialogEl) return;
  if (typeof dialogEl.close === "function") {
    if (dialogEl.open) dialogEl.close();
  } else {
    dialogEl.removeAttribute("open");
  }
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

function sanitizeFilename(name) {
  const cleaned = String(name || "knowledge-repo")
    .trim()
    .replace(/[<>:"/\\|?*\x00-\x1f]+/g, "-")
    .replace(/\s+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");
  return cleaned || "knowledge-repo";
}

function resolveMcpEndpointUrl() {
  const configured = (
    window.KNN_API_BASE ||
    document.querySelector('meta[name="knn-api-base"]')?.content ||
    ""
  )
    .trim()
    .replace(/\/+$/, "");
  const base = configured || window.location.origin;
  return `${base}/mcp`;
}

async function copyToClipboard(text) {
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

/* =========================================================================
 * 1. IMPORT / EXPORT MODAL CONTROLLER
 * ========================================================================= */
export function createImportExportController({ dialogEl, api, toast, getState, onRepoMutated }) {
  if (!dialogEl) {
    throw new Error("createImportExportController requires a valid dialogEl");
  }

  let mode = "json"; // "json" | "csv" | "xlsx"
  let rawText = "";
  let selectedFile = null;
  let conflictStrategy = "merge_append";
  let autoLink = false;
  let previewData = null;
  let errorText = "";
  let busy = false;

  function notify(msg) {
    if (typeof toast === "function") toast(msg);
  }

  function getActiveRepo() {
    const st = (typeof getState === "function" ? getState() : {}) || {};
    return st.snapshot?.repository || null;
  }

  function triggerBlobDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  async function handleExport(repo) {
    if (!repo || busy) return;
    busy = true;
    errorText = "";
    render();
    try {
      const payload = await api("GET", `/api/v1/repositories/${repo.id}/export`);
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json;charset=utf-8",
      });
      triggerBlobDownload(blob, `${sanitizeFilename(repo.name)}.json`);
      notify(`Đã xuất dữ liệu kho "${repo.name}" thành tệp JSON.`);
    } catch (err) {
      errorText = err.message || "Không thể xuất dữ liệu JSON.";
      notify(errorText);
    } finally {
      busy = false;
      render();
    }
  }

  async function handleDownloadTemplate(fmt) {
    if (busy) return;
    busy = true;
    errorText = "";
    render();
    try {
      const resp = await fetch(resolveApiPath(`/api/v1/import/template?format=${encodeURIComponent(fmt)}`), {
        method: "GET",
        headers: buildAuthHeaders({ Accept: "*/*" }),
      });
      if (!resp.ok) {
        let msg = `Không thể tải tệp mẫu ${fmt.toUpperCase()} (HTTP ${resp.status}).`;
        try {
          const errJson = await resp.json();
          if (errJson?.error) msg = errJson.error;
        } catch {}
        throw new Error(msg);
      }
      const blob = await resp.blob();
      const fallback = fmt === "xlsx" ? "knn-import-template.xlsx" : "knn-import-template.csv";
      const filename = parseDownloadFilename(resp.headers.get("Content-Disposition"), fallback);
      triggerBlobDownload(blob, filename);
      notify(`Đã tải xuống tệp mẫu ${fmt.toUpperCase()}.`);
    } catch (err) {
      errorText = err.message || `Không thể tải tệp mẫu ${fmt.toUpperCase()}.`;
      notify(errorText);
    } finally {
      busy = false;
      render();
    }
  }

  async function postXlsxImport(repo, { dryRun }) {
    const qs = new URLSearchParams({
      dry_run: dryRun ? "true" : "false",
      conflict_strategy: conflictStrategy,
      auto_link: autoLink ? "true" : "false",
    });
    const formData = new FormData();
    formData.append("file", selectedFile, selectedFile.name || "import.xlsx");

    const resp = await fetch(
      resolveApiPath(`/api/v1/repositories/${repo.id}/import/xlsx?${qs.toString()}`),
      {
        method: "POST",
        headers: buildAuthHeaders({ Accept: "application/json" }),
        body: formData,
      }
    );
    const text = await resp.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }
    if (!resp.ok) {
      const err = new Error(data?.error || `Lỗi HTTP ${resp.status}`);
      err.status = resp.status;
      err.code = data?.code || "error";
      throw err;
    }
    return data;
  }

  function formatImportSuccessToast(result) {
    const created = result?.created_nodes ?? result?.to_create;
    const merged = result?.merged_nodes ?? result?.to_merge;
    const skipped = result?.skipped_nodes ?? result?.to_skip;
    const edges = result?.imported_edges ?? result?.new_edges ?? 0;
    const cats = result?.imported_categories ?? result?.category_count ?? 0;
    if (created !== undefined || merged !== undefined || skipped !== undefined) {
      const parts = [];
      if (created) parts.push(`${created} tạo mới`);
      if (merged) parts.push(`${merged} gộp/cập nhật`);
      if (skipped) parts.push(`${skipped} bỏ qua`);
      const nodeSummary = parts.length ? parts.join(", ") : `${result?.imported_nodes ?? 0} Node`;
      return `Đã nhập dữ liệu: ${nodeSummary} · ${edges} liên kết · ${cats} phân loại.`;
    }
    return `Đã nhập thành công ${result?.imported_nodes ?? 0} Node, ${edges} liên kết, ${cats} phân loại.`;
  }

  async function runImport(repo, { dryRun }) {
    if (!repo || !repo.editable || busy) return;

    if (mode === "xlsx") {
      if (!selectedFile) {
        errorText = "Vui lòng chọn một tệp Excel (.xlsx) để nhập.";
        render();
        return;
      }
      busy = true;
      errorText = "";
      render();
      try {
        const result = await postXlsxImport(repo, { dryRun });
        if (dryRun) {
          previewData = result;
        } else {
          previewData = null;
          selectedFile = null;
          notify(formatImportSuccessToast(result));
          closeDialog(dialogEl);
          if (typeof onRepoMutated === "function") {
            await onRepoMutated();
          }
        }
      } catch (err) {
        errorText = err.message || "Nhập dữ liệu Excel thất bại.";
        notify(errorText);
      } finally {
        busy = false;
        render();
      }
      return;
    }

    const trimmed = rawText.trim();
    if (!trimmed) {
      errorText =
        mode === "json"
          ? "Vui lòng chọn tệp hoặc dán nội dung JSON v1.0."
          : "Vui lòng chọn tệp hoặc dán nội dung CSV.";
      render();
      return;
    }

    const qs = new URLSearchParams({
      dry_run: dryRun ? "true" : "false",
      conflict_strategy: conflictStrategy,
      auto_link: autoLink ? "true" : "false",
    });

    let requestPath;
    let requestBody;
    if (mode === "json") {
      let parsed;
      try {
        parsed = JSON.parse(trimmed);
      } catch {
        errorText = "Nội dung JSON không hợp lệ. Vui lòng kiểm tra lại cú pháp.";
        previewData = null;
        render();
        return;
      }
      requestPath = `/api/v1/repositories/${repo.id}/import?${qs.toString()}`;
      requestBody = parsed;
    } else {
      requestPath = `/api/v1/repositories/${repo.id}/import/csv?${qs.toString()}`;
      requestBody = {
        csv: rawText,
        dry_run: dryRun,
        conflict_strategy: conflictStrategy,
        auto_link: autoLink,
      };
    }

    busy = true;
    errorText = "";
    render();
    try {
      const result = await api("POST", requestPath, requestBody);
      if (dryRun) {
        previewData = result;
      } else {
        previewData = null;
        rawText = "";
        notify(formatImportSuccessToast(result));
        closeDialog(dialogEl);
        if (typeof onRepoMutated === "function") {
          await onRepoMutated();
        }
      }
    } catch (err) {
      errorText = err.message || "Nhập dữ liệu thất bại.";
      notify(errorText);
    } finally {
      busy = false;
      render();
    }
  }

  function renderPreviewBox() {
    if (!previewData) return null;
    const valid = Boolean(previewData.valid);
    const errors = Array.isArray(previewData.errors) ? previewData.errors : [];
    const warnings = Array.isArray(previewData.warnings) ? previewData.warnings : [];

    const edgeDisplay = previewData.new_edges ?? previewData.edge_count ?? 0;
    const children = [
      el("div", { className: "row space-between", style: "flex-wrap: wrap;" }, [
        el("strong", {
          text: valid ? "✓ Dữ liệu hợp lệ — sẵn sàng nhập" : "✕ Dữ liệu có lỗi cần sửa",
        }),
        el("span", {
          className: "badge",
          text: `${previewData.node_count ?? 0} Node · ${edgeDisplay} liên kết · ${previewData.category_count ?? 0} phân loại`,
        }),
      ]),
    ];

    const hasMergeStats =
      previewData.to_create !== undefined ||
      previewData.to_merge !== undefined ||
      previewData.to_skip !== undefined ||
      previewData.new_edges !== undefined;

    if (hasMergeStats) {
      const statPills = [];
      if (previewData.to_create !== undefined) {
        statPills.push(
          el("span", {
            className: "io-stat-pill create",
            text: `＋ Tạo mới: ${previewData.to_create}`,
          })
        );
      }
      if (previewData.to_merge !== undefined) {
        statPills.push(
          el("span", {
            className: "io-stat-pill merge",
            text: `⇄ Gộp / Cập nhật: ${previewData.to_merge}`,
          })
        );
      }
      if (previewData.to_skip !== undefined) {
        statPills.push(
          el("span", {
            className: "io-stat-pill skip",
            text: `↷ Bỏ qua: ${previewData.to_skip}`,
          })
        );
      }
      statPills.push(
        el("span", {
          className: "io-stat-pill edges",
          text: `🔗 Liên kết mới: ${previewData.new_edges ?? previewData.edge_count ?? 0}`,
        })
      );
      if (Number(previewData.cross_links || 0) > 0) {
        statPills.push(
          el("span", {
            className: "io-stat-pill edges",
            text: `⚡ Nối chéo kho: ${previewData.cross_links}`,
          })
        );
      }
      children.push(el("div", { className: "io-preview-stats" }, statPills));
    }

    if (errors.length) {
      const errList = el("ul", { style: "margin: 6px 0 0; padding-left: 18px;" });
      for (const msg of errors.slice(0, 12)) {
        errList.append(el("li", { text: msg }));
      }
      if (errors.length > 12) {
        errList.append(el("li", { text: `… và ${errors.length - 12} lỗi khác.` }));
      }
      children.push(el("div", { className: "io-error", style: "margin-top: 8px;" }, [errList]));
    }

    if (warnings.length) {
      const warnList = el("ul", { style: "margin: 6px 0 0; padding-left: 18px;" });
      for (const msg of warnings.slice(0, 8)) {
        warnList.append(el("li", { text: msg }));
      }
      children.push(
        el("div", { className: "tiny", style: "margin-top: 8px;" }, [
          el("strong", { text: "Cảnh báo:" }),
          warnList,
        ])
      );
    }

    return el("div", { className: "io-preview" }, children);
  }

  function render() {
    const repo = getActiveRepo();
    dialogEl.replaceChildren();
    if (!repo) return;

    const editable = Boolean(repo.editable);
    const bodyChildren = [
      el("div", { className: "section" }, [
        el("div", { className: "label", text: "Xuất dữ liệu (JSON v1.0)" }),
        el("div", {
          className: "tiny",
          style: "margin-bottom: 10px;",
          text: "Tải xuống bản sao đầy đủ gồm phân loại, Node, bí danh, nội dung phụ và liên kết (đã loại bỏ mọi khóa bí mật).",
        }),
        el("button", {
          type: "button",
          className: "btn primary",
          text: busy ? "Đang xuất…" : `⬇ Tải xuống ${sanitizeFilename(repo.name)}.json`,
          disabled: busy,
          onClick: () => handleExport(repo),
        }),
      ]),
    ];

    if (!editable) {
      if (errorText) {
        bodyChildren.push(el("div", { className: "io-error", style: "margin: 0;", text: errorText }));
      }
      bodyChildren.push(
        el("div", {
          className: "notice",
          style: "margin: 0;",
          text: "Kho này không thuộc quyền sở hữu của bạn (chế độ chỉ đọc) nên chỉ hỗ trợ xuất dữ liệu JSON. Hãy sao chép thành kho mới của mình để nhập dữ liệu JSON / CSV / Excel.",
        })
      );
    } else {
      const fileAccept =
        mode === "json"
          ? ".json,application/json"
          : mode === "csv"
            ? ".csv,text/csv"
            : ".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

      const fileInput = el("input", {
        type: "file",
        className: "input smallInput",
        accept: fileAccept,
        disabled: busy,
        onChange: async (e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          if (mode === "xlsx") {
            selectedFile = file;
            previewData = null;
            errorText = "";
            render();
            return;
          }
          try {
            rawText = await file.text();
            previewData = null;
            errorText = "";
            render();
          } catch {
            errorText = "Không thể đọc tệp đã chọn.";
            render();
          }
        },
      });

      let textareaField = null;
      if (mode !== "xlsx") {
        const textarea = el("textarea", {
          className: "textarea",
          rows: "7",
          placeholder:
            mode === "json"
              ? 'Dán nội dung JSON v1.0 ({"schema_version":"1.0","nodes":[...]})…'
              : "name,description,categories,brief,other_names,links\nNode A,Mô tả chi tiết,Chủ đề 1,Tóm tắt ngắn,Alias 1;Alias 2,Node B",
          disabled: busy,
        });
        textarea.value = rawText;
        textarea.addEventListener("input", (e) => {
          rawText = e.target.value;
          previewData = null;
          errorText = "";
        });
        textareaField = el("label", { className: "field", style: "margin-top: 8px;" }, [
          el("span", { text: "Hoặc dán nội dung trực tiếp" }),
          textarea,
        ]);
      }

      const strategySelect = el(
        "select",
        {
          className: "select smallInput",
          disabled: busy,
          onChange: (e) => {
            conflictStrategy = e.target.value;
            previewData = null;
            errorText = "";
            render();
          },
        },
        IMPORT_CONFLICT_STRATEGIES.map((opt) => {
          const o = el("option", { value: opt.value, text: opt.label });
          if (opt.value === conflictStrategy) o.selected = true;
          return o;
        })
      );

      const autoLinkCheckbox = el("input", {
        type: "checkbox",
        disabled: busy,
      });
      autoLinkCheckbox.checked = autoLink;
      autoLinkCheckbox.addEventListener("change", (e) => {
        autoLink = e.target.checked;
        previewData = null;
      });

      const switchMode = (nextMode) => {
        if (mode === nextMode) return;
        mode = nextMode;
        previewData = null;
        errorText = "";
        render();
      };

      const modeHint =
        mode === "csv"
          ? el("div", {
              className: "tiny",
              style: "margin-bottom: 8px;",
              text: "CSV UTF-8 chỉ cần cột Tên (name/tên thẻ) và Mô tả (description/mô tả); tự nhận dấu phẩy/chấm phẩy/Tab; cột tùy chọn: brief, categories, other_names, links.",
            })
          : mode === "xlsx"
            ? el("div", {
                className: "tiny",
                style: "margin-bottom: 8px;",
                text: "Excel (.xlsx) hỗ trợ cả bảng tối giản 1 sheet (Tên, Mô tả, Phân loại, Tóm tắt, Liên kết) hoặc nhiều sheet (Nodes, Categories, Sections, Edges).",
              })
            : null;

      const selectedXlsxInfo =
        mode === "xlsx" && selectedFile
          ? el("div", {
              className: "tiny",
              style: "margin-top: 6px; color: #b9d7ff;",
              text: `Đã chọn: ${selectedFile.name} (${Math.max(1, Math.round(selectedFile.size / 1024))} KB)`,
            })
          : null;

      const importChildren = [
        el("div", { className: "row space-between", style: "flex-wrap: wrap; margin-bottom: 6px;" }, [
          el("div", { className: "label", style: "margin: 0;", text: "Nhập & ghép dữ liệu vào kho hiện tại" }),
          el("div", { className: "io-template-bar" }, [
            el("button", {
              type: "button",
              className: "btn small ghost",
              text: "⬇ Mẫu CSV",
              disabled: busy,
              onClick: () => handleDownloadTemplate("csv"),
            }),
            el("button", {
              type: "button",
              className: "btn small ghost",
              text: "⬇ Mẫu Excel (.xlsx)",
              disabled: busy,
              onClick: () => handleDownloadTemplate("xlsx"),
            }),
          ]),
        ]),
        el("div", { className: "modal-tabs", style: "padding: 0 0 8px; background: transparent; border-bottom: 0;" }, [
          el("button", {
            type: "button",
            className: `btn small modal-tab${mode === "json" ? " active" : " ghost"}`,
            text: "JSON v1.0",
            disabled: busy,
            onClick: () => switchMode("json"),
          }),
          el("button", {
            type: "button",
            className: `btn small modal-tab${mode === "csv" ? " active" : " ghost"}`,
            text: "CSV",
            disabled: busy,
            onClick: () => switchMode("csv"),
          }),
          el("button", {
            type: "button",
            className: `btn small modal-tab${mode === "xlsx" ? " active" : " ghost"}`,
            text: "Excel (.xlsx)",
            disabled: busy,
            onClick: () => switchMode("xlsx"),
          }),
        ]),
        modeHint,
        el("div", { className: "io-options-grid" }, [
          el("label", { className: "field" }, [
            el("span", { text: "Chế độ ghép vào kho hiện tại" }),
            strategySelect,
          ]),
          el("label", { className: "check-card" }, [
            autoLinkCheckbox,
            el("span", { text: "Tự động quét mô tả để tạo liên kết (auto-link)" }),
          ]),
        ]),
        el("label", { className: "field", style: "margin-top: 8px;" }, [
          el("span", {
            text:
              mode === "json"
                ? "Chọn tệp .json"
                : mode === "csv"
                  ? "Chọn tệp .csv"
                  : "Chọn tệp Excel .xlsx",
          }),
          fileInput,
        ]),
        selectedXlsxInfo,
        textareaField,
        errorText ? el("div", { className: "io-error", style: "margin-top: 8px;", text: errorText }) : null,
        renderPreviewBox(),
        el("div", { className: "toolbar", style: "margin-top: 10px;" }, [
          el("button", {
            type: "button",
            className: "btn",
            text: busy ? "Đang kiểm tra…" : "👁 Xem trước (dry_run)",
            disabled: busy,
            onClick: () => runImport(repo, { dryRun: true }),
          }),
          el("button", {
            type: "button",
            className: "btn primary",
            text: busy ? "Đang nhập…" : "✓ Xác nhận nhập",
            disabled: busy || (previewData !== null && !previewData.valid),
            onClick: () => runImport(repo, { dryRun: false }),
          }),
        ]),
      ];

      bodyChildren.push(el("div", { className: "section" }, importChildren));
    }

    const card = el("div", { className: "modal-card" }, [
      el("div", { className: "modal-head" }, [
        el("div", { className: "row", style: "flex-wrap: wrap;" }, [
          el("h2", { text: editable ? "⇅ Nhập / Xuất dữ liệu" : "⬇ Xuất dữ liệu" }),
          el("span", { className: "badge", text: repo.name }),
        ]),
        el("button", {
          type: "button",
          className: "btn small ghost",
          text: "Đóng",
          onClick: () => closeDialog(dialogEl),
        }),
      ]),
      el("div", { className: "modal-body" }, bodyChildren),
    ]);

    dialogEl.append(card);
  }

  function open() {
    const repo = getActiveRepo();
    if (!repo) {
      notify("Vui lòng chọn một kho tri thức trước khi nhập / xuất dữ liệu.");
      return;
    }
    mode = "json";
    rawText = "";
    selectedFile = null;
    conflictStrategy = "merge_append";
    autoLink = false;
    previewData = null;
    errorText = "";
    busy = false;
    render();
    showDialog(dialogEl);
  }

  return { open };
}

/* =========================================================================
 * 2. 4-TAB ACCOUNT & MCP TOKEN MODAL CONTROLLER
 * ========================================================================= */
export function createAccountModalController({ dialogEl, api, toast, getState, onUserUpdated }) {
  if (!dialogEl) {
    throw new Error("createAccountModalController requires a valid dialogEl");
  }

  let activeTab = "profile";
  let busy = false;
  let errorText = "";

  // Profile form state
  let profileForm = { username: "", gender: "", bio: "", gender_public: false };

  // Change password (OTP) state
  let otpNotice = "";
  let devOtpCode = "";
  let passwordForm = { current_password: "", otp: "", new_password: "" };

  // App review state
  let reviewsSummary = { avg_rating: null, total: 0, items: [] };
  let hasMyReview = false;
  let reviewRating = 5;
  let reviewComment = "";
  let loadingReviews = false;

  // MCP token state
  let mcpList = [];
  let loadingMcp = false;
  let revealedToken = "";
  let mcpForm = {
    repository_id: "",
    client_id: "claude-desktop",
    expires_days: 30,
    approval_mode: "review",
    scopes: ["repository:read", "node:read", "graph:read"],
  };

  function notify(msg) {
    if (typeof toast === "function") toast(msg);
  }

  function isAdminUser(user) {
    return Boolean(user && (user.role === "admin" || user.role === "system_admin"));
  }

  function getCtx() {
    const st = (typeof getState === "function" ? getState() : {}) || {};
    return {
      user: st.user || null,
      myRepos: Array.isArray(st.myRepos) ? st.myRepos : [],
      activeRepo: st.snapshot?.repository || null,
    };
  }

  function syncProfileFromUser(user) {
    profileForm = {
      username: user?.username || "",
      gender: user?.gender || "",
      bio: user?.bio || "",
      gender_public: Boolean(user?.gender_public),
    };
  }

  async function loadReviewsData() {
    const { user } = getCtx();
    if (!isAdminUser(user)) return;
    loadingReviews = true;
    render();
    try {
      const data = await api("GET", "/api/v1/reviews?limit=100");
      reviewsSummary = {
        avg_rating: data?.avg_rating ?? null,
        total: Number(data?.total || 0),
        items: Array.isArray(data?.items) ? data.items : [],
      };
      const mine = user ? reviewsSummary.items.find((it) => it.user_id === user.id) : null;
      if (mine) {
        hasMyReview = true;
        reviewRating = Number(mine.rating) || 5;
        reviewComment = mine.comment || "";
      } else {
        hasMyReview = false;
      }
    } catch (err) {
      errorText = err.message || "Không thể tải đánh giá ứng dụng.";
    } finally {
      loadingReviews = false;
      render();
    }
  }

  async function loadMcpAuthorizations() {
    loadingMcp = true;
    render();
    try {
      const list = await api("GET", "/api/v1/mcp/authorizations");
      mcpList = Array.isArray(list) ? list : [];
    } catch (err) {
      errorText = err.message || "Không thể tải danh sách MCP Token.";
    } finally {
      loadingMcp = false;
      render();
    }
  }

  function switchTab(tabName) {
    const { user } = getCtx();
    const nextTab = tabName === "review" && !isAdminUser(user) ? "profile" : tabName;
    activeTab = nextTab;
    errorText = "";
    render();
    if (nextTab === "review" && isAdminUser(user)) loadReviewsData();
    if (nextTab === "mcp") loadMcpAuthorizations();
  }

  async function handleSaveProfile(e) {
    e.preventDefault();
    if (busy) return;
    const username = profileForm.username.trim();
    if (!username) {
      errorText = "Tên người dùng không được để trống.";
      render();
      return;
    }

    busy = true;
    errorText = "";
    render();
    try {
      const updated = await api("PATCH", "/api/v1/users/me", {
        username,
        gender: profileForm.gender || null,
        bio: profileForm.bio,
        gender_public: Boolean(profileForm.gender_public),
      });
      syncProfileFromUser(updated);
      if (typeof onUserUpdated === "function") onUserUpdated(updated);
      notify("Đã cập nhật hồ sơ cá nhân.");
    } catch (err) {
      errorText = err.message || "Không thể cập nhật hồ sơ.";
    } finally {
      busy = false;
      render();
    }
  }

  async function handleRequestOtp() {
    if (busy) return;
    busy = true;
    errorText = "";
    render();
    try {
      const res = await api("POST", "/api/v1/auth/change-password/request-otp", {});
      otpNotice = res?.message || "Mã OTP đã được gửi tới email của bạn.";
      devOtpCode = res?.dev_otp ? String(res.dev_otp) : "";
      if (devOtpCode) {
        passwordForm.otp = devOtpCode;
      }
      notify(devOtpCode ? `Mã OTP (DEV): ${devOtpCode}` : otpNotice);
    } catch (err) {
      errorText = err.message || "Không thể gửi mã OTP.";
    } finally {
      busy = false;
      render();
    }
  }

  async function handleChangePassword(e) {
    e.preventDefault();
    if (busy) return;
    if (!passwordForm.current_password || !passwordForm.otp.trim() || !passwordForm.new_password) {
      errorText = "Vui lòng nhập đầy đủ mật khẩu hiện tại, mã OTP và mật khẩu mới.";
      render();
      return;
    }

    busy = true;
    errorText = "";
    render();
    try {
      const res = await api("POST", "/api/v1/auth/change-password", {
        current_password: passwordForm.current_password,
        otp: passwordForm.otp.trim(),
        new_password: passwordForm.new_password,
      });
      passwordForm = { current_password: "", otp: "", new_password: "" };
      otpNotice = "";
      devOtpCode = "";
      notify(res?.message || "Đổi mật khẩu thành công.");
    } catch (err) {
      errorText = err.message || "Không thể đổi mật khẩu.";
    } finally {
      busy = false;
      render();
    }
  }

  async function handleSaveReview(e) {
    e.preventDefault();
    const { user } = getCtx();
    if (busy || !isAdminUser(user)) return;
    busy = true;
    errorText = "";
    render();
    try {
      await api("PUT", "/api/v1/reviews/me", {
        rating: Number(reviewRating),
        comment: reviewComment.trim() || null,
      });
      notify("Cảm ơn bạn đã gửi đánh giá ứng dụng!");
      await loadReviewsData();
    } catch (err) {
      errorText = err.message || "Không thể lưu đánh giá.";
    } finally {
      busy = false;
      render();
    }
  }

  async function handleDeleteReview() {
    const { user } = getCtx();
    if (busy || !hasMyReview || !isAdminUser(user)) return;
    busy = true;
    errorText = "";
    render();
    try {
      await api("DELETE", "/api/v1/reviews/me");
      hasMyReview = false;
      reviewRating = 5;
      reviewComment = "";
      notify("Đã xóa đánh giá của bạn.");
      await loadReviewsData();
    } catch (err) {
      errorText = err.message || "Không thể xóa đánh giá.";
    } finally {
      busy = false;
      render();
    }
  }

  async function handleCreateMcpToken(e) {
    e.preventDefault();
    if (busy) return;
    if (!mcpForm.repository_id) {
      errorText = "Vui lòng chọn kho tri thức (hoặc chế độ Tự động) để cấp MCP Token.";
      render();
      return;
    }
    const isAutoRepo = mcpForm.repository_id === MCP_AUTO_REPO_VALUE;
    if (!mcpForm.client_id.trim()) {
      errorText = "Vui lòng nhập tên client MCP (vd: claude-desktop).";
      render();
      return;
    }
    if (!mcpForm.scopes.length) {
      errorText = "Vui lòng chọn ít nhất một quyền (scope).";
      render();
      return;
    }

    busy = true;
    errorText = "";
    revealedToken = "";
    render();
    try {
      const expiresDays = Math.max(1, Math.min(365, parseInt(mcpForm.expires_days, 10) || 30));
      const approvalMode = mcpForm.approval_mode === "auto" ? "auto" : "review";
      const scopes = [...mcpForm.scopes];
      if (approvalMode === "auto" && !scopes.includes("graph:write")) scopes.push("graph:write");
      if (isAutoRepo && !scopes.includes("repository:write")) scopes.push("repository:write");
      const res = await api("POST", "/api/v1/mcp/authorizations", {
        repository_id: isAutoRepo ? null : mcpForm.repository_id,
        client_id: mcpForm.client_id.trim(),
        scopes,
        approval_mode: approvalMode,
        expires_days: expiresDays,
      });
      revealedToken = res?.mcp_token || "";
      notify("Đã tạo MCP Token mới. Hãy sao chép ngay vì token chỉ hiển thị một lần.");
      await loadMcpAuthorizations();
    } catch (err) {
      errorText = err.message || "Không thể tạo MCP Token.";
    } finally {
      busy = false;
      render();
    }
  }

  async function handleToggleMcpApprovalMode(item) {
    if (busy || !item?.id) return;
    const nextMode = item.approval_mode === "auto" ? "review" : "auto";
    busy = true;
    errorText = "";
    render();
    try {
      await api("PATCH", `/api/v1/mcp/authorizations/${item.id}`, {
        approval_mode: nextMode,
      });
      notify(
        nextMode === "auto"
          ? "Đã bật ⚡ Toàn quyền — MCP Token đang dùng có hiệu lực ngay lập tức, không cần sao chép lại!"
          : "Đã chuyển về 🛡 Cần duyệt (BR-17) — MCP Token đang dùng có hiệu lực ngay lập tức, không cần sao chép lại!"
      );
      await loadMcpAuthorizations();
    } catch (err) {
      errorText = err.message || "Không thể cập nhật chế độ phê duyệt của MCP Token.";
    } finally {
      busy = false;
      render();
    }
  }

  async function handleRevokeMcp(authId) {
    if (busy || !authId) return;
    busy = true;
    errorText = "";
    render();
    try {
      await api("DELETE", `/api/v1/mcp/authorizations/${authId}`);
      notify("Đã thu hồi MCP Token.");
      await loadMcpAuthorizations();
    } catch (err) {
      errorText = err.message || "Không thể thu hồi MCP Token.";
    } finally {
      busy = false;
      render();
    }
  }

  function renderProfileTab(user) {
    const usernameInput = el("input", {
      className: "input",
      type: "text",
      maxlength: "40",
      required: true,
      disabled: busy,
    });
    usernameInput.value = profileForm.username;
    usernameInput.addEventListener("input", (e) => {
      profileForm.username = e.target.value;
    });

    const genderSelect = el("select", { className: "select", disabled: busy });
    const hasCustomGender =
      profileForm.gender && !GENDER_OPTIONS.some((opt) => opt.value === profileForm.gender);
    for (const opt of GENDER_OPTIONS) {
      const o = el("option", { value: opt.value, text: opt.label });
      if (opt.value === profileForm.gender) o.selected = true;
      genderSelect.append(o);
    }
    if (hasCustomGender) {
      const customOpt = el("option", { value: profileForm.gender, text: profileForm.gender });
      customOpt.selected = true;
      genderSelect.append(customOpt);
    }
    genderSelect.addEventListener("change", (e) => {
      profileForm.gender = e.target.value;
    });

    const bioArea = el("textarea", {
      className: "textarea",
      maxlength: "500",
      placeholder: "Giới thiệu ngắn về bạn hoặc lĩnh vực tri thức đang xây dựng…",
      disabled: busy,
    });
    bioArea.value = profileForm.bio;
    bioArea.addEventListener("input", (e) => {
      profileForm.bio = e.target.value;
    });

    const genderPublicCheck = el("input", { type: "checkbox", disabled: busy });
    genderPublicCheck.checked = Boolean(profileForm.gender_public);
    genderPublicCheck.addEventListener("change", (e) => {
      profileForm.gender_public = e.target.checked;
    });

    return el("form", { className: "modal-body", onSubmit: handleSaveProfile }, [
      el("div", { className: "row space-between" }, [
        el("span", { className: "tiny", text: `Email: ${user.email || ""}` }),
        el("span", { className: "badge", text: `Vai trò: ${user.role || "user"}` }),
      ]),
      el("label", { className: "field" }, [el("span", { text: "Tên hiển thị (username)" }), usernameInput]),
      el("label", { className: "field" }, [el("span", { text: "Giới tính" }), genderSelect]),
      el("label", { className: "check-card" }, [
        genderPublicCheck,
        el("span", { text: "Hiển thị giới tính công khai" }),
      ]),
      el("label", { className: "field" }, [el("span", { text: "Giới thiệu (bio)" }), bioArea]),
      el("div", { className: "toolbar" }, [
        el("button", {
          type: "submit",
          className: "btn primary",
          text: busy ? "Đang lưu…" : "Lưu hồ sơ",
          disabled: busy,
        }),
      ]),
    ]);
  }

  function renderPasswordTab() {
    const curInput = el("input", {
      className: "input",
      type: "password",
      autocomplete: "current-password",
      required: true,
      disabled: busy,
    });
    curInput.value = passwordForm.current_password;
    curInput.addEventListener("input", (e) => {
      passwordForm.current_password = e.target.value;
    });

    const otpInput = el("input", {
      className: "input",
      type: "text",
      maxlength: "12",
      placeholder: "Nhập mã OTP 6 chữ số",
      required: true,
      disabled: busy,
    });
    otpInput.value = passwordForm.otp;
    otpInput.addEventListener("input", (e) => {
      passwordForm.otp = e.target.value;
    });

    const newInput = el("input", {
      className: "input",
      type: "password",
      autocomplete: "new-password",
      minlength: "8",
      placeholder: "Ít nhất 8 ký tự",
      required: true,
      disabled: busy,
    });
    newInput.value = passwordForm.new_password;
    newInput.addEventListener("input", (e) => {
      passwordForm.new_password = e.target.value;
    });

    return el("form", { className: "modal-body", onSubmit: handleChangePassword }, [
      el("div", { className: "row space-between", style: "flex-wrap: wrap;" }, [
        el("span", {
          className: "tiny",
          text: "Yêu cầu mã OTP xác nhận trước khi đổi mật khẩu (các phiên đăng nhập khác sẽ tự động thu hồi).",
        }),
        el("button", {
          type: "button",
          className: "btn small",
          text: busy ? "Đang gửi…" : "Gửi mã OTP",
          disabled: busy,
          onClick: handleRequestOtp,
        }),
      ]),
      otpNotice || devOtpCode
        ? el("div", {
            className: "notice",
            style: "margin: 0;",
            text: devOtpCode ? `${otpNotice} · Mã OTP (DEV): ${devOtpCode}` : otpNotice,
          })
        : null,
      el("label", { className: "field" }, [el("span", { text: "Mật khẩu hiện tại" }), curInput]),
      el("label", { className: "field" }, [el("span", { text: "Mã OTP" }), otpInput]),
      el("label", { className: "field" }, [el("span", { text: "Mật khẩu mới" }), newInput]),
      el("div", { className: "toolbar" }, [
        el("button", {
          type: "submit",
          className: "btn primary",
          text: busy ? "Đang cập nhật…" : "Đổi mật khẩu",
          disabled: busy,
        }),
      ]),
    ]);
  }

  function renderReviewTab() {
    const avgText =
      reviewsSummary.avg_rating !== null && reviewsSummary.total > 0
        ? `★ ${Number(reviewsSummary.avg_rating).toFixed(1)} / 5 (${reviewsSummary.total} đánh giá từ cộng đồng)`
        : "Chưa có đánh giá nào từ cộng đồng.";

    const starPicker = el("div", { className: "star-picker", role: "radiogroup", "aria-label": "Chọn số sao" });
    for (let s = 1; s <= 5; s += 1) {
      starPicker.append(
        el("button", {
          type: "button",
          className: `star-btn${s <= reviewRating ? " on" : ""}`,
          "aria-label": `${s} sao`,
          "aria-checked": String(s === reviewRating),
          text: "★",
          disabled: busy,
          onClick: () => {
            reviewRating = s;
            render();
          },
        })
      );
    }

    const commentArea = el("textarea", {
      className: "textarea",
      maxlength: "1000",
      placeholder: "Chia sẻ cảm nhận hoặc góp ý để cải thiện Knowledge Orbit…",
      disabled: busy,
    });
    commentArea.value = reviewComment;
    commentArea.addEventListener("input", (e) => {
      reviewComment = e.target.value;
    });

    return el("form", { className: "modal-body", onSubmit: handleSaveReview }, [
      el("div", { className: "notice", style: "margin: 0;" }, [
        el("strong", { text: loadingReviews ? "Đang tải điểm cộng đồng…" : avgText }),
      ]),
      el("div", { className: "field" }, [
        el("span", { text: `Đánh giá của bạn (${reviewRating}/5 sao)` }),
        starPicker,
      ]),
      el("label", { className: "field" }, [el("span", { text: "Nhận xét (không bắt buộc)" }), commentArea]),
      el("div", { className: "toolbar" }, [
        el("button", {
          type: "submit",
          className: "btn primary",
          text: busy ? "Đang lưu…" : hasMyReview ? "Cập nhật đánh giá" : "Gửi đánh giá",
          disabled: busy,
        }),
        hasMyReview
          ? el("button", {
              type: "button",
              className: "btn danger",
              text: "Xóa đánh giá",
              disabled: busy,
              onClick: handleDeleteReview,
            })
          : null,
      ]),
    ]);
  }

  function renderMcpTab() {
    const { myRepos, activeRepo } = getCtx();
    const repoOptions = [
      {
        id: MCP_AUTO_REPO_VALUE,
        label: "✨ Tự động theo tài khoản (Cho phép Agent tạo/chọn kho Dự án P)",
      },
    ];
    const seenIds = new Set();
    for (const r of myRepos) {
      if (r?.id && !seenIds.has(r.id)) {
        seenIds.add(r.id);
        repoOptions.push({ id: r.id, label: `${r.name} (Kho của tôi)` });
      }
    }
    if (activeRepo?.id && !seenIds.has(activeRepo.id)) {
      seenIds.add(activeRepo.id);
      repoOptions.push({
        id: activeRepo.id,
        label: `${activeRepo.name}${activeRepo.editable ? "" : " (Chỉ đọc)"}`,
      });
    }
    if (!mcpForm.repository_id || !repoOptions.some((opt) => opt.id === mcpForm.repository_id)) {
      // Prefer an existing repo when available; otherwise fall back to account-level auto mode.
      mcpForm.repository_id = (repoOptions[1] || repoOptions[0]).id;
    }

    const endpointUrl = resolveMcpEndpointUrl();
    const endpointHint = el("div", { className: "notice", style: "margin: 0;" }, [
      el("div", { className: "row space-between", style: "flex-wrap: wrap;" }, [
        el("span", { text: `MCP JSON-RPC 2.0 Endpoint: ${endpointUrl} (mặc định compact 6 tools; thêm ?profile=full cho đủ 24 tools)` }),
        el("button", {
          type: "button",
          className: "btn small ghost",
          text: "Sao chép URL",
          onClick: async () => {
            try {
              await copyToClipboard(endpointUrl);
              notify("Đã sao chép địa chỉ endpoint /mcp.");
            } catch {
              notify("Không thể sao chép tự động.");
            }
          },
        }),
      ]),
    ]);

    const tokenRevealBox = revealedToken
      ? el("div", { className: "token-reveal" }, [
          el("div", {
            className: "tiny",
            style: "margin-bottom: 6px; color: #ffe7a8;",
            text: "⚠ Token chỉ hiển thị một lần duy nhất — hãy sao chép và lưu vào cấu hình MCP Client của bạn:",
          }),
          el("div", { className: "row", style: "flex-wrap: wrap;" }, [
            el("code", {
              style: "flex: 1; min-width: 200px; word-break: break-all; font-size: 12px;",
              text: revealedToken,
            }),
            el("button", {
              type: "button",
              className: "btn primary small",
              text: "📋 Sao chép Token",
              onClick: async () => {
                try {
                  await copyToClipboard(revealedToken);
                  notify("Đã sao chép MCP Token vào bộ nhớ tạm.");
                } catch {
                  notify("Không thể sao chép tự động, vui lòng bôi đen và copy thủ công.");
                }
              },
            }),
          ]),
          el("div", { className: "agent-connect-box quick-connect" }, [
            el("div", {
              className: "quick-connect-title",
              text: "🚀 Kết nối nhanh vào Coding Agent (1-Click Copy)",
            }),
            el(
              "div",
              { className: "toolbar" },
              buildQuickConnectSnippets(endpointUrl, revealedToken).map((snip) =>
                el("button", {
                  type: "button",
                  className: "btn small",
                  text: snip.label,
                  onClick: async () => {
                    try {
                      await copyToClipboard(snip.text);
                      notify(`Đã sao chép: ${snip.label}.`);
                    } catch {
                      notify("Không thể sao chép tự động, vui lòng bôi đen và copy thủ công.");
                    }
                  },
                })
              )
            ),
          ]),
        ])
      : null;

    const quickConnectBox = null;

    const repoSelect = el("select", {
      className: "select smallInput",
      disabled: busy,
    });
    for (const opt of repoOptions) {
      const o = el("option", { value: opt.id, text: opt.label });
      if (opt.id === mcpForm.repository_id) o.selected = true;
      repoSelect.append(o);
    }
    repoSelect.addEventListener("change", (e) => {
      mcpForm.repository_id = e.target.value;
      render();
    });
    const autoRepoHint =
      mcpForm.repository_id === MCP_AUTO_REPO_VALUE
        ? el("div", {
            className: "tiny",
            style: "margin-top: 6px; color: #b9d7ff;",
            text: "Key X cấp tài khoản: tự thêm scope repository:write để Agent tạo kho Dự án qua ingest_project_blueprint (không cần có kho trước).",
          })
        : null;

    const clientInput = el("input", {
      className: "input smallInput",
      type: "text",
      maxlength: "120",
      placeholder: "vd: claude-desktop, cursor",
      required: true,
      disabled: busy,
    });
    clientInput.value = mcpForm.client_id;
    clientInput.addEventListener("input", (e) => {
      mcpForm.client_id = e.target.value;
    });

    const expiresInput = el("input", {
      className: "input smallInput",
      type: "number",
      min: "1",
      max: "365",
      disabled: busy,
    });
    expiresInput.value = String(mcpForm.expires_days);
    expiresInput.addEventListener("input", (e) => {
      mcpForm.expires_days = e.target.value;
    });

    const scopesGrid = el("div", { className: "checks-grid" });
    for (const sc of MCP_SCOPES) {
      const cb = el("input", { type: "checkbox", disabled: busy });
      cb.checked = mcpForm.scopes.includes(sc.value);
      cb.addEventListener("change", (e) => {
        if (e.target.checked) {
          if (!mcpForm.scopes.includes(sc.value)) mcpForm.scopes = [...mcpForm.scopes, sc.value];
        } else {
          mcpForm.scopes = mcpForm.scopes.filter((s) => s !== sc.value);
        }
      });
      scopesGrid.append(
        el("label", { className: "check-card", title: sc.desc }, [
          cb,
          el("span", { text: sc.label }),
        ])
      );
    }

    const approvalModeSelect = el(
      "select",
      {
        className: "select smallInput",
        disabled: busy,
        onChange: (e) => {
          mcpForm.approval_mode = e.target.value === "auto" ? "auto" : "review";
          if (mcpForm.approval_mode === "auto" && !mcpForm.scopes.includes("graph:write")) {
            mcpForm.scopes = [...mcpForm.scopes, "graph:write"];
          }
          render();
        },
      },
      MCP_APPROVAL_MODES.map((opt) => {
        const o = el("option", { value: opt.value, text: opt.label });
        if (opt.value === mcpForm.approval_mode) o.selected = true;
        return o;
      })
    );

    const createForm = el("form", { className: "section", onSubmit: handleCreateMcpToken }, [
      el("div", { className: "label", text: "Cấp MCP Token mới" }),
      el("div", { className: "grid2" }, [
        el("label", { className: "field" }, [el("span", { text: "Kho tri thức" }), repoSelect]),
        el("label", { className: "field" }, [el("span", { text: "Client ID" }), clientInput]),
      ]),
      autoRepoHint,
      el("div", { className: "grid2", style: "margin-top: 8px;" }, [
        el("label", { className: "field" }, [
          el("span", { text: "Chế độ phê duyệt" }),
          approvalModeSelect,
        ]),
        el("label", { className: "field" }, [
          el("span", { text: "Hiệu lực (1–365 ngày)" }),
          expiresInput,
        ]),
      ]),
      el("div", { className: "field", style: "margin-top: 8px;" }, [
        el("span", { text: "Phạm vi quyền (Scopes)" }),
        scopesGrid,
      ]),
      el("div", { className: "toolbar", style: "margin-top: 10px;" }, [
        el("button", {
          type: "submit",
          className: "btn primary small",
          text: busy ? "Đang tạo…" : "＋ Tạo MCP Token",
          disabled: busy,
        }),
      ]),
    ]);

    const listChildren = [el("div", { className: "label", text: `Ủy quyền hiện có (${mcpList.length})` })];
    if (loadingMcp && !mcpList.length) {
      listChildren.push(el("div", { className: "tiny", text: "Đang tải danh sách ủy quyền MCP…" }));
    } else if (!mcpList.length) {
      listChildren.push(el("div", { className: "tiny", text: "Chưa có MCP Token nào được tạo." }));
    } else {
      for (const item of mcpList) {
        const isActive = Boolean(item.active);
        const isAuto = item.approval_mode === "auto";
        const statusText = item.revoked_at
          ? "Đã thu hồi"
          : isActive
            ? "Đang hoạt động"
            : "Hết hạn";
        const scopePills = (item.scopes || []).map((s) => el("span", { className: "pill", text: s }));

        listChildren.push(
          el("div", { className: "sub-card" }, [
            el("div", { className: "row space-between", style: "flex-wrap: wrap;" }, [
              el("strong", {
                text: `${item.client_id} · ${item.repository_name || item.repository_id || "✨ Tự động (chờ Agent tạo kho)"}`,
              }),
              el("div", { className: "row", style: "gap: 6px; flex-wrap: wrap;" }, [
                el("span", {
                  className: `mode-badge ${isAuto ? "auto" : "review"}`,
                  text: isAuto ? "⚡ Toàn quyền" : "🛡 Cần duyệt",
                }),
                el("span", { className: "badge", text: statusText }),
              ]),
            ]),
            el("div", { style: "margin-top: 4px;" }, scopePills),
            el("div", { className: "row space-between", style: "margin-top: 6px; flex-wrap: wrap;" }, [
              el("span", {
                className: "tiny",
                text: `Tạo: ${formatDateTime(item.created_at)} · Hết hạn: ${formatDateTime(item.expires_at)}`,
              }),
              isActive
                ? el("div", { className: "row", style: "gap: 6px; flex-wrap: wrap;" }, [
                    el("button", {
                      type: "button",
                      className: `btn small mode-toggle-btn ${isAuto ? "review" : "auto"}`,
                      text: isAuto ? "🛡 Chuyển về phê duyệt" : "⚡ Bật toàn quyền",
                      title: "Thay đổi có hiệu lực ngay lập tức trên MCP Token đang dùng mà không cần sao chép lại",
                      disabled: busy,
                      onClick: () => handleToggleMcpApprovalMode(item),
                    }),
                    el("button", {
                      type: "button",
                      className: "btn danger small",
                      text: "Thu hồi",
                      disabled: busy,
                      onClick: () => handleRevokeMcp(item.id),
                    }),
                  ])
                : null,
            ]),
          ])
        );
      }
    }

    return el("div", { className: "modal-body" }, [
      endpointHint,
      tokenRevealBox,
      quickConnectBox,
      createForm,
      el("div", { className: "section" }, listChildren),
    ]);
  }

  function render() {
    const { user } = getCtx();
    dialogEl.replaceChildren();
    if (!user) return;

    const admin = isAdminUser(user);
    if (activeTab === "review" && !admin) {
      activeTab = "profile";
    }

    const tabsDef = [
      { id: "profile", label: "Hồ sơ" },
      { id: "password", label: "Đổi mật khẩu (OTP)" },
      ...(admin ? [{ id: "review", label: "Đánh giá app" }] : []),
      { id: "mcp", label: "MCP Token" },
    ];

    const tabsBar = el(
      "div",
      { className: "modal-tabs", role: "tablist" },
      tabsDef.map((t) =>
        el("button", {
          type: "button",
          role: "tab",
          "aria-selected": String(activeTab === t.id),
          className: `btn small modal-tab${activeTab === t.id ? " active" : " ghost"}`,
          text: t.label,
          onClick: () => switchTab(t.id),
        })
      )
    );

    let tabContent;
    if (activeTab === "password") tabContent = renderPasswordTab();
    else if (activeTab === "review" && admin) tabContent = renderReviewTab();
    else if (activeTab === "mcp") tabContent = renderMcpTab();
    else tabContent = renderProfileTab(user);

    const card = el("div", { className: "modal-card" }, [
      el("div", { className: "modal-head" }, [
        el("h2", { text: "⚙ Tài khoản & Tích hợp" }),
        el("button", {
          type: "button",
          className: "btn small ghost",
          text: "Đóng",
          onClick: () => closeDialog(dialogEl),
        }),
      ]),
      tabsBar,
      errorText ? el("div", { className: "error-text", style: "margin-top: 8px;", text: errorText }) : null,
      tabContent,
    ]);

    dialogEl.append(card);
  }

  function open(defaultTab = "profile") {
    const { user } = getCtx();
    if (!user) {
      notify("Vui lòng đăng nhập để mở cài đặt tài khoản.");
      return;
    }
    syncProfileFromUser(user);
    errorText = "";
    revealedToken = "";
    otpNotice = "";
    devOtpCode = "";
    passwordForm = { current_password: "", otp: "", new_password: "" };
    const admin = isAdminUser(user);
    const validTabs = new Set(["profile", "password", "mcp", ...(admin ? ["review"] : [])]);
    activeTab = validTabs.has(defaultTab) ? defaultTab : "profile";
    render();
    showDialog(dialogEl);

    if (activeTab === "review" && admin) loadReviewsData();
    if (activeTab === "mcp") loadMcpAuthorizations();
  }

  return { open };
}

/* =========================================================================
 * 3. LOCAL SOLO MODE SETTINGS MODAL CONTROLLER
 * ========================================================================= */
const LOCAL_LLM_PRESETS = [
  {
    id: "ollama",
    buttonLabel: "🦙 Ollama Local",
    entry: {
      key: "ollama-local",
      label: "Ollama Local",
      api_base: "http://host.docker.internal:11434/v1",
      model: "llama3.2",
      api_key: "",
      api_key_env: "",
    },
  },
  {
    id: "openrouter",
    buttonLabel: "🌐 OpenRouter",
    entry: {
      key: "openrouter-deepseek",
      label: "OpenRouter (DeepSeek)",
      api_base: "https://openrouter.ai/api/v1",
      model: "deepseek/deepseek-chat",
      api_key: "",
      api_key_env: "OPENROUTER_API_KEY",
    },
  },
  {
    id: "openai",
    buttonLabel: "🤖 OpenAI",
    entry: {
      key: "openai-gpt4o-mini",
      label: "OpenAI GPT-4o mini",
      api_base: "https://api.openai.com/v1",
      model: "gpt-4o-mini",
      api_key: "",
      api_key_env: "OPENAI_API_KEY",
    },
  },
];

function buildLocalMcpSnippets(endpointUrl, authMode, rawToken) {
  const url = endpointUrl || "http://127.0.0.1:8000/mcp";
  const needsToken = authMode === "token";
  const tokenPlaceholder =
    rawToken && rawToken !== "***" && !rawToken.includes("...")
      ? rawToken
      : "<YOUR_MCP_TOKEN>";

  const httpServerCfg = {
    serverUrl: url,
    url,
  };
  if (needsToken) {
    httpServerCfg.headers = { Authorization: `Bearer ${tokenPlaceholder}` };
  }

  const httpMcpJson = JSON.stringify(
    { mcpServers: { knn: httpServerCfg } },
    null,
    2
  );
  const stdioMcpJson = JSON.stringify(
    {
      mcpServers: {
        knn: {
          command: "knn",
          args: ["mcp"],
        },
      },
    },
    null,
    2
  );
  const claudeCli = needsToken
    ? `claude mcp add --transport http knn ${url} --header "Authorization: Bearer ${tokenPlaceholder}"`
    : `claude mcp add --transport http knn ${url}`;

  return [
    {
      key: "http-json",
      title: "Antigravity / Cursor — mcp.json (HTTP)",
      text: httpMcpJson,
    },
    {
      key: "stdio-json",
      title: "Antigravity / Cursor — mcp.json (stdio: knn mcp)",
      text: stdioMcpJson,
    },
    {
      key: "claude-cli",
      title: "Claude Code CLI",
      text: claudeCli,
    },
  ];
}

export function createAdminDockerConfigController({
  containerEl,
  api,
  toast,
  onConfigSaved,
  onUnavailable,
}) {
  if (!containerEl) {
    throw new Error("createAdminDockerConfigController requires a valid containerEl");
  }

  let activeTab = "quotas"; // "quotas" | "llm" | "mcp"
  let loading = false;
  let busy = false;
  let testingKey = null;
  let errorText = "";
  let feedbackText = "";
  let loadedOnce = false;

  let configPath = "";
  let mcpEndpoint = "http://127.0.0.1:8000/mcp";

  let limitsForm = {
    max_repositories: 0,
    max_nodes_per_repo: 0,
    max_json_body_mb: 10,
    max_import_body_mb: 50,
    auto_overwrite_max_nodes: 20,
  };

  let llmForm = {
    default_model: "ollama-local",
    timeout_seconds: 60,
    daily_quota: 0,
    models: [],
  };

  let modelDraft = {
    key: "",
    label: "",
    api_base: "",
    model: "",
    api_key: "",
    api_key_env: "",
  };
  let editingModelIdx = -1;
  let testResult = null; // { targetLabel, ok, status, latency_ms, message }

  let mcpForm = {
    auth_mode: "none",
    token: "",
    default_approval_mode: "auto",
    default_profile: "compact",
    include_structured_content: false,
  };

  function notify(msg) {
    if (typeof toast === "function") toast(msg);
  }

  function hydrateFromConfig(data) {
    if (!data || typeof data !== "object") return;
    const cfg = data.config && typeof data.config === "object" ? data.config : data;

    configPath = String(data.config_path || cfg.config_path || "");
    mcpEndpoint = String(
      data.mcp_endpoint || cfg.mcp_endpoint || "http://127.0.0.1:8000/mcp"
    );

    const lim = cfg.limits || {};
    limitsForm = {
      max_repositories: Number.isFinite(Number(lim.max_repositories)) ? Number(lim.max_repositories) : 0,
      max_nodes_per_repo: Number.isFinite(Number(lim.max_nodes_per_repo)) ? Number(lim.max_nodes_per_repo) : 0,
      max_json_body_mb: Number.isFinite(Number(lim.max_json_body_mb)) ? Number(lim.max_json_body_mb) : 10,
      max_import_body_mb: Number.isFinite(Number(lim.max_import_body_mb)) ? Number(lim.max_import_body_mb) : 50,
      auto_overwrite_max_nodes: Number.isFinite(Number(lim.auto_overwrite_max_nodes))
        ? Number(lim.auto_overwrite_max_nodes)
        : 20,
    };

    const llm = cfg.llm || {};
    const rawModels = Array.isArray(llm.models) ? llm.models : [];
    llmForm = {
      default_model: String(llm.default_model || rawModels[0]?.key || "ollama-local"),
      timeout_seconds: Number.isFinite(Number(llm.timeout_seconds)) ? Number(llm.timeout_seconds) : 60,
      daily_quota: Number.isFinite(Number(llm.daily_quota)) ? Number(llm.daily_quota) : 0,
      models: rawModels.map((m) => ({
        key: String(m.key || ""),
        label: String(m.label || m.key || ""),
        api_base: String(m.api_base || ""),
        model: String(m.model || ""),
        api_key: String(m.api_key || ""),
        api_key_env: String(m.api_key_env || ""),
      })),
    };

    const mcp = cfg.mcp || {};
    mcpForm = {
      auth_mode: mcp.auth_mode === "token" ? "token" : "none",
      token: String(mcp.token || ""),
      default_approval_mode: mcp.default_approval_mode === "review" ? "review" : "auto",
      default_profile: mcp.default_profile === "full" ? "full" : "compact",
      include_structured_content: Boolean(mcp.include_structured_content),
    };
  }

  async function loadConfig() {
    loading = true;
    errorText = "";
    render();
    try {
      const data = await api("GET", "/api/v1/local/config");
      hydrateFromConfig(data);
      loadedOnce = true;
      return true;
    } catch (err) {
      if (err && (err.status === 403 || err.status === 404)) {
        containerEl.replaceChildren();
        if (typeof onUnavailable === "function") onUnavailable(err);
        return false;
      }
      errorText = err.message || "Không thể tải cấu hình Docker.";
      return false;
    } finally {
      loading = false;
      render();
    }
  }

  async function savePatch(patch, successMessage) {
    if (busy) return;
    busy = true;
    errorText = "";
    feedbackText = "";
    render();
    try {
      const updated = await api("PATCH", "/api/v1/local/config", patch);
      hydrateFromConfig(updated);
      feedbackText = successMessage;
      notify(successMessage);
      if (typeof onConfigSaved === "function") {
        await onConfigSaved(updated);
      }
    } catch (err) {
      errorText = err.message || "Không thể lưu cấu hình Local.";
    } finally {
      busy = false;
      render();
    }
  }

  async function handleSaveLimits(e) {
    e.preventDefault();
    const toInt = (val, minVal) => Math.max(minVal, Math.floor(Number(val) || 0));
    await savePatch(
      {
        limits: {
          max_repositories: toInt(limitsForm.max_repositories, 0),
          max_nodes_per_repo: toInt(limitsForm.max_nodes_per_repo, 0),
          max_json_body_mb: toInt(limitsForm.max_json_body_mb, 1),
          max_import_body_mb: toInt(limitsForm.max_import_body_mb, 1),
          auto_overwrite_max_nodes: toInt(limitsForm.auto_overwrite_max_nodes, 0),
        },
      },
      "Đã lưu giới hạn Local — có hiệu lực ngay lập tức!"
    );
  }

  async function handleSaveLlm(e) {
    if (e) e.preventDefault();
    if (!llmForm.models.length) {
      errorText = "Cần ít nhất một model LLM trong danh sách.";
      render();
      return;
    }
    const defaultKey = llmForm.models.some((m) => m.key === llmForm.default_model)
      ? llmForm.default_model
      : llmForm.models[0].key;
    llmForm.default_model = defaultKey;

    await savePatch(
      {
        llm: {
          default_model: defaultKey,
          daily_quota: Math.max(0, Math.floor(Number(llmForm.daily_quota) || 0)),
          timeout_seconds: Math.max(5, Number(llmForm.timeout_seconds) || 60),
          models: llmForm.models.map((m) => ({
            key: m.key.trim(),
            label: (m.label || m.key).trim(),
            api_base: m.api_base.trim(),
            model: m.model.trim(),
            api_key: m.api_key,
            api_key_env: m.api_key_env.trim(),
          })),
        },
      },
      "Đã lưu cấu hình Model LLM & cập nhật danh sách Trợ lý AI!"
    );
  }

  async function handleSaveMcp(e) {
    e.preventDefault();
    const payload = {
      auth_mode: mcpForm.auth_mode === "token" ? "token" : "none",
      default_approval_mode: mcpForm.default_approval_mode === "review" ? "review" : "auto",
      default_profile: mcpForm.default_profile === "full" ? "full" : "compact",
      include_structured_content: Boolean(mcpForm.include_structured_content),
    };
    if (mcpForm.token !== undefined) {
      payload.token = mcpForm.token;
    }
    await savePatch(
      { mcp: payload },
      "Đã lưu cấu hình kết nối MCP Local!"
    );
  }

  async function runLlmTest(targetLabel, payload, keyToken) {
    if (testingKey) return;
    testingKey = keyToken;
    errorText = "";
    testResult = null;
    render();
    try {
      const res = await api("POST", "/api/v1/local/llm/test", payload);
      testResult = {
        targetLabel,
        ok: Boolean(res?.ok),
        status: res?.status ?? null,
        latency_ms: res?.latency_ms ?? null,
        message: res?.message || (res?.ok ? "Kết nối thành công." : "Kết nối thất bại."),
      };
    } catch (err) {
      testResult = {
        targetLabel,
        ok: false,
        status: err.status ?? null,
        latency_ms: null,
        message: err.message || "Không thể kiểm tra kết nối LLM.",
      };
    } finally {
      testingKey = null;
      render();
    }
  }

  function resetModelDraft() {
    modelDraft = {
      key: "",
      label: "",
      api_base: "",
      model: "",
      api_key: "",
      api_key_env: "",
    };
    editingModelIdx = -1;
  }

  function applyDraftToModels() {
    const key = modelDraft.key.trim();
    const label = (modelDraft.label || key).trim();
    const api_base = modelDraft.api_base.trim();
    const model = modelDraft.model.trim();
    if (!key || !api_base || !model) {
      errorText = "Vui lòng nhập đầy đủ Key, API Base URL và Model ID.";
      render();
      return;
    }
    const entry = {
      key,
      label,
      api_base,
      model,
      api_key: modelDraft.api_key || "",
      api_key_env: modelDraft.api_key_env.trim(),
    };
    const existingIdx = llmForm.models.findIndex((m) => m.key === key);
    if (editingModelIdx >= 0 && editingModelIdx < llmForm.models.length) {
      llmForm.models = llmForm.models.map((m, idx) => (idx === editingModelIdx ? entry : m));
    } else if (existingIdx >= 0) {
      llmForm.models = llmForm.models.map((m, idx) => (idx === existingIdx ? entry : m));
    } else {
      llmForm.models = [...llmForm.models, entry];
    }
    if (!llmForm.default_model) llmForm.default_model = entry.key;
    errorText = "";
    feedbackText = `Đã cập nhật "${entry.label}" vào danh sách — bấm "Lưu cấu hình LLM" để áp dụng.`;
    resetModelDraft();
    render();
  }

  function switchTab(nextTab) {
    activeTab = nextTab;
    errorText = "";
    feedbackText = "";
    render();
  }

  function renderNumberField(labelText, value, minVal, onChange) {
    const input = el("input", {
      type: "number",
      className: "input smallInput",
      min: String(minVal),
      step: "1",
      disabled: busy,
    });
    input.value = String(value ?? 0);
    input.addEventListener("input", (e) => {
      onChange(e.target.value);
    });
    return el("label", { className: "field" }, [el("span", { text: labelText }), input]);
  }

  function renderQuotasTab() {
    const infoChildren = [
      el("div", {
        text: "Các giới hạn dưới đây áp dụng cho triển khai Docker nội bộ và có hiệu lực ngay sau khi lưu (không cần khởi động lại container).",
      }),
    ];
    if (configPath) {
      infoChildren.push(
        el("div", {
          className: "tiny",
          style: "margin-top: 4px;",
          text: `Tệp cấu hình: ${configPath}`,
        })
      );
    }

    return el("form", { className: "modal-body", onSubmit: handleSaveLimits }, [
      el("div", { className: "notice", style: "margin: 0;" }, infoChildren),
      el("div", { className: "grid2" }, [
        renderNumberField(
          "Số kho tối đa (0 = không giới hạn)",
          limitsForm.max_repositories,
          0,
          (v) => {
            limitsForm.max_repositories = v;
          }
        ),
        renderNumberField(
          "Số Node tối đa / kho (0 = không giới hạn)",
          limitsForm.max_nodes_per_repo,
          0,
          (v) => {
            limitsForm.max_nodes_per_repo = v;
          }
        ),
      ]),
      el("div", { className: "grid2" }, [
        renderNumberField(
          "Giới hạn JSON body (MB)",
          limitsForm.max_json_body_mb,
          1,
          (v) => {
            limitsForm.max_json_body_mb = v;
          }
        ),
        renderNumberField(
          "Giới hạn Import body (MB)",
          limitsForm.max_import_body_mb,
          1,
          (v) => {
            limitsForm.max_import_body_mb = v;
          }
        ),
      ]),
      renderNumberField(
        "Số Node tối đa khi tự động ghi đè (auto_overwrite_max_nodes)",
        limitsForm.auto_overwrite_max_nodes,
        0,
        (v) => {
          limitsForm.auto_overwrite_max_nodes = v;
        }
      ),
      el("div", { className: "toolbar" }, [
        el("button", {
          type: "submit",
          className: "btn primary",
          text: busy ? "Đang lưu…" : "✓ Lưu giới hạn",
          disabled: busy,
        }),
      ]),
    ]);
  }

  function renderLlmTab() {
    const defaultSelect = el(
      "select",
      {
        className: "select smallInput",
        disabled: busy || !llmForm.models.length,
        onChange: (e) => {
          llmForm.default_model = e.target.value;
          render();
        },
      },
      llmForm.models.map((m) => {
        const opt = el("option", { value: m.key, text: `${m.label || m.key} (${m.key})` });
        if (m.key === llmForm.default_model) opt.selected = true;
        return opt;
      })
    );

    const quotaInput = el("input", {
      type: "number",
      className: "input smallInput",
      min: "0",
      step: "1",
      disabled: busy,
    });
    quotaInput.value = String(llmForm.daily_quota ?? 0);
    quotaInput.addEventListener("input", (e) => {
      llmForm.daily_quota = e.target.value;
    });

    const timeoutInput = el("input", {
      type: "number",
      className: "input smallInput",
      min: "5",
      step: "1",
      disabled: busy,
    });
    timeoutInput.value = String(llmForm.timeout_seconds ?? 60);
    timeoutInput.addEventListener("input", (e) => {
      llmForm.timeout_seconds = e.target.value;
    });

    const modelsSectionChildren = [
      el("div", { className: "row space-between", style: "margin-bottom: 6px;" }, [
        el("div", { className: "label", style: "margin: 0;", text: `Danh sách Model LLM (${llmForm.models.length})` }),
        el("span", {
          className: "tiny",
          text: Number(llmForm.daily_quota) <= 0 ? "Hạn mức: Không giới hạn" : `Hạn mức: ${llmForm.daily_quota} lượt/ngày`,
        }),
      ]),
    ];

    if (!llmForm.models.length) {
      modelsSectionChildren.push(
        el("div", { className: "tiny", text: "Chưa có model nào. Dùng preset bên dưới để thêm Ollama Local, OpenRouter hoặc OpenAI." })
      );
    } else {
      for (let i = 0; i < llmForm.models.length; i += 1) {
        const m = llmForm.models[i];
        const isDef = m.key === llmForm.default_model;
        const keyInfo = m.api_key
          ? `API Key: ${m.api_key}`
          : m.api_key_env
            ? `ENV: ${m.api_key_env}`
            : "Không cần API Key (Local)";
        const isTestingThis = testingKey === `model:${m.key}`;

        modelsSectionChildren.push(
          el("div", { className: `local-model-card${isDef ? " is-default" : ""}` }, [
            el("div", { className: "row space-between", style: "flex-wrap: wrap;" }, [
              el("div", { className: "row", style: "flex-wrap: wrap; gap: 6px;" }, [
                el("strong", { text: m.label || m.key }),
                el("span", { className: "pill", text: m.key }),
                isDef ? el("span", { className: "pill home", text: "★ Mặc định" }) : null,
              ]),
              el("div", { className: "row", style: "gap: 5px; flex-wrap: wrap;" }, [
                !isDef
                  ? el("button", {
                      type: "button",
                      className: "btn small ghost",
                      text: "Đặt mặc định",
                      disabled: busy,
                      onClick: () => {
                        llmForm.default_model = m.key;
                        render();
                      },
                    })
                  : null,
                el("button", {
                  type: "button",
                  className: "btn small",
                  text: isTestingThis ? "Đang test…" : "⚡ Test kết nối",
                  disabled: Boolean(testingKey) || busy,
                  onClick: () =>
                    runLlmTest(
                      m.label || m.key,
                      {
                        model_key: m.key,
                        key: m.key,
                        label: m.label,
                        api_base: m.api_base,
                        model: m.model,
                        api_key: m.api_key,
                        api_key_env: m.api_key_env,
                      },
                      `model:${m.key}`
                    ),
                }),
                el("button", {
                  type: "button",
                  className: "btn small ghost",
                  text: "✎ Sửa",
                  disabled: busy,
                  onClick: () => {
                    editingModelIdx = i;
                    modelDraft = { ...m };
                    render();
                  },
                }),
                el("button", {
                  type: "button",
                  className: "btn small danger",
                  text: "✕ Xóa",
                  disabled: busy || llmForm.models.length <= 1,
                  title: llmForm.models.length <= 1 ? "Cần giữ lại ít nhất 1 model" : "Xóa model này",
                  onClick: () => {
                    llmForm.models = llmForm.models.filter((_, idx) => idx !== i);
                    if (llmForm.default_model === m.key) {
                      llmForm.default_model = llmForm.models[0]?.key || "";
                    }
                    if (editingModelIdx === i) resetModelDraft();
                    render();
                  },
                }),
              ]),
            ]),
            el("div", { className: "tiny", text: `Model: ${m.model} · Base: ${m.api_base}` }),
            el("div", { className: "tiny", text: keyInfo }),
          ])
        );
      }
    }

    const testResultBox = testResult
      ? el("div", { className: `local-test-result ${testResult.ok ? "ok" : "err"}` }, [
          el("strong", {
            text: `${testResult.ok ? "✓" : "✕"} Test "${testResult.targetLabel}": ${
              testResult.ok ? "Thành công" : "Thất bại"
            }${testResult.status ? ` (HTTP ${testResult.status})` : ""}${
              testResult.latency_ms !== null && testResult.latency_ms !== undefined
                ? ` · ${Math.round(Number(testResult.latency_ms))} ms`
                : ""
            }`,
          }),
          el("div", { className: "tiny", style: "margin-top: 3px; color: inherit;", text: testResult.message }),
        ])
      : null;

    const makeTextInput = (val, placeholder, onInput, type = "text") => {
      const inp = el("input", {
        type,
        className: "input smallInput",
        placeholder,
        disabled: busy,
      });
      inp.value = val || "";
      inp.addEventListener("input", (e) => onInput(e.target.value));
      return inp;
    };

    const presetBar = el("div", { className: "local-preset-bar" }, [
      el("span", { className: "tiny", text: "Điền nhanh preset:" }),
      ...LOCAL_LLM_PRESETS.map((p) =>
        el("button", {
          type: "button",
          className: "btn small ghost",
          text: p.buttonLabel,
          disabled: busy,
          onClick: () => {
            editingModelIdx = -1;
            modelDraft = { ...p.entry };
            errorText = "";
            render();
          },
        })
      ),
    ]);

    const draftSection = el("div", { className: "section" }, [
      el("div", {
        className: "label",
        text: editingModelIdx >= 0 ? "Chỉnh sửa Model OpenAI-compatible" : "Thêm Model OpenAI-compatible mới",
      }),
      presetBar,
      el("div", { className: "grid2" }, [
        el("label", { className: "field" }, [
          el("span", { text: "Key định danh *" }),
          makeTextInput(modelDraft.key, "vd: ollama-local", (v) => {
            modelDraft.key = v;
          }),
        ]),
        el("label", { className: "field" }, [
          el("span", { text: "Tên hiển thị (Label)" }),
          makeTextInput(modelDraft.label, "vd: Ollama Local (Llama 3.2)", (v) => {
            modelDraft.label = v;
          }),
        ]),
      ]),
      el("div", { className: "grid2", style: "margin-top: 8px;" }, [
        el("label", { className: "field" }, [
          el("span", { text: "API Base URL *" }),
          makeTextInput(modelDraft.api_base, "http://host.docker.internal:11434/v1", (v) => {
            modelDraft.api_base = v;
          }),
        ]),
        el("label", { className: "field" }, [
          el("span", { text: "Model ID *" }),
          makeTextInput(modelDraft.model, "vd: llama3.2, qwen2.5:7b, gpt-4o-mini", (v) => {
            modelDraft.model = v;
          }),
        ]),
      ]),
      el("div", { className: "grid2", style: "margin-top: 8px;" }, [
        el("label", { className: "field" }, [
          el("span", { text: "API Key trực tiếp (để trống với Ollama)" }),
          makeTextInput(
            modelDraft.api_key,
            "Để trống nếu dùng Ollama hoặc giữ ***",
            (v) => {
              modelDraft.api_key = v;
            },
            "password"
          ),
        ]),
        el("label", { className: "field" }, [
          el("span", { text: "Hoặc biến môi trường (api_key_env)" }),
          makeTextInput(modelDraft.api_key_env, "vd: OPENROUTER_API_KEY", (v) => {
            modelDraft.api_key_env = v;
          }),
        ]),
      ]),
      el("div", { className: "toolbar", style: "margin-top: 10px;" }, [
        el("button", {
          type: "button",
          className: "btn small",
          text: editingModelIdx >= 0 ? "✓ Cập nhật vào danh sách" : "＋ Thêm vào danh sách",
          disabled: busy,
          onClick: applyDraftToModels,
        }),
        el("button", {
          type: "button",
          className: "btn small ghost",
          text: testingKey === "draft" ? "Đang test…" : "⚡ Test kết nối bản nháp",
          disabled: Boolean(testingKey) || busy || !modelDraft.api_base.trim(),
          onClick: () =>
            runLlmTest(
              modelDraft.label || modelDraft.key || modelDraft.model || "Model nháp",
              {
                key: modelDraft.key.trim() || "draft",
                label: modelDraft.label.trim() || modelDraft.key.trim() || "Draft",
                api_base: modelDraft.api_base.trim(),
                model: modelDraft.model.trim(),
                api_key: modelDraft.api_key,
                api_key_env: modelDraft.api_key_env.trim(),
              },
              "draft"
            ),
        }),
        editingModelIdx >= 0
          ? el("button", {
              type: "button",
              className: "btn small ghost",
              text: "Hủy sửa",
              disabled: busy,
              onClick: () => {
                resetModelDraft();
                render();
              },
            })
          : null,
      ]),
    ]);

    return el("div", { className: "modal-body" }, [
      el("div", { className: "section" }, [
        el("div", { className: "label", text: "Thiết lập chung cho LLM" }),
        el("div", { className: "grid2" }, [
          el("label", { className: "field" }, [el("span", { text: "Model mặc định" }), defaultSelect]),
          el("label", { className: "field" }, [
            el("span", { text: "Hạn mức ngày (0 = không giới hạn)" }),
            quotaInput,
          ]),
        ]),
        el("div", { style: "margin-top: 8px; max-width: 260px;" }, [
          el("label", { className: "field" }, [
            el("span", { text: "Timeout mỗi request (giây)" }),
            timeoutInput,
          ]),
        ]),
      ]),
      testResultBox,
      el("div", { className: "section", style: "display: grid; gap: 8px;" }, modelsSectionChildren),
      draftSection,
      el("div", { className: "toolbar" }, [
        el("button", {
          type: "button",
          className: "btn primary",
          text: busy ? "Đang lưu…" : "✓ Lưu cấu hình LLM",
          disabled: busy,
          onClick: handleSaveLlm,
        }),
      ]),
    ]);
  }

  function renderMcpTab() {
    const authModeSelect = el(
      "select",
      {
        className: "select smallInput",
        disabled: busy,
        onChange: (e) => {
          mcpForm.auth_mode = e.target.value === "token" ? "token" : "none";
          render();
        },
      },
      [
        (() => {
          const o = el("option", {
            value: "none",
            text: "🔓 Không yêu cầu xác thực (none — khuyên dùng cho máy cá nhân)",
          });
          if (mcpForm.auth_mode === "none") o.selected = true;
          return o;
        })(),
        (() => {
          const o = el("option", {
            value: "token",
            text: "🔐 Yêu cầu Bearer Token (token)",
          });
          if (mcpForm.auth_mode === "token") o.selected = true;
          return o;
        })(),
      ]
    );

    const approvalSelect = el(
      "select",
      {
        className: "select smallInput",
        disabled: busy,
        onChange: (e) => {
          mcpForm.default_approval_mode = e.target.value === "review" ? "review" : "auto";
          render();
        },
      },
      [
        (() => {
          const o = el("option", {
            value: "auto",
            text: "⚡ Giao toàn quyền (auto — tự động áp dụng + có hoàn tác)",
          });
          if (mcpForm.default_approval_mode === "auto") o.selected = true;
          return o;
        })(),
        (() => {
          const o = el("option", {
            value: "review",
            text: "🛡 Cần phê duyệt (review — tạo đề xuất chờ duyệt)",
          });
          if (mcpForm.default_approval_mode === "review") o.selected = true;
          return o;
        })(),
      ]
    );

    const profileSelect = el(
      "select",
      {
        className: "select smallInput",
        disabled: busy,
        onChange: (e) => {
          mcpForm.default_profile = e.target.value === "full" ? "full" : "compact";
          mcpForm.include_structured_content = mcpForm.default_profile === "full";
          render();
        },
      },
      [
        (() => {
          const o = el("option", {
            value: "compact",
            text: "⚡ Compact (6 tools, không structuredContent — tối ưu token)",
          });
          if (mcpForm.default_profile === "compact") o.selected = true;
          return o;
        })(),
        (() => {
          const o = el("option", {
            value: "full",
            text: "🧰 Full (đủ 24 tools + structuredContent JSON)",
          });
          if (mcpForm.default_profile === "full") o.selected = true;
          return o;
        })(),
      ]
    );

    const tokenInput = el("input", {
      type: "password",
      className: "input smallInput",
      placeholder: "Nhập token bí mật (hoặc giữ *** để giữ nguyên token đã lưu)",
      disabled: busy,
    });
    tokenInput.value = mcpForm.token || "";
    tokenInput.addEventListener("input", (e) => {
      mcpForm.token = e.target.value;
    });

    const snippets = buildLocalMcpSnippets(mcpEndpoint, mcpForm.auth_mode, mcpForm.token);
    const snippetCards = snippets.map((snip) =>
      el("div", { className: "quick-connect-item" }, [
        el("div", { className: "row space-between", style: "flex-wrap: wrap;" }, [
          el("strong", { className: "tiny", style: "color: #dce9ff;", text: snip.title }),
          el("button", {
            type: "button",
            className: "btn small",
            text: "📋 Sao chép",
            onClick: async () => {
              try {
                await copyToClipboard(snip.text);
                notify(`Đã sao chép: ${snip.title}`);
              } catch {
                notify("Không thể sao chép tự động.");
              }
            },
          }),
        ]),
        el("pre", { className: "quick-connect-code", text: snip.text }),
      ])
    );

    return el("div", { className: "modal-body" }, [
      el("form", { className: "section", style: "display: grid; gap: 10px;", onSubmit: handleSaveMcp }, [
        el("div", { className: "label", style: "margin: 0;", text: "Cấu hình MCP Server Local" }),
        el("div", { className: "grid2" }, [
          el("label", { className: "field" }, [
            el("span", { text: "Chế độ xác thực (mcp.auth_mode)" }),
            authModeSelect,
          ]),
          el("label", { className: "field" }, [
            el("span", { text: "Chế độ phê duyệt mặc định" }),
            approvalSelect,
          ]),
        ]),
        el("label", { className: "field" }, [
          el("span", { text: "Hồ sơ công cụ MCP mặc định (mcp.default_profile)" }),
          profileSelect,
        ]),
        mcpForm.auth_mode === "token"
          ? el("label", { className: "field" }, [
              el("span", { text: "MCP Token (mcp.token)" }),
              tokenInput,
            ])
          : null,
        el("div", { className: "toolbar" }, [
          el("button", {
            type: "submit",
            className: "btn primary",
            text: busy ? "Đang lưu…" : "✓ Lưu cấu hình MCP",
            disabled: busy,
          }),
        ]),
      ]),
      el("div", { className: "quick-connect" }, [
        el("div", { className: "quick-connect-title", text: "🚀 Kết nối nhanh Coding Agent (1-Click Copy)" }),
        ...snippetCards,
      ]),
    ]);
  }

  function render() {
    containerEl.replaceChildren();

    const tabsDef = [
      { id: "quotas", label: "Giới hạn (Quotas)" },
      { id: "llm", label: "Model LLM" },
      { id: "mcp", label: "Kết nối MCP" },
    ];

    const tabsBar = el(
      "div",
      { className: "modal-tabs admin-docker-subtabs", role: "tablist", "aria-label": "Cấu hình Docker (Quản trị)" },
      tabsDef.map((t) =>
        el("button", {
          type: "button",
          role: "tab",
          "aria-selected": String(activeTab === t.id),
          className: `btn small modal-tab${activeTab === t.id ? " active" : " ghost"}`,
          text: t.label,
          onClick: () => switchTab(t.id),
        })
      )
    );

    let tabContent;
    if (loading && !loadedOnce) {
      tabContent = el("div", { className: "admin-docker-body" }, [
        el("div", { className: "tiny", text: "Đang tải cấu hình Docker…" }),
      ]);
    } else if (activeTab === "llm") {
      tabContent = renderLlmTab();
    } else if (activeTab === "mcp") {
      tabContent = renderMcpTab();
    } else {
      tabContent = renderQuotasTab();
    }

    const panel = el("div", { className: "admin-docker-panel" }, [
      el("div", { className: "row space-between", style: "flex-wrap: wrap; gap: 8px; margin-bottom: 10px;" }, [
        el("div", {}, [
          el("div", { className: "label", style: "margin: 0;", text: "⚙ Cấu hình Docker (Chỉ dành cho Quản trị viên)" }),
          el("div", {
            className: "tiny",
            text: "Thiết lập giới hạn hệ thống, Model LLM (Ollama / OpenRouter / OpenAI) và MCP Server cho triển khai Docker nội bộ.",
          }),
        ]),
        el("button", {
          type: "button",
          className: "btn small",
          text: loading ? "Đang tải…" : "↻ Tải lại cấu hình",
          disabled: loading || busy,
          onClick: () => loadConfig(),
        }),
      ]),
      tabsBar,
      errorText ? el("div", { className: "error-text", style: "margin: 8px 0 0;", text: errorText }) : null,
      feedbackText ? el("div", { className: "local-feedback", style: "margin: 8px 0 0;", text: feedbackText }) : null,
      tabContent,
    ]);

    containerEl.append(panel);
  }

  function mount(defaultTab = null) {
    const validTabs = new Set(["quotas", "llm", "mcp"]);
    if (defaultTab && validTabs.has(defaultTab)) {
      activeTab = defaultTab;
    }
    errorText = "";
    feedbackText = "";
    testResult = null;
    resetModelDraft();
    render();
    return loadConfig();
  }

  function reset() {
    loadedOnce = false;
    activeTab = "quotas";
    errorText = "";
    feedbackText = "";
    testResult = null;
    resetModelDraft();
    containerEl.replaceChildren();
  }

  return { mount, loadConfig, reset };
}
