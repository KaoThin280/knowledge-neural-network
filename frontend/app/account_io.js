/* Import/Export JSON/CSV modal and 4-tab Account / MCP Token modal controllers. */

const MCP_SCOPES = [
  { value: "repository:read", label: "repository:read", desc: "Đọc thông tin kho" },
  { value: "node:read", label: "node:read", desc: "Tìm & đọc chi tiết Node" },
  { value: "graph:read", label: "graph:read", desc: "Đọc ngữ cảnh & láng giềng" },
  { value: "proposal:create", label: "proposal:create", desc: "Tạo đề xuất thay đổi (BR-17)" },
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

  let mode = "json"; // "json" | "csv"
  let rawText = "";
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
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${sanitizeFilename(repo.name)}.json`;
      document.body.append(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      notify(`Đã xuất dữ liệu kho "${repo.name}" thành tệp JSON.`);
    } catch (err) {
      errorText = err.message || "Không thể xuất dữ liệu JSON.";
      notify(errorText);
    } finally {
      busy = false;
      render();
    }
  }

  async function runImport(repo, { dryRun }) {
    if (!repo || !repo.editable || busy) return;
    const trimmed = rawText.trim();
    if (!trimmed) {
      errorText = mode === "json" ? "Vui lòng chọn tệp hoặc dán nội dung JSON v1.0." : "Vui lòng chọn tệp hoặc dán nội dung CSV.";
      render();
      return;
    }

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
      requestPath = `/api/v1/repositories/${repo.id}/import?dry_run=${dryRun ? "true" : "false"}`;
      requestBody = parsed;
    } else {
      requestPath = `/api/v1/repositories/${repo.id}/import/csv?dry_run=${dryRun ? "true" : "false"}`;
      requestBody = { csv: rawText, dry_run: dryRun };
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
        notify(
          `Đã nhập thành công ${result?.imported_nodes ?? 0} Node, ${result?.imported_edges ?? 0} liên kết, ${result?.imported_categories ?? 0} phân loại.`
        );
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

    const children = [
      el("div", { className: "row space-between" }, [
        el("strong", {
          text: valid ? "✓ Dữ liệu hợp lệ — sẵn sàng nhập" : "✕ Dữ liệu có lỗi cần sửa",
        }),
        el("span", {
          className: "badge",
          text: `${previewData.node_count ?? 0} Node · ${previewData.edge_count ?? 0} liên kết · ${previewData.category_count ?? 0} phân loại`,
        }),
      ]),
    ];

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
      bodyChildren.push(
        el("div", {
          className: "notice",
          style: "margin: 0;",
          text: "Kho này đang ở chế độ chỉ đọc. Sao chép kho hoặc mở kho cá nhân để nhập dữ liệu JSON / CSV.",
        })
      );
    } else {
      const fileInput = el("input", {
        type: "file",
        className: "input smallInput",
        accept: mode === "json" ? ".json,application/json" : ".csv,text/csv",
        disabled: busy,
        onChange: async (e) => {
          const file = e.target.files?.[0];
          if (!file) return;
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

      const textarea = el("textarea", {
        className: "textarea",
        rows: "7",
        placeholder:
          mode === "json"
            ? 'Dán nội dung JSON v1.0 ({"schema_version":"1.0","nodes":[...]})…'
            : "name,other_names,categories,brief,description\nNode A,Alias 1;Alias 2,Chủ đề 1,Tóm tắt ngắn,Mô tả chi tiết",
        disabled: busy,
      });
      textarea.value = rawText;
      textarea.addEventListener("input", (e) => {
        rawText = e.target.value;
        previewData = null;
        errorText = "";
      });

      const importChildren = [
        el("div", { className: "label", text: "Nhập dữ liệu vào kho hiện tại" }),
        el("div", { className: "modal-tabs", style: "padding: 0 0 8px;" }, [
          el("button", {
            type: "button",
            className: `btn small modal-tab${mode === "json" ? " active" : " ghost"}`,
            text: "JSON v1.0",
            disabled: busy,
            onClick: () => {
              if (mode === "json") return;
              mode = "json";
              previewData = null;
              errorText = "";
              render();
            },
          }),
          el("button", {
            type: "button",
            className: `btn small modal-tab${mode === "csv" ? " active" : " ghost"}`,
            text: "CSV",
            disabled: busy,
            onClick: () => {
              if (mode === "csv") return;
              mode = "csv";
              previewData = null;
              errorText = "";
              render();
            },
          }),
        ]),
        mode === "csv"
          ? el("div", {
              className: "tiny",
              style: "margin-bottom: 8px;",
              text: "CSV UTF-8 hỗ trợ các cột: name (bắt buộc), other_names (;), categories (;), brief, description.",
            })
          : null,
        el("label", { className: "field" }, [
          el("span", { text: mode === "json" ? "Chọn tệp .json" : "Chọn tệp .csv" }),
          fileInput,
        ]),
        el("label", { className: "field", style: "margin-top: 8px;" }, [
          el("span", { text: "Hoặc dán nội dung trực tiếp" }),
          textarea,
        ]),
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
          el("h2", { text: "⇅ Nhập / Xuất dữ liệu" }),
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
    scopes: ["repository:read", "node:read", "graph:read"],
  };

  function notify(msg) {
    if (typeof toast === "function") toast(msg);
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
    activeTab = tabName;
    errorText = "";
    render();
    if (tabName === "review") loadReviewsData();
    if (tabName === "mcp") loadMcpAuthorizations();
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
    if (busy) return;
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
    if (busy || !hasMyReview) return;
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
      errorText = "Vui lòng chọn kho tri thức để cấp MCP Token.";
      render();
      return;
    }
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
      const res = await api("POST", "/api/v1/mcp/authorizations", {
        repository_id: mcpForm.repository_id,
        client_id: mcpForm.client_id.trim(),
        scopes: mcpForm.scopes,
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
    const repoOptions = [];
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
    if (!mcpForm.repository_id && repoOptions.length) {
      mcpForm.repository_id = repoOptions[0].id;
    }

    const endpointUrl = resolveMcpEndpointUrl();
    const endpointHint = el("div", { className: "notice", style: "margin: 0;" }, [
      el("div", { className: "row space-between", style: "flex-wrap: wrap;" }, [
        el("span", { text: `MCP JSON-RPC 2.0 Endpoint: ${endpointUrl}` }),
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
        ])
      : null;

    const repoSelect = el("select", {
      className: "select smallInput",
      disabled: busy || !repoOptions.length,
    });
    if (!repoOptions.length) {
      repoSelect.append(el("option", { value: "", text: "Chưa có kho tri thức khả dụng" }));
    } else {
      for (const opt of repoOptions) {
        const o = el("option", { value: opt.id, text: opt.label });
        if (opt.id === mcpForm.repository_id) o.selected = true;
        repoSelect.append(o);
      }
    }
    repoSelect.addEventListener("change", (e) => {
      mcpForm.repository_id = e.target.value;
    });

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

    const createForm = el("form", { className: "section", onSubmit: handleCreateMcpToken }, [
      el("div", { className: "label", text: "Cấp MCP Token mới" }),
      el("div", { className: "grid2" }, [
        el("label", { className: "field" }, [el("span", { text: "Kho tri thức" }), repoSelect]),
        el("label", { className: "field" }, [el("span", { text: "Client ID" }), clientInput]),
      ]),
      el("label", { className: "field", style: "margin-top: 8px; max-width: 180px;" }, [
        el("span", { text: "Hiệu lực (1–365 ngày)" }),
        expiresInput,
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
          disabled: busy || !repoOptions.length,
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
        const statusText = item.revoked_at
          ? "Đã thu hồi"
          : isActive
            ? "Đang hoạt động"
            : "Hết hạn";
        const scopePills = (item.scopes || []).map((s) => el("span", { className: "pill", text: s }));

        listChildren.push(
          el("div", { className: "sub-card" }, [
            el("div", { className: "row space-between", style: "flex-wrap: wrap;" }, [
              el("strong", { text: `${item.client_id} · ${item.repository_name || item.repository_id}` }),
              el("span", { className: "badge", text: statusText }),
            ]),
            el("div", { style: "margin-top: 4px;" }, scopePills),
            el("div", { className: "row space-between", style: "margin-top: 6px; flex-wrap: wrap;" }, [
              el("span", {
                className: "tiny",
                text: `Tạo: ${formatDateTime(item.created_at)} · Hết hạn: ${formatDateTime(item.expires_at)}`,
              }),
              isActive
                ? el("button", {
                    type: "button",
                    className: "btn danger small",
                    text: "Thu hồi",
                    disabled: busy,
                    onClick: () => handleRevokeMcp(item.id),
                  })
                : null,
            ]),
          ])
        );
      }
    }

    return el("div", { className: "modal-body" }, [
      endpointHint,
      tokenRevealBox,
      createForm,
      el("div", { className: "section" }, listChildren),
    ]);
  }

  function render() {
    const { user } = getCtx();
    dialogEl.replaceChildren();
    if (!user) return;

    const tabsDef = [
      { id: "profile", label: "Hồ sơ" },
      { id: "password", label: "Đổi mật khẩu (OTP)" },
      { id: "review", label: "Đánh giá app" },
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
    else if (activeTab === "review") tabContent = renderReviewTab();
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
    const validTabs = new Set(["profile", "password", "review", "mcp"]);
    activeTab = validTabs.has(defaultTab) ? defaultTab : "profile";
    render();
    showDialog(dialogEl);

    if (activeTab === "review") loadReviewsData();
    if (activeTab === "mcp") loadMcpAuthorizations();
  }

  return { open };
}
