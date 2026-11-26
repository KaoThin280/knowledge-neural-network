/* Local Workbench client for exercising Repository and Node CRUD against PostgreSQL. */
(() => {
  "use strict";

  const NODE_QUOTA = 50;
  const $ = (id) => document.getElementById(id);

  const state = {
    repos: [],
    activeRepoId: null,
    activeRepo: null,
    activeNodeId: null,
    query: "",
    submitHandler: null,
  };

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "className") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2).toLowerCase(), value);
      else if (value === true) node.setAttribute(key, "");
      else node.setAttribute(key, String(value));
    }
    for (const child of children) {
      if (child !== null && child !== undefined) node.append(child);
    }
    return node;
  }

  function showNotice(message) {
    $("notice").textContent = message || "";
  }

  async function api(method, path, body) {
    const options = {
      method,
      headers: { Accept: "application/json" },
    };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(path, options);
    const raw = await response.text();
    const data = raw ? JSON.parse(raw) : null;
    if (!response.ok) {
      const err = new Error(data?.error || `Lỗi HTTP ${response.status}`);
      err.status = response.status;
      throw err;
    }
    return data;
  }

  function parseCsvList(text) {
    return String(text || "")
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
  }

  function currentNode() {
    if (!state.activeRepo) return null;
    return state.activeRepo.nodes.find((item) => item.id === state.activeNodeId) || null;
  }

  function repoCategories() {
    if (!state.activeRepo) return [];
    const set = new Set();
    for (const node of state.activeRepo.nodes) {
      for (const cat of node.categories || []) set.add(cat);
    }
    return [...set].sort((a, b) => a.localeCompare(b, "vi"));
  }

  async function refreshAll(preferRepoId, preferNodeId) {
    state.repos = await api("GET", "/api/repos");
    const targetRepoId =
      preferRepoId && state.repos.some((r) => r.id === preferRepoId)
        ? preferRepoId
        : state.activeRepoId && state.repos.some((r) => r.id === state.activeRepoId)
          ? state.activeRepoId
          : state.repos[0]?.id || null;

    state.activeRepoId = targetRepoId;
    renderRepoList();

    if (!targetRepoId) {
      state.activeRepo = null;
      state.activeNodeId = null;
      $("empty-workspace").hidden = false;
      $("selected-repo").hidden = true;
      return;
    }

    state.activeRepo = await api("GET", `/api/repos/${targetRepoId}`);
    const nodes = state.activeRepo.nodes || [];
    if (preferNodeId && nodes.some((n) => n.id === preferNodeId)) {
      state.activeNodeId = preferNodeId;
    } else if (state.activeNodeId && nodes.some((n) => n.id === state.activeNodeId)) {
      // Keep current selection if it still exists.
    } else if (state.activeRepo.home_node_id && nodes.some((n) => n.id === state.activeRepo.home_node_id)) {
      state.activeNodeId = state.activeRepo.home_node_id;
    } else {
      state.activeNodeId = nodes[0]?.id || null;
    }

    $("empty-workspace").hidden = true;
    $("selected-repo").hidden = false;
    renderWorkspace();
  }

  function renderRepoList() {
    const nav = $("repos");
    nav.replaceChildren();
    const hasEditable = state.repos.some((repo) => repo.editable);
    $("add-repo").disabled = hasEditable;
    $("add-repo").title = hasEditable ? "Tài khoản thử chỉ sở hữu tối đa 1 kho (BR-01)" : "Tạo kho mới";

    if (!state.repos.length) {
      nav.append(el("p", { className: "muted", text: "Chưa có kho nào." }));
      return;
    }

    for (const repo of state.repos) {
      const symbol = repo.is_sample ? "◈" : repo.visibility === "public" ? "◎" : "●";
      const btn = el(
        "button",
        {
          type: "button",
          className: "repo-link",
          "aria-current": repo.id === state.activeRepoId ? "true" : "false",
          onClick: () => selectRepo(repo.id),
        },
        [
          el("span", { className: "repo-symbol", text: symbol }),
          el("span", { text: `${repo.name} (${repo.node_count})` }),
        ]
      );
      nav.append(btn);
    }
  }

  async function selectRepo(repoId) {
    try {
      showNotice("");
      state.query = "";
      $("query").value = "";
      state.activeRepoId = repoId;
      state.activeNodeId = null;
      await refreshAll(repoId, null);
    } catch (err) {
      showNotice(err.message);
    }
  }

  function renderWorkspace() {
    const repo = state.activeRepo;
    if (!repo) return;
    const modeLabel = repo.is_sample
      ? `KHO MẪU · ${repo.visibility.toUpperCase()} · CHỈ ĐỌC`
      : `${repo.visibility.toUpperCase()} · PHIÊN BẢN v${repo.version}`;
    $("repo-visibility").textContent = modeLabel;
    $("repo-name").textContent = repo.name;
    $("repo-description").textContent = repo.description || "Chưa có mô tả cho kho này.";
    $("repo-actions").hidden = !repo.editable;
    $("add-node").hidden = !repo.editable;
    $("add-node").disabled = !repo.editable || repo.nodes.length >= NODE_QUOTA;
    $("total").textContent = `(${repo.nodes.length}/${NODE_QUOTA})`;
    renderNodeList();
    renderNodeDetail();
  }

  function renderNodeList() {
    const repo = state.activeRepo;
    const container = $("nodes");
    container.replaceChildren();
    if (!repo) return;

    const q = state.query.trim().toLocaleLowerCase("vi");
    const filtered = repo.nodes.filter((node) => {
      if (!q) return true;
      return (
        node.name.toLocaleLowerCase("vi").includes(q) ||
        (node.brief || "").toLocaleLowerCase("vi").includes(q) ||
        (node.aliases || []).some((a) => a.toLocaleLowerCase("vi").includes(q)) ||
        (node.categories || []).some((c) => c.toLocaleLowerCase("vi").includes(q))
      );
    });

    if (!filtered.length) {
      container.append(el("p", { className: "muted", text: repo.nodes.length ? "Không tìm thấy Node khớp." : "Kho chưa có Node nào." }));
      return;
    }

    for (const node of filtered) {
      const isHome = node.id === repo.home_node_id;
      const prefix = isHome ? "★ " : "";
      const btn = el(
        "button",
        {
          type: "button",
          className: "node-link",
          "aria-current": node.id === state.activeNodeId ? "true" : "false",
          onClick: () => {
            state.activeNodeId = node.id;
            renderNodeList();
            renderNodeDetail();
          },
        },
        [
          el("span", { text: `${prefix}${node.name}` }),
          el("span", { text: `${node.neighbors.length} lk` }),
        ]
      );
      container.append(btn);
    }
  }

  function renderNodeDetail() {
    const panel = $("detail");
    panel.replaceChildren();
    const repo = state.activeRepo;
    const node = currentNode();
    if (!repo || !node) {
      panel.append(el("p", { className: "muted", text: "Chọn một Node để xem chi tiết hoặc tạo Node mới." }));
      return;
    }

    const isHome = node.id === repo.home_node_id;
    const nodeById = new Map(repo.nodes.map((item) => [item.id, item]));

    const headerActions = el("div", { className: "actions" });
    if (repo.editable) {
      if (!isHome) {
        headerActions.append(el("button", { type: "button", text: "★ Đặt làm tâm", onClick: () => setHomeNode(node) }));
      }
      headerActions.append(
        el("button", { type: "button", text: "Sửa Node", onClick: () => openNodeDialog(node) }),
        el("button", { type: "button", text: "Quét Auto-link", onClick: () => runAutoLink(node) }),
        el("button", { type: "button", text: "Hủy lk Node này", onClick: () => unlinkCurrentNode(node) }),
        el("button", { type: "button", className: "danger", text: "Xóa Node", onClick: () => openDeleteNodeDialog(node) })
      );
    }

    panel.append(
      el("div", { className: "section-head" }, [
        el("div", {}, [
          el("div", { className: "eyebrow", text: `NODE v${node.version}` }),
          el("h2", { text: node.name }),
        ]),
        headerActions,
      ])
    );

    const tagRow = el("div", { className: "tags" });
    if (isHome) tagRow.append(el("span", { className: "tag home", text: "★ Home Node" }));
    for (const cat of node.categories || []) {
      tagRow.append(el("span", { className: "tag", text: cat }));
    }
    for (const alias of node.aliases || []) {
      tagRow.append(el("span", { className: "tag alias", text: `AKA: ${alias}` }));
    }
    if (tagRow.childElementCount) panel.append(tagRow);

    panel.append(
      el("section", {}, [
        el("h3", { text: "Tóm tắt (Brief)" }),
        el("p", { className: node.brief ? "" : "muted", text: node.brief || "Chưa có tóm tắt." }),
      ]),
      el("section", {}, [
        el("h3", { text: "Nội dung chính (Description)" }),
        el("div", { className: node.description ? "body" : "body muted", text: node.description || "Chưa có nội dung chính." }),
      ])
    );

    if (node.sections && node.sections.length) {
      const secWrap = el("section", {}, [el("h3", { text: `Nội dung phụ (${node.sections.length})` })]);
      for (const sec of node.sections) {
        secWrap.append(
          el("div", { className: "sub-block" }, [
            sec.title ? el("h4", { text: sec.title }) : null,
            el("p", { text: sec.content || "" }),
          ])
        );
      }
      panel.append(secWrap);
    }

    const neighborSection = el("section", {}, [
      el("h3", { text: `Liên kết trực tiếp (${node.neighbors.length})` }),
    ]);
    const neighborList = el("div", { className: "tags" });
    if (!node.neighbors.length) {
      neighborSection.append(el("p", { className: "muted", text: "Node hiện chưa có liên kết nào." }));
    } else {
      for (const nbId of node.neighbors) {
        const nb = nodeById.get(nbId);
        if (!nb) continue;
        neighborList.append(
          el("button", {
            type: "button",
            className: "neighbor",
            text: nb.name,
            onClick: () => {
              state.activeNodeId = nb.id;
              renderNodeList();
              renderNodeDetail();
            },
          })
        );
      }
      neighborSection.append(neighborList);
    }
    panel.append(neighborSection);
  }

  function openDialog(title, saveLabel, buildFields, onSubmit) {
    $("form-title").textContent = title;
    $("save").textContent = saveLabel;
    $("form-error").textContent = "";
    const fields = $("fields");
    fields.replaceChildren();
    buildFields(fields);
    state.submitHandler = onSubmit;
    $("editor").showModal();
  }

  function closeDialog() {
    $("editor").close();
    state.submitHandler = null;
  }

  function labeledInput(labelText, inputEl) {
    return el("label", { className: "field" }, [el("span", { text: labelText }), inputEl]);
  }

  function openRepoDialog(existing) {
    let nameInput, descInput, visSelect, homeSelect;
    openDialog(
      existing ? "Chỉnh sửa kho tri thức" : "Tạo kho tri thức mới",
      existing ? "Lưu kho" : "Tạo kho",
      (box) => {
        nameInput = el("input", { required: true, value: existing?.name || "", placeholder: "VD: Machine Learning Notes" });
        descInput = el("textarea", { placeholder: "Mô tả ngắn về kho tri thức..." });
        descInput.value = existing?.description || "";
        visSelect = el("select", {}, [
          el("option", { value: "private", text: "Private (Riêng tư)" }),
          el("option", { value: "public", text: "Public (Công khai)" }),
        ]);
        visSelect.value = existing?.visibility || "private";
        box.append(
          labeledInput("Tên kho *", nameInput),
          labeledInput("Mô tả", descInput),
          labeledInput("Chế độ hiển thị", visSelect)
        );
        if (existing && state.activeRepo?.nodes?.length) {
          homeSelect = el("select", {}, [
            el("option", { value: "", text: "(Không chọn Home Node)" }),
            ...state.activeRepo.nodes.map((n) => el("option", { value: n.id, text: n.name })),
          ]);
          homeSelect.value = existing.home_node_id || "";
          box.append(labeledInput("Home Node mặc định", homeSelect));
        }
      },
      async () => {
        const body = {
          name: nameInput.value.trim(),
          description: descInput.value,
          visibility: visSelect.value,
        };
        if (existing) {
          body.version = existing.version;
          if (homeSelect) body.home_node_id = homeSelect.value || null;
          const updated = await api("PUT", `/api/repos/${existing.id}`, body);
          closeDialog();
          await refreshAll(updated.id, state.activeNodeId);
          showNotice(`Đã cập nhật kho "${updated.name}".`);
        } else {
          const created = await api("POST", "/api/repos", body);
          closeDialog();
          await refreshAll(created.id, null);
          showNotice(`Đã tạo kho "${created.name}".`);
        }
      }
    );
  }

  function openNodeDialog(existing) {
    const repo = state.activeRepo;
    if (!repo) return;
    let nameInput, aliasesInput, categoriesInput, briefInput, descInput, autoLinkCheck;
    const sectionItems = (existing?.sections || []).map((s) => ({ title: s.title || "", content: s.content || "" }));
    const selectedNeighbors = new Set(existing?.neighbors || []);

    openDialog(
      existing ? `Chỉnh sửa Node: ${existing.name}` : "Tạo Node mới",
      existing ? "Lưu thay đổi" : "Tạo Node",
      (box) => {
        nameInput = el("input", { required: true, value: existing?.name || "", placeholder: "VD: PostgreSQL" });
        aliasesInput = el("input", {
          value: (existing?.aliases || []).join(", "),
          placeholder: "VD: Postgres, PG (ngăn cách bằng dấu phẩy)",
        });
        categoriesInput = el("input", {
          value: (existing?.categories || []).join(", "),
          placeholder: "VD: Database, Backend (nhiều phân loại cách nhau bởi dấu phẩy)",
        });
        briefInput = el("textarea", { placeholder: "Tóm tắt ngắn gọn..." });
        briefInput.value = existing?.brief || "";
        descInput = el("textarea", { placeholder: "Nội dung chính (Markdown)..." });
        descInput.value = existing?.description || "";
        descInput.rows = 5;

        const sectionsWrap = el("div");
        function renderSectionInputs() {
          sectionsWrap.replaceChildren();
          sectionItems.forEach((sec, idx) => {
            const titleIn = el("input", { value: sec.title, placeholder: "Tiêu đề phần phụ..." });
            const contentIn = el("textarea", { placeholder: "Nội dung phần phụ..." });
            contentIn.value = sec.content;
            titleIn.addEventListener("input", () => { sec.title = titleIn.value; });
            contentIn.addEventListener("input", () => { sec.content = contentIn.value; });
            sectionsWrap.append(
              el("div", { className: "section-row" }, [
                el("div", { className: "section-row-head" }, [
                  el("small", { text: `Phần phụ #${idx + 1}` }),
                  el("button", {
                    type: "button",
                    className: "danger",
                    text: "Xóa phần",
                    onClick: () => {
                      sectionItems.splice(idx, 1);
                      renderSectionInputs();
                    },
                  }),
                ]),
                titleIn,
                contentIn,
              ])
            );
          });
        }
        renderSectionInputs();

        const sectionsFieldset = el("fieldset", {}, [
          el("legend", { text: "Nội dung phụ (tùy chọn)" }),
          el("button", {
            type: "button",
            text: "+ Thêm phần phụ",
            onClick: () => {
              sectionItems.push({ title: "", content: "" });
              renderSectionInputs();
            },
          }),
          sectionsWrap,
        ]);

        const otherNodes = repo.nodes.filter((n) => n.id !== existing?.id);
        const nbFilter = el("input", { type: "search", placeholder: "Lọc Node để liên kết..." });
        const checksBox = el("div", { className: "checks" });
        function renderNeighborChecks() {
          checksBox.replaceChildren();
          const q = nbFilter.value.trim().toLocaleLowerCase("vi");
          const list = otherNodes.filter((n) => !q || n.name.toLocaleLowerCase("vi").includes(q));
          if (!list.length) {
            checksBox.append(el("small", { className: "muted", text: "Không có Node khác để liên kết." }));
            return;
          }
          for (const other of list) {
            const cb = el("input", { type: "checkbox" });
            cb.checked = selectedNeighbors.has(other.id);
            cb.addEventListener("change", () => {
              if (cb.checked) selectedNeighbors.add(other.id);
              else selectedNeighbors.delete(other.id);
            });
            checksBox.append(el("label", {}, [cb, el("span", { text: other.name })]));
          }
        }
        nbFilter.addEventListener("input", renderNeighborChecks);
        renderNeighborChecks();

        const neighborsFieldset = el("fieldset", {}, [
          el("legend", { text: "Liên kết thủ công (vô hướng)" }),
          nbFilter,
          checksBox,
        ]);

        autoLinkCheck = el("input", { type: "checkbox" });
        autoLinkCheck.checked = true;
        const autoLinkLabel = el("label", { className: "check-inline" }, [
          autoLinkCheck,
          el("span", { text: "Tự động quét tên/alias trong Description chính để bổ sung liên kết (không xóa liên kết thủ công)" }),
        ]);

        box.append(
          labeledInput("Tên Node *", nameInput),
          labeledInput("Tên gọi khác / Aliases", aliasesInput),
          labeledInput("Phân loại (Categories)", categoriesInput),
          labeledInput("Tóm tắt (Brief)", briefInput),
          labeledInput("Nội dung chính (Description)", descInput),
          sectionsFieldset,
          neighborsFieldset,
          autoLinkLabel
        );
      },
      async () => {
        const body = {
          name: nameInput.value.trim(),
          aliases: parseCsvList(aliasesInput.value),
          categories: parseCsvList(categoriesInput.value),
          brief: briefInput.value,
          description: descInput.value,
          sections: sectionItems,
          neighbors: [...selectedNeighbors],
          auto_link: autoLinkCheck.checked,
        };
        let saved;
        if (existing) {
          body.version = existing.version;
          saved = await api("PUT", `/api/repos/${repo.id}/nodes/${existing.id}`, body);
        } else {
          saved = await api("POST", `/api/repos/${repo.id}/nodes`, body);
        }
        closeDialog();
        await refreshAll(repo.id, saved.id);
        const extra = [];
        if (saved.auto_linked?.length) extra.push(`tự động thêm ${saved.auto_linked.length} liên kết`);
        if (saved.ambiguous_links?.length) {
          const terms = saved.ambiguous_links.map((item) => item.term).join(", ");
          extra.push(`từ mơ hồ cần chọn thủ công: ${terms}`);
        }
        const suffix = extra.length ? ` (${extra.join("; ")})` : "";
        showNotice(`${existing ? "Đã cập nhật" : "Đã tạo"} Node "${saved.name}"${suffix}.`);
      }
    );
  }

  function openDeleteNodeDialog(node) {
    const repo = state.activeRepo;
    if (!repo) return;
    const otherNodes = repo.nodes.filter((n) => n.id !== node.id);
    let modeSelect, targetSelect;
    openDialog(
      `Xóa Node "${node.name}"`,
      "Xác nhận xóa",
      (box) => {
        box.append(
          el("p", {
            className: "muted",
            text: `Node hiện có ${node.neighbors.length} liên kết trực tiếp.`,
          })
        );
        modeSelect = el("select", {}, [
          el("option", { value: "plain", text: "Xóa Node và toàn bộ liên kết của Node này" }),
          ...(otherNodes.length && node.neighbors.length
            ? [el("option", { value: "reconnect", text: "Xóa Node và chuyển các liên kết hàng xóm sang Node đích" })]
            : []),
        ]);
        targetSelect = el("select", {}, otherNodes.map((n) => el("option", { value: n.id, text: n.name })));
        const targetField = labeledInput("Chọn Node nhận liên kết (BR-11)", targetSelect);
        targetField.hidden = true;
        modeSelect.addEventListener("change", () => {
          targetField.hidden = modeSelect.value !== "reconnect";
        });
        box.append(labeledInput("Cách xóa", modeSelect), targetField);
      },
      async () => {
        const body = { version: node.version };
        if (modeSelect.value === "reconnect" && targetSelect.value) {
          body.reconnect_to = targetSelect.value;
        }
        const result = await api("DELETE", `/api/repos/${repo.id}/nodes/${node.id}`, body);
        closeDialog();
        await refreshAll(repo.id, result.home_node_id || null);
        const msg = body.reconnect_to
          ? `Đã xóa "${node.name}" và chuyển ${result.reconnected_neighbors.length} liên kết sang Node đích.`
          : `Đã xóa Node "${node.name}".`;
        showNotice(msg);
      }
    );
  }

  function openBulkUnlinkDialog() {
    const repo = state.activeRepo;
    if (!repo) return;
    const cats = repoCategories();
    let scopeSelect, catSelect;
    openDialog(
      "Hủy liên kết hàng loạt",
      "Xác nhận hủy liên kết",
      (box) => {
        scopeSelect = el("select", {}, [
          ...(cats.length ? [el("option", { value: "category", text: "Hủy liên kết theo phân loại (có ít nhất 1 đầu thuộc phân loại)" })] : []),
          el("option", { value: "all", text: "Hủy TOÀN BỘ liên kết trong kho" }),
        ]);
        catSelect = el("select", {}, cats.map((c) => el("option", { value: c, text: c })));
        const catField = labeledInput("Phân loại (BR-12)", catSelect);
        catField.hidden = scopeSelect.value !== "category";
        scopeSelect.addEventListener("change", () => {
          catField.hidden = scopeSelect.value !== "category";
        });
        box.append(labeledInput("Phạm vi", scopeSelect), catField);
      },
      async () => {
        const body = scopeSelect.value === "category"
          ? { scope: "category", category: catSelect.value }
          : { scope: "all" };
        const result = await api("POST", `/api/repos/${repo.id}/unlink`, body);
        closeDialog();
        await refreshAll(repo.id, state.activeNodeId);
        showNotice(`Đã hủy ${result.removed_edges} liên kết.`);
      }
    );
  }

  async function setHomeNode(node) {
    const repo = state.activeRepo;
    if (!repo) return;
    try {
      await api("PUT", `/api/repos/${repo.id}`, { version: repo.version, home_node_id: node.id });
      await refreshAll(repo.id, node.id);
      showNotice(`Đã đặt "${node.name}" làm Home Node mặc định.`);
    } catch (err) {
      showNotice(err.message);
    }
  }

  async function runAutoLink(node) {
    const repo = state.activeRepo;
    if (!repo) return;
    try {
      const result = await api("POST", `/api/repos/${repo.id}/nodes/${node.id}/auto-link`, {});
      await refreshAll(repo.id, node.id);
      if (result.ambiguous_links.length) {
        const terms = result.ambiguous_links.map((item) => item.term).join(", ");
        showNotice(`Đã thêm ${result.added_neighbors.length} liên kết tự động. Từ mơ hồ cần chọn thủ công: ${terms}.`);
      } else {
        showNotice(`Auto-link hoàn tất: thêm ${result.added_neighbors.length} liên kết mới.`);
      }
    } catch (err) {
      showNotice(err.message);
    }
  }

  async function unlinkCurrentNode(node) {
    const repo = state.activeRepo;
    if (!repo || !confirm(`Hủy toàn bộ ${node.neighbors.length} liên kết của Node "${node.name}"?`)) return;
    try {
      const result = await api("POST", `/api/repos/${repo.id}/unlink`, { scope: "node", node_id: node.id });
      await refreshAll(repo.id, node.id);
      showNotice(`Đã hủy ${result.removed_edges} liên kết của "${node.name}".`);
    } catch (err) {
      showNotice(err.message);
    }
  }

  async function deleteActiveRepo() {
    const repo = state.activeRepo;
    if (!repo || !confirm(`Xóa vĩnh viễn kho "${repo.name}" cùng toàn bộ ${repo.nodes.length} Node?`)) return;
    try {
      await api("DELETE", `/api/repos/${repo.id}`, { version: repo.version });
      await refreshAll(null, null);
      showNotice(`Đã xóa kho "${repo.name}".`);
    } catch (err) {
      showNotice(err.message);
    }
  }

  $("add-repo").addEventListener("click", () => openRepoDialog(null));
  $("first-repo").addEventListener("click", () => openRepoDialog(null));
  $("edit-repo").addEventListener("click", () => state.activeRepo && openRepoDialog(state.activeRepo));
  $("bulk-unlink").addEventListener("click", openBulkUnlinkDialog);
  $("delete-repo").addEventListener("click", deleteActiveRepo);
  $("add-node").addEventListener("click", () => openNodeDialog(null));
  $("query").addEventListener("input", (event) => {
    state.query = event.target.value;
    renderNodeList();
  });
  $("close").addEventListener("click", closeDialog);
  $("cancel").addEventListener("click", closeDialog);
  $("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.submitHandler) return;
    $("form-error").textContent = "";
    $("save").disabled = true;
    try {
      await state.submitHandler();
    } catch (err) {
      $("form-error").textContent = err.message;
    } finally {
      $("save").disabled = false;
    }
  });

  refreshAll(null, null).catch((err) => showNotice(`Không thể tải dữ liệu: ${err.message}`));
})();
