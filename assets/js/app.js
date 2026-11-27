/**
 * Controlador Principal de Interfaz - Vencatalyst Control de Combustible
 * - Cero dependencias externas, 100% compatible con despliegue estático cPanel.
 * - Sanitización estricta contra XSS (`escapeHtml`) en cada renderizado dinámico.
 */
(function (global) {
  "use strict";

  const TANK_1_CAPACITY_LITERS = 1500;
  const TANK_2_CAPACITY_LITERS = 1500;
  const TOTAL_CAPACITY_LITERS = 3000;
  const MAX_VOLUME_LITERS = 99999999.99;
  const PLATE_REGEX = /^[A-Z0-9\- ]{3,20}$/;

  const state = {
    operator: null,
    activeView: "operator", // "operator" | "admin"
    adminTab: "movements", // "movements" | "users"
    loginMode: "operator",
    balance: null,
    balanceFromCache: false,

    // Formulario de Maniobra
    txType: "CARGA",
    opType: "OPERADOR_INTERNO",
    selectedTank: "TANQUE_1", // "TANQUE_1" | "TANQUE_2"
    compressedEvidence: null,
    previewObjectUrl: null,
    pendingIdempotencyKey: null,

    // Historial Paginado (Cursor)
    historyItems: [],
    historyNextCursor: null,
    historyHasMore: false,
    historyLoading: false,

    // Datos de Administración
    adminTransactions: [],
    adminOperators: [],

    // Cola Offline
    queueExpanded: false,
  };

  function $(id) {
    return document.getElementById(id);
  }

  function escapeHtml(raw) {
    return String(raw === null || raw === undefined ? "" : raw)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatLiters(val) {
    const num = Number(val || 0);
    return (
      num.toLocaleString("es-VE", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }) + " L"
    );
  }

  function formatDateTime(isoStr) {
    if (!isoStr) return "Sin registro";
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return String(isoStr);
    return dt.toLocaleString("es-VE", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    });
  }

  function roleBadgeLabel(role) {
    if (role === "ADMINISTRADOR") return "Administrador";
    if (role === "CHOFER") return "Chofer Unidad";
    return "Operador Interno";
  }

  let _toastTimer = null;
  function showToast(message, variant) {
    const box = $("global-toast");
    if (!box) return;
    if (_toastTimer) clearTimeout(_toastTimer);

    const colors =
      variant === "error"
        ? "border-red-300 bg-red-600 text-white"
        : variant === "warning"
        ? "border-amber-300 bg-amber-600 text-white"
        : "border-emerald-300 bg-slate-900 text-white";

    box.className =
      "fixed right-4 bottom-4 z-50 max-w-sm rounded-xl border px-4 py-3 text-xs font-semibold shadow-xl transition-all " +
      colors;
    box.textContent = String(message || "");
    box.classList.remove("hidden");

    _toastTimer = setTimeout(() => {
      box.classList.add("hidden");
    }, 4200);
  }

  // =========================================================================
  // 1. Estado de Conectividad y Cola Offline
  // =========================================================================
  function updateNetworkIndicator() {
    const online = navigator.onLine !== false;
    const pill = $("network-pill");
    const dot = $("network-dot");
    const label = $("network-label");
    if (!pill || !dot || !label) return;

    if (online) {
      pill.className =
        "inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 border border-emerald-200";
      dot.className = "h-2 w-2 rounded-full bg-emerald-500";
      label.textContent = "En línea";
    } else {
      pill.className =
        "inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-[11px] font-semibold text-amber-800 border border-amber-300";
      dot.className = "h-2 w-2 rounded-full bg-amber-500 animate-pulse";
      label.textContent = "Modo Offline";
    }
  }

  function triggerBackgroundDrain() {
    if (!global.GasoilOffline || !global.GasoilAPI || !state.operator) return;
    global.GasoilOffline.drainSyncQueue(
      global.GasoilAPI.submitTransaction,
      () => {
        showToast("Maniobra en cola sincronizada exitosamente con el servidor.", "success");
        refreshFieldData(true);
        if (state.operator && state.operator.role === "ADMINISTRADOR") {
          loadAdminTransactions();
        }
      }
    );
  }

  function renderQueueBanner(summary) {
    const banner = $("sync-queue-banner");
    const subtitle = $("sync-queue-subtitle");
    const syncBtn = $("sync-now-btn");
    const detailsBox = $("sync-queue-details");
    if (!banner || !subtitle || !syncBtn || !detailsBox) return;

    if (!summary || summary.total === 0) {
      banner.classList.add("hidden");
      return;
    }

    banner.classList.remove("hidden");
    const parts = [];
    if (summary.pending > 0 || summary.syncing > 0) {
      parts.push((summary.pending + summary.syncing) + " pendiente(s) de envío");
    }
    if (summary.deadLetter > 0) {
      parts.push(summary.deadLetter + " con error de validación (requiere revisión)");
    }
    subtitle.textContent = parts.join(" • ");
    syncBtn.disabled = summary.isDraining || navigator.onLine === false;
    syncBtn.textContent = summary.isDraining ? "Sincronizando..." : "Sincronizar Ahora";

    if (!state.queueExpanded) {
      detailsBox.classList.add("hidden");
      return;
    }

    detailsBox.classList.remove("hidden");
    detailsBox.innerHTML = summary.items
      .map((item) => {
        const dto = item.dto || {};
        const badgeClass =
          item.status === "DEAD_LETTER"
            ? "bg-red-100 text-red-800"
            : item.status === "SYNCING"
            ? "bg-blue-100 text-blue-800"
            : "bg-amber-100 text-amber-800";

        return (
          '<div class="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white p-2.5 border border-amber-200 text-xs">' +
          '<div>' +
          '<span class="inline-block rounded-md px-2 py-0.5 text-[10px] font-bold ' +
          badgeClass +
          '">' +
          escapeHtml(item.status) +
          "</span> " +
          '<strong class="ml-1 text-slate-900">' +
          escapeHtml(dto.transaction_type) +
          " (" +
          escapeHtml(dto.volume_liters) +
          " L)</strong> &bull; " +
          '<span class="text-slate-600">' +
          escapeHtml(dto.operator_name) +
          "</span>" +
          (item.last_error
            ? '<p class="mt-0.5 text-[11px] text-red-600">' +
              escapeHtml(item.last_error) +
              "</p>"
            : "") +
          "</div>" +
          '<div class="flex items-center gap-1.5">' +
          (item.status === "DEAD_LETTER"
            ? '<button type="button" data-queue-retry="' +
              escapeHtml(item.idempotency_key) +
              '" class="rounded-lg bg-slate-800 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-slate-900">Reintentar</button>'
            : "") +
          '<button type="button" data-queue-remove="' +
          escapeHtml(item.idempotency_key) +
          '" class="rounded-lg border border-red-200 bg-red-50 px-2.5 py-1 text-[11px] font-semibold text-red-700 hover:bg-red-100">Descartar</button>' +
          "</div>" +
          "</div>"
        );
      })
      .join("");
  }

  // =========================================================================
  // 2. Navegación de Vistas y Autenticación
  // =========================================================================
  function showLoginScreen() {
    state.operator = null;
    state.balance = null;
    state.balanceFromCache = false;
    state.historyItems = [];
    state.historyNextCursor = null;
    state.historyHasMore = false;
    state.adminTransactions = [];
    state.adminOperators = [];
    state.pendingIdempotencyKey = null;

    const txOpInput = $("tx-operator-name");
    if (txOpInput) txOpInput.value = "";
    resetTransactionFormInputs();
    showTxFeedback("", false);
    closeEvidenceModal();
    closeEditUserModal();

    const switcher = $("admin-view-switcher");
    if (switcher) {
      switcher.classList.add("hidden");
      switcher.classList.remove("flex");
    }
    $("operator-workspace").classList.add("hidden");
    $("admin-workspace").classList.add("hidden");

    $("boot-loader").classList.add("hidden");
    $("app-shell").classList.add("hidden");
    $("app-shell").classList.remove("flex");
    $("login-view").classList.remove("hidden");
    $("login-view").classList.add("flex");
  }

  function applyAuthenticatedView() {
    $("boot-loader").classList.add("hidden");
    $("login-view").classList.add("hidden");
    $("login-view").classList.remove("flex");
    $("app-shell").classList.remove("hidden");
    $("app-shell").classList.add("flex");

    const op = state.operator;
    const opRole = String((op && op.role) || "").trim().toUpperCase();
    const isAdmin = opRole === "ADMINISTRADOR";
    const isChofer = opRole === "CHOFER";
    const isOperatorOnly = !isAdmin && !isChofer;
    $("nav-user-fullname").textContent = op.full_name || op.username;
    $("nav-user-role").textContent = roleBadgeLabel(opRole);

    const txOpInput = $("tx-operator-name");
    if (txOpInput) {
      txOpInput.value = op.full_name || op.username || "";
    }

    // 1. Restricción de operaciones según rol:
    // Operadores internos solo pueden DESCARGA y TRASLADO (T2 -> T1), nunca CARGA.
    const typeGrid = $("tx-type-grid");
    const btnCarga = $("btn-type-carga");
    if (btnCarga && typeGrid) {
      if (isOperatorOnly) {
        btnCarga.classList.add("hidden");
        btnCarga.style.display = "none";
        typeGrid.className = "grid grid-cols-1 gap-2.5 sm:grid-cols-2";
      } else {
        btnCarga.classList.remove("hidden");
        btnCarga.style.display = "";
        typeGrid.className = "grid grid-cols-1 gap-2.5 sm:grid-cols-3";
      }
    }

    // 2. Perfil del responsable fijado estrictamente por la sesión (sin selector editable)
    setOperatorRoleType(isAdmin ? "ADMINISTRADOR" : isChofer ? "CHOFER" : "OPERADOR_INTERNO");

    setTransactionType(isOperatorOnly ? "DESCARGA" : "CARGA");

    // 3. Visibilidad del historial: solo ADMINISTRADOR puede ver el historial de movimientos.
    const historySection = $("operator-history-section");
    const formSection = $("operator-form-section");
    if (historySection && formSection) {
      if (isAdmin) {
        historySection.classList.remove("hidden");
        formSection.className =
          "lg:col-span-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm h-fit";
      } else {
        historySection.classList.add("hidden");
        formSection.className =
          "lg:col-span-8 lg:col-start-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm h-fit";
        state.historyItems = [];
        state.historyNextCursor = null;
        state.historyHasMore = false;
      }
    }

    const switcher = $("admin-view-switcher");
    if (isAdmin) {
      switcher.classList.remove("hidden");
      switcher.classList.add("flex");
    } else {
      switcher.classList.add("hidden");
      switcher.classList.remove("flex");
      state.activeView = "operator";
    }

    renderActiveWorkspace();
    triggerBackgroundDrain();
  }

  function renderActiveWorkspace() {
    const isAdminView =
      state.operator &&
      state.operator.role === "ADMINISTRADOR" &&
      state.activeView === "admin";

    const opMain = $("operator-workspace");
    const adminMain = $("admin-workspace");
    const btnAdmin = $("nav-btn-admin-view");
    const btnField = $("nav-btn-field-view");

    if (isAdminView) {
      opMain.classList.add("hidden");
      adminMain.classList.remove("hidden");
      btnAdmin.className =
        "rounded-lg px-3 py-1.5 text-xs font-semibold transition-all bg-[#0F172A] text-white shadow-sm";
      btnField.className =
        "rounded-lg px-3 py-1.5 text-xs font-semibold transition-all text-slate-600 hover:text-slate-900";
      loadAdminDashboardData();
    } else {
      adminMain.classList.add("hidden");
      opMain.classList.remove("hidden");
      btnField.className =
        "rounded-lg px-3 py-1.5 text-xs font-semibold transition-all bg-[#0F172A] text-white shadow-sm";
      btnAdmin.className =
        "rounded-lg px-3 py-1.5 text-xs font-semibold transition-all text-slate-600 hover:text-slate-900";
      refreshFieldData(true);
    }
  }

  function setLoginTab(mode) {
    state.loginMode = mode;
    const tabOp = $("login-tab-operator");
    const tabAdm = $("login-tab-admin");
    const hint = $("login-mode-hint");
    const userInp = $("login-username");

    if (mode === "admin") {
      tabAdm.className =
        "rounded-lg py-2 text-xs font-semibold transition-all bg-white text-slate-900 shadow-sm";
      tabOp.className =
        "rounded-lg py-2 text-xs font-semibold transition-all text-slate-600 hover:text-slate-900";
      hint.textContent =
        "Acceso ejecutivo a auditoría global de movimientos, fotos y gestión de cuentas.";
      userInp.placeholder = "Ej: admin_general";
    } else {
      tabOp.className =
        "rounded-lg py-2 text-xs font-semibold transition-all bg-white text-slate-900 shadow-sm";
      tabAdm.className =
        "rounded-lg py-2 text-xs font-semibold transition-all text-slate-600 hover:text-slate-900";
      hint.textContent =
        "Acceso directo al registro de carga, despacho y evidencias en patio.";
      userInp.placeholder = "Ej: operador_patio";
    }
  }

  // =========================================================================
  // 3. Balance Volumétrico y Formulario de Maniobra
  // =========================================================================
  async function loadBalance() {
    try {
      const result = await global.GasoilAPI.fetchVolumetricBalance();
      state.balance = result.data;
      state.balanceFromCache = result.fromCache;
      renderBalanceUI();
      updateProjectedTankLevel();
    } catch (err) {
      if (err && err.status === 401) {
        showLoginScreen();
      }
    }
  }

  function renderBalanceUI() {
    const b = state.balance;
    if (!b) return;

    const totalCurrent = Number(b.total_current_level_liters || b.last_reported_tank_level_liters || 0);
    const theoretical = Number(b.theoretical_balance_liters || 0);
    const loaded = Number(b.total_loaded_liters || 0);
    const discharged = Number(b.total_discharged_liters || 0);
    const discrepancy = Number(b.discrepancy_liters || 0);

    // Tanque 1
    const t1 = (b.tanks && b.tanks.TANQUE_1) || {};
    const t1Level = Number(t1.current_level_liters || 0);
    const t1Cap = Number(t1.capacity_liters || TANK_1_CAPACITY_LITERS);
    const t1Pct = Math.max(0, Math.min(100, Math.round((t1Level / t1Cap) * 100)));
    const t1Avail = Math.max(0, t1Cap - t1Level);

    if ($("tank1-level-label")) $("tank1-level-label").textContent = formatLiters(t1Level);
    if ($("tank1-percent-label")) $("tank1-percent-label").textContent = t1Pct + "%";
    if ($("tank1-avail-label")) $("tank1-avail-label").textContent = "Disponible: " + formatLiters(t1Avail);
    if ($("form-tank1-badge")) $("form-tank1-badge").textContent = formatLiters(t1Level);
    const bar1 = $("tank1-progress-bar");
    if (bar1) {
      bar1.style.width = t1Pct + "%";
      bar1.className =
        "h-full rounded-full transition-all duration-500 " +
        (t1Pct <= 15 ? "bg-red-600" : t1Pct <= 35 ? "bg-amber-500" : "bg-emerald-500");
    }

    // Tanque 2
    const t2 = (b.tanks && b.tanks.TANQUE_2) || {};
    const t2Level = Number(t2.current_level_liters || 0);
    const t2Cap = Number(t2.capacity_liters || TANK_2_CAPACITY_LITERS);
    const t2Pct = Math.max(0, Math.min(100, Math.round((t2Level / t2Cap) * 100)));
    const t2Avail = Math.max(0, t2Cap - t2Level);

    if ($("tank2-level-label")) $("tank2-level-label").textContent = formatLiters(t2Level);
    if ($("tank2-percent-label")) $("tank2-percent-label").textContent = t2Pct + "%";
    if ($("tank2-avail-label")) $("tank2-avail-label").textContent = "Disponible: " + formatLiters(t2Avail);
    if ($("form-tank2-badge")) $("form-tank2-badge").textContent = formatLiters(t2Level);
    const bar2 = $("tank2-progress-bar");
    if (bar2) {
      bar2.style.width = t2Pct + "%";
      bar2.className =
        "h-full rounded-full transition-all duration-500 " +
        (t2Pct <= 15 ? "bg-red-600" : t2Pct <= 35 ? "bg-amber-500" : "bg-blue-500");
    }

    // Totales en Patio
    $("kpi-current-level").textContent = formatLiters(totalCurrent);
    $("kpi-theoretical-note").textContent =
      "Capacidad total 3.000 L (T1: " + formatLiters(t1Level) + " | T2: " + formatLiters(t2Level) + ")";
    $("kpi-total-loaded").textContent = "+" + formatLiters(loaded);
    $("kpi-load-count").textContent =
      Number(b.load_transactions_count || 0) + " recepciones registradas";
    $("kpi-total-discharged").textContent = "-" + formatLiters(discharged);
    $("kpi-discharge-count").textContent =
      Number(b.discharge_transactions_count || 0) + " despachos registrados";

    // Si existen los elementos de compatibilidad previa de un solo tanque
    if ($("balance-percent-label")) {
      const totPct = Math.max(0, Math.min(100, Math.round((totalCurrent / TOTAL_CAPACITY_LITERS) * 100)));
      $("balance-percent-label").textContent = totPct + "%";
    }
    const legacyBar = $("balance-progress-bar");
    if (legacyBar) {
      const totPct = Math.max(0, Math.min(100, Math.round((totalCurrent / TOTAL_CAPACITY_LITERS) * 100)));
      legacyBar.style.width = totPct + "%";
    }

    const discAlert = $("balance-discrepancy-alert");
    if (discAlert) {
      if (Math.abs(discrepancy) >= 0.01) {
        const sign = discrepancy > 0 ? "+" : "";
        const isCritical = Math.abs(discrepancy) >= 50;
        discAlert.className =
          "mt-4 rounded-xl border px-3.5 py-2.5 text-xs font-semibold " +
          (isCritical
            ? "border-red-200 bg-red-50 text-red-800"
            : "border-amber-200 bg-amber-50 text-amber-900");
        discAlert.textContent =
          "Desviación volumétrica detectada entre aforo físico y balance teórico: " +
          sign +
          formatLiters(discrepancy) +
          (discrepancy < 0 ? " (merma / faltante)." : " (excedente por ajuste de vara).");
        discAlert.classList.remove("hidden");
      } else {
        discAlert.classList.add("hidden");
        discAlert.textContent = "";
      }
    }

    const transferT2 = $("transfer-t2-level");
    const transferT1 = $("transfer-t1-level");
    if (transferT2) {
      const t2L = (b.tanks && b.tanks.TANQUE_2 && b.tanks.TANQUE_2.current_level_liters) || 0;
      transferT2.textContent = formatLiters(t2L);
    }
    if (transferT1) {
      const t1L = (b.tanks && b.tanks.TANQUE_1 && b.tanks.TANQUE_1.current_level_liters) || 0;
      transferT1.textContent = formatLiters(t1L);
    }

    const cacheBadge = $("balance-cache-badge");
    if (state.balanceFromCache) {
      cacheBadge.classList.remove("hidden");
    } else {
      cacheBadge.classList.add("hidden");
    }

    $("balance-updated-at").textContent = b.last_transaction_at
      ? "Último movimiento registrado: " + formatDateTime(b.last_transaction_at)
      : "Tanque inicializado sin movimientos previos";

    // Actualizar KPIs del panel administrativo si existen
    if ($("admin-kpi-tank")) $("admin-kpi-tank").textContent = formatLiters(totalCurrent);
    if ($("admin-kpi-loaded")) $("admin-kpi-loaded").textContent = "+" + formatLiters(loaded);
    if ($("admin-kpi-discharged")) $("admin-kpi-discharged").textContent = "-" + formatLiters(discharged);
    if ($("admin-kpi-count")) $("admin-kpi-count").textContent = String(b.total_transactions_count || 0);
    const adminDisc = $("admin-kpi-discrepancy");
    if (adminDisc) {
      if (Math.abs(discrepancy) >= 0.01) {
        adminDisc.className = "mt-1 text-[11px] font-bold text-amber-700";
        adminDisc.textContent =
          "Desviación aforo: " + (discrepancy > 0 ? "+" : "") + formatLiters(discrepancy);
      } else {
        adminDisc.className = "mt-1 text-[11px] font-semibold text-slate-500";
        adminDisc.textContent =
          "T1: " + formatLiters(t1Level) + " | T2: " + formatLiters(t2Level);
      }
    }
  }

  function setTransactionType(type) {
    const opRole = String((state.operator && state.operator.role) || "").trim().toUpperCase();
    const isOperatorOnly = Boolean(state.operator) && opRole !== "ADMINISTRADOR" && opRole !== "CHOFER";
    if (type === "CARGA" && isOperatorOnly) {
      type = "DESCARGA";
    }
    state.txType = type;
    const btnCarga = $("btn-type-carga");
    const btnDescarga = $("btn-type-descarga");
    const btnTraslado = $("btn-type-traslado");
    const tankGrid = $("tx-tank-selector-grid");
    const transferBox = $("tx-transfer-route-box");
    const tankHint = $("tx-selected-tank-hint");
    const tankSummary = $("tank-selected-summary");
    const manualSection = $("tx-manual-tank-section");
    const purposeLabel = $("tx-purpose-label");
    const purposeInput = $("tx-purpose");

    // Reset neutral styles first
    if (btnCarga) {
      btnCarga.className =
        "rounded-xl border-2 border-slate-200 bg-white px-3 py-2.5 text-left transition hover:border-slate-300" +
        (isOperatorOnly ? " hidden" : "");
      btnCarga.style.display = isOperatorOnly ? "none" : "";
      btnCarga.innerHTML =
        '<span class="block text-xs font-extrabold text-slate-800">ENTRADA (CARGA)</span>' +
        '<span class="block text-[11px] text-slate-500">Recepción a tanque</span>';
    }
    if (btnDescarga) {
      btnDescarga.className =
        "rounded-xl border-2 border-slate-200 bg-white px-3 py-2.5 text-left transition hover:border-slate-300";
      btnDescarga.innerHTML =
        '<span class="block text-xs font-extrabold text-slate-800">SALIDA (DESCARGA)</span>' +
        '<span class="block text-[11px] text-slate-500">Despacho / Consumo</span>';
    }
    if (btnTraslado) {
      btnTraslado.className =
        "rounded-xl border-2 border-slate-200 bg-white px-3 py-2.5 text-left transition hover:border-slate-300";
      btnTraslado.innerHTML =
        '<span class="block text-xs font-extrabold text-slate-800">TRASLADO (T2 → T1)</span>' +
        '<span class="block text-[11px] text-slate-500">Suplir Tanque 1 desde T2</span>';
    }

    if (type === "CARGA") {
      if (btnCarga) {
        btnCarga.className =
          "rounded-xl border-2 border-emerald-600 bg-emerald-50 px-3 py-2.5 text-left transition" +
          (isOperatorOnly ? " hidden" : "");
        btnCarga.style.display = isOperatorOnly ? "none" : "";
        btnCarga.innerHTML =
          '<span class="block text-xs font-extrabold text-emerald-800">ENTRADA (CARGA)</span>' +
          '<span class="block text-[11px] text-emerald-700">Recepción a tanque</span>';
      }
      if (tankGrid) tankGrid.classList.remove("hidden");
      if (transferBox) transferBox.classList.add("hidden");
      if (tankHint) tankHint.classList.remove("hidden");
      if (manualSection) manualSection.classList.remove("hidden");
      setSelectedTank(state.selectedTank || "TANQUE_1");
      purposeLabel.textContent = "Observación / Guía de Recepción (Opcional)";
      purposeInput.placeholder = "Ej: Recepción cisterna Guía #4821";
    } else if (type === "TRASLADO") {
      if (btnTraslado) {
        btnTraslado.className =
          "rounded-xl border-2 border-indigo-600 bg-indigo-50 px-3 py-2.5 text-left transition";
        btnTraslado.innerHTML =
          '<span class="block text-xs font-extrabold text-indigo-900">TRASLADO (T2 → T1)</span>' +
          '<span class="block text-[11px] text-indigo-700">Suplir Tanque 1 desde T2</span>';
      }
      state.selectedTank = "TANQUE_2";
      if (tankGrid) tankGrid.classList.add("hidden");
      if (transferBox) transferBox.classList.remove("hidden");
      if (tankHint) tankHint.classList.add("hidden");
      if (tankSummary) tankSummary.textContent = "Tanque 2 → Tanque 1";
      if (manualSection) manualSection.classList.add("hidden");
      const manualInput = $("tx-tank-final-level");
      if (manualInput) manualInput.value = "";
      purposeLabel.textContent = "Observación del Traslado (Opcional)";
      purposeInput.placeholder = "Ej: Trasiego de respaldo hacia Tanque 1";
    } else {
      if (btnDescarga) {
        btnDescarga.className =
          "rounded-xl border-2 border-amber-600 bg-amber-50 px-3 py-2.5 text-left transition";
        btnDescarga.innerHTML =
          '<span class="block text-xs font-extrabold text-amber-900">SALIDA (DESCARGA)</span>' +
          '<span class="block text-[11px] text-amber-800">Despacho / Consumo</span>';
      }
      if (tankGrid) tankGrid.classList.remove("hidden");
      if (transferBox) transferBox.classList.add("hidden");
      if (tankHint) tankHint.classList.remove("hidden");
      if (manualSection) manualSection.classList.remove("hidden");
      setSelectedTank(state.selectedTank || "TANQUE_1");
      purposeLabel.textContent = "Motivo de Uso / Equipo Destino (Obligatorio) *";
      purposeInput.placeholder =
        "Ej: Suministro a Generador Principal Planta o Unidad de Flota";
    }
    updateProjectedTankLevel();
  }

  function setOperatorRoleType(roleType) {
    state.opType = roleType;
    const plateWrap = $("tx-plate-wrapper");
    if (plateWrap) {
      if (roleType === "CHOFER") {
        plateWrap.classList.remove("hidden");
      } else {
        plateWrap.classList.add("hidden");
      }
    }
  }

  function setSelectedTank(tankId) {
    state.selectedTank = tankId === "TANQUE_2" ? "TANQUE_2" : "TANQUE_1";
    const isTank1 = state.selectedTank === "TANQUE_1";

    const btn1 = $("btn-tank-1");
    const btn2 = $("btn-tank-2");
    const radio1 = $("btn-tank-1-radio");
    const radio2 = $("btn-tank-2-radio");
    const title1 = $("btn-tank-1-title");
    const title2 = $("btn-tank-2-title");
    const status1 = $("btn-tank-1-status");
    const status2 = $("btn-tank-2-status");
    const sub1 = $("btn-tank-1-sub");
    const sub2 = $("btn-tank-2-sub");
    const badge1 = $("form-tank1-badge");
    const badge2 = $("form-tank2-badge");
    const summary = $("tank-selected-summary");
    const hintName = $("tx-selected-tank-name");

    if (btn1 && btn2) {
      if (isTank1) {
        // Tanque 1 SELECCIONADO (Borde corporativo, fondo rojo suave, anillo y check activo)
        btn1.className =
          "relative rounded-xl border-2 border-[#E31B23] bg-red-50/70 p-3 text-left transition shadow-sm ring-2 ring-[#E31B23]/25 opacity-100";
        btn2.className =
          "relative rounded-xl border-2 border-slate-200 bg-white p-3 text-left transition opacity-60 hover:opacity-100 hover:border-slate-300 shadow-none";

        if (radio1) {
          radio1.className =
            "flex h-4 w-4 items-center justify-center rounded-full bg-[#E31B23] text-white text-[10px] font-bold shadow-xs";
          radio1.textContent = "✓";
        }
        if (radio2) {
          radio2.className =
            "flex h-4 w-4 items-center justify-center rounded-full border border-slate-300 bg-white text-[10px] text-transparent";
          radio2.textContent = "✓";
        }

        if (title1) title1.className = "text-xs font-extrabold text-slate-900";
        if (title2) title2.className = "text-xs font-semibold text-slate-600";

        if (status1) {
          status1.className =
            "rounded bg-[#E31B23] px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-white";
          status1.textContent = "Activo";
        }
        if (status2) {
          status2.className =
            "rounded bg-slate-100 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-slate-500";
          status2.textContent = "Elegir";
        }

        if (sub1) sub1.className = "text-slate-600";
        if (sub2) sub2.className = "text-slate-400";

        if (badge1) badge1.className = "font-bold text-slate-900";
        if (badge2) badge2.className = "font-medium text-slate-500";
      } else {
        // Tanque 2 SELECCIONADO (Borde corporativo, fondo rojo suave, anillo y check activo)
        btn1.className =
          "relative rounded-xl border-2 border-slate-200 bg-white p-3 text-left transition opacity-60 hover:opacity-100 hover:border-slate-300 shadow-none";
        btn2.className =
          "relative rounded-xl border-2 border-[#E31B23] bg-red-50/70 p-3 text-left transition shadow-sm ring-2 ring-[#E31B23]/25 opacity-100";

        if (radio1) {
          radio1.className =
            "flex h-4 w-4 items-center justify-center rounded-full border border-slate-300 bg-white text-[10px] text-transparent";
          radio1.textContent = "✓";
        }
        if (radio2) {
          radio2.className =
            "flex h-4 w-4 items-center justify-center rounded-full bg-[#E31B23] text-white text-[10px] font-bold shadow-xs";
          radio2.textContent = "✓";
        }

        if (title1) title1.className = "text-xs font-semibold text-slate-600";
        if (title2) title2.className = "text-xs font-extrabold text-slate-900";

        if (status1) {
          status1.className =
            "rounded bg-slate-100 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-slate-500";
          status1.textContent = "Elegir";
        }
        if (status2) {
          status2.className =
            "rounded bg-[#E31B23] px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-white";
          status2.textContent = "Activo";
        }

        if (sub1) sub1.className = "text-slate-400";
        if (sub2) sub2.className = "text-slate-600";

        if (badge1) badge1.className = "font-medium text-slate-500";
        if (badge2) badge2.className = "font-bold text-slate-900";
      }
    }

    if (summary) {
      summary.textContent = isTank1 ? "Tanque 1 Seleccionado" : "Tanque 2 Seleccionado";
    }
    if (hintName) {
      hintName.textContent = isTank1 ? "Tanque 1" : "Tanque 2";
    }

    updateProjectedTankLevel();
  }

  function updateProjectedTankLevel() {
    const label = $("tx-projected-level");
    if (!label) return;

    const tankId = state.selectedTank || "TANQUE_1";
    const tankName = tankId === "TANQUE_2" ? "Tanque 2" : "Tanque 1";
    const tankCapacity = tankId === "TANQUE_2" ? TANK_2_CAPACITY_LITERS : TANK_1_CAPACITY_LITERS;

    let current = 0;
    if (state.balance && state.balance.tanks && state.balance.tanks[tankId]) {
      current = Number(state.balance.tanks[tankId].current_level_liters || 0);
    } else if (state.balance) {
      current = Number(state.balance.last_reported_tank_level_liters || 0);
    }

    const rawVol = parseFloat($("tx-volume-liters").value);
    const manualRaw = $("tx-tank-final-level").value.trim();

    if (manualRaw !== "" && !Number.isNaN(parseFloat(manualRaw))) {
      label.className = "mt-1.5 text-xs font-semibold text-slate-700";
      label.textContent =
        "Nivel manual fijado por aforo (" + tankName + "): " + formatLiters(parseFloat(manualRaw));
      return;
    }

    if (Number.isNaN(rawVol) || rawVol <= 0) {
      label.className = "mt-1.5 text-xs font-semibold text-slate-500";
      if (state.txType === "TRASLADO") {
        const t2Lvl =
          (state.balance &&
            state.balance.tanks &&
            state.balance.tanks.TANQUE_2 &&
            Number(state.balance.tanks.TANQUE_2.current_level_liters || 0)) ||
          0;
        const t1Lvl =
          (state.balance &&
            state.balance.tanks &&
            state.balance.tanks.TANQUE_1 &&
            Number(state.balance.tanks.TANQUE_1.current_level_liters || 0)) ||
          0;
        label.textContent =
          "Disponible en Tanque 2: " +
          formatLiters(t2Lvl) +
          " | Nivel actual Tanque 1: " +
          formatLiters(t1Lvl) +
          " / " +
          formatLiters(TANK_1_CAPACITY_LITERS);
      } else {
        label.textContent =
          "Existencia en " + tankName + ": " + formatLiters(current) + " (Capacidad " + formatLiters(tankCapacity) + ")";
      }
      return;
    }

    if (state.txType === "TRASLADO") {
      const t2Lvl =
        (state.balance &&
          state.balance.tanks &&
          state.balance.tanks.TANQUE_2 &&
          Number(state.balance.tanks.TANQUE_2.current_level_liters || 0)) ||
        0;
      const t1Lvl =
        (state.balance &&
          state.balance.tanks &&
          state.balance.tanks.TANQUE_1 &&
          Number(state.balance.tanks.TANQUE_1.current_level_liters || 0)) ||
        0;
      const nextT2 = t2Lvl - rawVol;
      const nextT1 = t1Lvl + rawVol;
      if (rawVol > t2Lvl) {
        label.className = "mt-1.5 text-xs font-bold text-red-700";
        label.textContent =
          "Saldo insuficiente en Tanque 2 (disponible: " + formatLiters(t2Lvl) + ").";
      } else if (nextT1 > TANK_1_CAPACITY_LITERS) {
        label.className = "mt-1.5 text-xs font-bold text-red-700";
        label.textContent =
          "Excede la capacidad del Tanque 1 (" +
          formatLiters(TANK_1_CAPACITY_LITERS) +
          "). Quedaría en " +
          formatLiters(nextT1) +
          ".";
      } else {
        label.className = "mt-1.5 text-xs font-bold text-indigo-800";
        label.textContent =
          "Proyección Traslado → Tanque 2: " +
          formatLiters(nextT2) +
          " | Tanque 1: " +
          formatLiters(nextT1);
      }
      return;
    }

    if (state.txType === "CARGA") {
      const next = current + rawVol;
      const pct = Math.round((next / tankCapacity) * 100);
      label.className = "mt-1.5 text-xs font-bold text-emerald-700";
      label.textContent =
        "Nivel proyectado en " + tankName + " tras CARGA: " + formatLiters(next) + " (" + pct + "% de ocupación)";
    } else {
      const next = Math.max(0, current - rawVol);
      const pct = Math.round((next / tankCapacity) * 100);
      if (rawVol > current && current > 0) {
        label.className = "mt-1.5 text-xs font-bold text-amber-700";
        label.textContent =
          "Aviso: el despacho supera la existencia en " +
          tankName +
          " (" +
          formatLiters(current) +
          "). Nivel quedará en 0,00 L.";
      } else {
        label.className = "mt-1.5 text-xs font-bold text-slate-700";
        label.textContent =
          "Nivel proyectado en " + tankName + " tras DESCARGA: " + formatLiters(next) + " (" + pct + "%)";
      }
    }
  }

  function showTxFeedback(msg, isError) {
    const box = $("tx-form-feedback");
    if (!box) return;
    if (!msg) {
      box.classList.add("hidden");
      return;
    }
    box.className =
      "rounded-xl border px-3.5 py-2.5 text-xs font-semibold " +
      (isError
        ? "border-red-200 bg-red-50 text-red-700"
        : "border-emerald-200 bg-emerald-50 text-emerald-800");
    box.textContent = msg;
    box.classList.remove("hidden");
  }

  function clearSelectedEvidence() {
    if (state.previewObjectUrl) {
      URL.revokeObjectURL(state.previewObjectUrl);
      state.previewObjectUrl = null;
    }
    state.compressedEvidence = null;
    $("tx-evidence-input").value = "";
    $("tx-evidence-preview-box").classList.add("hidden");
  }

  // =========================================================================
  // 4. Historial Paginado por Cursor (Vista Operativa)
  // =========================================================================
  async function loadTransactionsPage(reset) {
    if (state.historyLoading) return;
    state.historyLoading = true;

    const cursorToUse = reset ? null : state.historyNextCursor;
    const opName = $("filter-operator-name").value.trim();
    const txType = $("filter-tx-type").value;
    const opType = $("filter-op-type").value;
    const tankId = $("filter-tank-id") ? $("filter-tank-id").value : "";

    const moreBtn = $("history-load-more-btn");
    if (moreBtn) moreBtn.disabled = true;

    try {
      const page = await global.GasoilAPI.fetchTransactions({
        limit: 12,
        cursor: cursorToUse,
        operator_name: opName || undefined,
        transaction_type: txType || undefined,
        operator_type: opType || undefined,
        tank_id: tankId || undefined,
      });

      if (reset) {
        state.historyItems = page.items || [];
      } else {
        state.historyItems = state.historyItems.concat(page.items || []);
      }
      state.historyNextCursor = page.next_cursor || null;
      state.historyHasMore = Boolean(page.has_more && page.next_cursor);
      renderHistoryList();
    } catch (err) {
      if (err && err.status === 401) {
        showLoginScreen();
      } else {
        showToast((err && err.message) || "No se pudo consultar la bitácora.", "error");
      }
    } finally {
      state.historyLoading = false;
      if (moreBtn) moreBtn.disabled = false;
    }
  }

  function renderHistoryList() {
    const container = $("history-list");
    const pagBox = $("history-pagination-box");
    if (!container || !pagBox) return;

    if (!state.historyItems.length) {
      container.innerHTML =
        '<div class="rounded-xl border border-dashed border-slate-200 py-10 text-center text-xs text-slate-500">' +
        "No se encontraron maniobras registradas con los filtros actuales." +
        "</div>";
      pagBox.classList.add("hidden");
      return;
    }

    container.innerHTML = state.historyItems
      .map((tx) => {
        const isTransfer = Boolean(tx.is_transfer || tx.effective_operation_type === "TRASLADO");
        const isCarga = tx.transaction_type === "CARGA";
        const badge = isTransfer
          ? "bg-indigo-100 text-indigo-800 border-indigo-200"
          : isCarga
            ? "bg-emerald-100 text-emerald-800 border-emerald-200"
            : "bg-amber-100 text-amber-900 border-amber-200";
        const typeLabel = isTransfer
          ? (isCarga ? "TRASLADO (+T1)" : "TRASLADO (-T2)")
          : tx.transaction_type;
        const sign = isCarga ? "+" : "-";
        const volColor = isTransfer
          ? "text-indigo-700"
          : isCarga
            ? "text-emerald-700"
            : "text-amber-800";
        const evUrl = global.GasoilAPI.resolveEvidenceUrl(tx.evidence_photo_url);

        return (
          '<article class="rounded-xl border border-slate-200/90 bg-slate-50/40 p-3.5 transition hover:border-slate-300 hover:bg-white">' +
          '<div class="flex flex-wrap items-start justify-between gap-2">' +
          '<div class="space-y-1">' +
          '<div class="flex flex-wrap items-center gap-2">' +
          '<span class="inline-flex rounded-md border px-2 py-0.5 text-[10px] font-extrabold ' +
          badge +
          '">' +
          escapeHtml(typeLabel) +
          "</span>" +
          '<span class="rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-extrabold text-sky-800">' +
          escapeHtml(tx.tank_name || (tx.tank_id === "TANQUE_2" ? "Tanque 2 (1.500 L)" : "Tanque 1 (1.500 L)")) +
          "</span>" +
          '<span class="text-xs font-bold text-slate-900">' +
          escapeHtml(tx.operator_name) +
          "</span>" +
          '<span class="rounded bg-slate-200/70 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700">' +
          escapeHtml(roleBadgeLabel(tx.operator_type)) +
          "</span>" +
          (tx.vehicle_plate
            ? '<span class="rounded bg-slate-900 px-2 py-0.5 font-mono text-[10px] font-bold text-white">PLACA: ' +
              escapeHtml(tx.vehicle_plate) +
              "</span>"
            : "") +
          "</div>" +
          '<p class="text-[11px] text-slate-500">' +
          escapeHtml(formatDateTime(tx.timestamp)) +
          (tx.purpose ? " &bull; " + escapeHtml(tx.purpose) : "") +
          "</p>" +
          "</div>" +
          '<div class="text-right">' +
          '<p class="text-sm font-extrabold ' +
          volColor +
          '">' +
          sign +
          escapeHtml(formatLiters(tx.volume_liters)) +
          "</p>" +
          '<p class="text-[11px] font-semibold text-slate-600">' +
          escapeHtml(tx.tank_id === "TANQUE_2" ? "Nivel T2: " : "Nivel T1: ") +
          escapeHtml(formatLiters(tx.tank_final_level)) +
          "</p>" +
          "</div>" +
          "</div>" +
          '<div class="mt-2.5 flex items-center justify-between border-t border-slate-200/70 pt-2 text-[11px]">' +
          '<span class="font-mono text-[10px] text-slate-400">SHA256: ' +
          escapeHtml(String(tx.evidence_sha256 || "").slice(0, 16)) +
          "...</span>" +
          '<button type="button" data-open-evidence="' +
          escapeHtml(evUrl) +
          '" data-ev-title="' +
          escapeHtml(tx.transaction_type + " • " + tx.operator_name) +
          '" data-ev-sub="' +
          escapeHtml(formatDateTime(tx.timestamp) + " • " + formatLiters(tx.volume_liters)) +
          '" data-ev-sha="' +
          escapeHtml(tx.evidence_sha256 || "") +
          '" class="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-bold text-[#B81219] hover:bg-red-50">' +
          "Ver Evidencia HD" +
          "</button>" +
          "</div>" +
          "</article>"
        );
      })
      .join("");

    if (state.historyHasMore) {
      pagBox.classList.remove("hidden");
    } else {
      pagBox.classList.add("hidden");
    }
  }

  async function refreshFieldData(resetHistory) {
    if (state.operator && state.operator.role === "ADMINISTRADOR") {
      await Promise.all([loadBalance(), loadTransactionsPage(Boolean(resetHistory))]);
    } else {
      await loadBalance();
    }
  }

  // =========================================================================
  // 5. Panel Ejecutivo de Administración (Auditoría + Gestión RBAC)
  // =========================================================================
  function setAdminSubTab(tab) {
    state.adminTab = tab;
    const btnMov = $("admin-tab-btn-movements");
    const btnUsr = $("admin-tab-btn-users");
    const panelMov = $("admin-panel-movements");
    const panelUsr = $("admin-panel-users");

    if (tab === "users") {
      btnUsr.className =
        "rounded-lg bg-white px-3.5 py-2 text-xs font-bold text-slate-900 shadow-sm transition";
      btnMov.className =
        "rounded-lg px-3.5 py-2 text-xs font-bold text-slate-300 hover:text-white transition";
      panelMov.classList.add("hidden");
      panelUsr.classList.remove("hidden");
      panelUsr.classList.add("grid");
      loadAdminOperators();
    } else {
      btnMov.className =
        "rounded-lg bg-white px-3.5 py-2 text-xs font-bold text-slate-900 shadow-sm transition";
      btnUsr.className =
        "rounded-lg px-3.5 py-2 text-xs font-bold text-slate-300 hover:text-white transition";
      panelUsr.classList.add("hidden");
      panelUsr.classList.remove("grid");
      panelMov.classList.remove("hidden");
      loadAdminTransactions();
    }
  }

  async function loadAdminDashboardData() {
    await loadBalance();
    if (state.adminTab === "users") {
      await loadAdminOperators();
    } else {
      await loadAdminTransactions();
    }
  }

  async function loadAdminTransactions() {
    try {
      const list = await global.GasoilAPI.adminListAllTransactions(250);
      state.adminTransactions = Array.isArray(list) ? list : [];
      renderAdminTransactionsTable();
    } catch (err) {
      showToast((err && err.message) || "Error al cargar auditoría global.", "error");
    }
  }

  function renderAdminTransactionsTable() {
    const tbody = $("admin-tx-tbody");
    if (!tbody) return;

    const q = ($("admin-tx-search").value || "").trim().toLowerCase();
    const typeFilter = $("admin-tx-type-filter").value;
    const tankFilter = $("admin-tx-tank-filter") ? $("admin-tx-tank-filter").value : "";

    const filtered = state.adminTransactions.filter((tx) => {
      const isTransfer = Boolean(tx.is_transfer || tx.effective_operation_type === "TRASLADO");
      if (typeFilter === "TRASLADO") {
        if (!isTransfer) return false;
      } else if (typeFilter) {
        if (isTransfer || tx.transaction_type !== typeFilter) return false;
      }
      if (tankFilter && (tx.tank_id || "TANQUE_1") !== tankFilter) return false;
      if (!q) return true;
      const haystack = [
        tx.operator_name,
        tx.vehicle_plate,
        tx.purpose,
        tx.id,
        tx.operator_type,
        tx.tank_id,
        tx.tank_name,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.indexOf(q) !== -1;
    });

    if (!filtered.length) {
      tbody.innerHTML =
        '<tr><td colspan="8" class="px-4 py-8 text-center text-xs text-slate-400">' +
        "No hay registros que coincidan con el criterio de auditoría." +
        "</td></tr>";
      return;
    }

    tbody.innerHTML = filtered
      .map((tx) => {
        const isTransfer = Boolean(tx.is_transfer || tx.effective_operation_type === "TRASLADO");
        const isCarga = tx.transaction_type === "CARGA";
        const badge = isTransfer
          ? "bg-indigo-100 text-indigo-800"
          : isCarga
            ? "bg-emerald-100 text-emerald-800"
            : "bg-amber-100 text-amber-900";
        const typeLabel = isTransfer
          ? (isCarga ? "TRASLADO (+T1)" : "TRASLADO (-T2)")
          : tx.transaction_type;
        const volClass = isTransfer
          ? "text-indigo-700"
          : isCarga
            ? "text-emerald-700"
            : "text-amber-800";
        const sign = isCarga ? "+" : "-";
        const evUrl = global.GasoilAPI.resolveEvidenceUrl(tx.evidence_photo_url);

        return (
          '<tr class="hover:bg-slate-50/90">' +
          '<td class="whitespace-nowrap px-3 py-3 text-slate-600">' +
          escapeHtml(formatDateTime(tx.timestamp)) +
          "</td>" +
          '<td class="px-3 py-3">' +
          '<span class="inline-block rounded-md px-2 py-0.5 text-[10px] font-extrabold ' +
          badge +
          '">' +
          escapeHtml(typeLabel) +
          "</span>" +
          "</td>" +
          '<td class="px-3 py-3">' +
          '<span class="inline-block rounded-md bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-800">' +
          escapeHtml(tx.tank_name || (tx.tank_id === "TANQUE_2" ? "Tanque 2" : "Tanque 1")) +
          "</span>" +
          "</td>" +
          '<td class="px-3 py-3">' +
          '<p class="font-bold text-slate-900">' +
          escapeHtml(tx.operator_name) +
          "</p>" +
          '<p class="text-[11px] text-slate-500">' +
          escapeHtml(roleBadgeLabel(tx.operator_type)) +
          (tx.vehicle_plate ? " • Placa: " + escapeHtml(tx.vehicle_plate) : "") +
          "</p>" +
          "</td>" +
          '<td class="whitespace-nowrap px-3 py-3 text-right font-extrabold ' +
          volClass +
          '">' +
          sign +
          escapeHtml(formatLiters(tx.volume_liters)) +
          "</td>" +
          '<td class="whitespace-nowrap px-3 py-3 text-right font-semibold text-slate-800">' +
          escapeHtml(formatLiters(tx.tank_final_level)) +
          "</td>" +
          '<td class="max-w-xs truncate px-3 py-3 text-slate-600" title="' +
          escapeHtml(tx.purpose || "") +
          '">' +
          escapeHtml(tx.purpose || "—") +
          "</td>" +
          '<td class="whitespace-nowrap px-3 py-3 text-center">' +
          '<button type="button" data-open-evidence="' +
          escapeHtml(evUrl) +
          '" data-ev-title="' +
          escapeHtml(tx.transaction_type + " • " + tx.operator_name) +
          '" data-ev-sub="' +
          escapeHtml(formatDateTime(tx.timestamp) + " • " + formatLiters(tx.volume_liters)) +
          '" data-ev-sha="' +
          escapeHtml(tx.evidence_sha256 || "") +
          '" class="rounded-lg bg-red-50 px-2.5 py-1 text-[11px] font-bold text-[#B81219] hover:bg-red-100">' +
          "Ver Foto" +
          "</button>" +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  async function loadAdminOperators() {
    try {
      const list = await global.GasoilAPI.adminListOperators();
      state.adminOperators = Array.isArray(list) ? list : [];
      renderAdminOperatorsTable();
    } catch (err) {
      showToast((err && err.message) || "Error al consultar cuentas.", "error");
    }
  }

  function renderAdminOperatorsTable() {
    const tbody = $("admin-users-tbody");
    if (!tbody) return;

    if (!state.adminOperators.length) {
      tbody.innerHTML =
        '<tr><td colspan="5" class="px-4 py-8 text-center text-xs text-slate-400">Sin cuentas registradas.</td></tr>';
      return;
    }

    const myId = state.operator ? state.operator.id : "";

    tbody.innerHTML = state.adminOperators
      .map((acc) => {
        const isSelf = acc.id === myId;
        const statusBadge = acc.is_active
          ? '<span class="inline-flex rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-bold text-emerald-800">ACTIVO</span>'
          : '<span class="inline-flex rounded-full bg-slate-200 px-2.5 py-0.5 text-[10px] font-bold text-slate-600">SUSPENDIDO</span>';

        const roleBadge =
          acc.role === "ADMINISTRADOR"
            ? "bg-red-50 text-[#B81219] border-red-200"
            : acc.role === "CHOFER"
            ? "bg-blue-50 text-blue-800 border-blue-200"
            : "bg-slate-100 text-slate-700 border-slate-200";

        return (
          '<tr class="hover:bg-slate-50/90">' +
          '<td class="px-3 py-3">' +
          '<p class="font-bold text-slate-900">' +
          escapeHtml(acc.full_name) +
          (isSelf
            ? ' <span class="ml-1 rounded bg-slate-900 px-1.5 py-0.5 text-[9px] font-bold text-white">TÚ</span>'
            : "") +
          "</p>" +
          '<p class="font-mono text-[11px] text-slate-500">@' +
          escapeHtml(acc.username) +
          "</p>" +
          "</td>" +
          '<td class="px-3 py-3">' +
          '<span class="inline-block rounded-md border px-2 py-0.5 text-[10px] font-bold ' +
          roleBadge +
          '">' +
          escapeHtml(roleBadgeLabel(acc.role)) +
          "</span>" +
          "</td>" +
          '<td class="px-3 py-3">' +
          statusBadge +
          "</td>" +
          '<td class="whitespace-nowrap px-3 py-3 text-slate-500">' +
          escapeHtml(formatDateTime(acc.created_at)) +
          "</td>" +
          '<td class="whitespace-nowrap px-3 py-3 text-right space-x-1.5">' +
          '<button type="button" data-edit-user="' +
          escapeHtml(acc.id) +
          '" class="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100">Editar</button>' +
          (isSelf
            ? ""
            : '<button type="button" data-toggle-user="' +
              escapeHtml(acc.id) +
              '" class="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100">' +
              (acc.is_active ? "Suspender" : "Activar") +
              "</button>" +
              '<button type="button" data-delete-user="' +
              escapeHtml(acc.id) +
              '" data-delete-username="' +
              escapeHtml(acc.username) +
              '" class="rounded-lg border border-red-200 bg-red-50 px-2.5 py-1 text-[11px] font-semibold text-red-700 hover:bg-red-100">Eliminar</button>') +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  // =========================================================================
  // 6. Modales (Evidencia HD y Edición de Usuario)
  // =========================================================================
  function openEvidenceModal(imgUrl, title, subtitle, sha) {
    const modal = $("evidence-modal");
    const imgEl = $("evidence-modal-img");
    const fallbackEl = $("evidence-modal-fallback");
    if (fallbackEl) fallbackEl.classList.add("hidden");
    imgEl.classList.remove("hidden");
    imgEl.src = imgUrl;
    $("evidence-modal-title").textContent = title || "Evidencia Fotográfica";
    $("evidence-modal-subtitle").textContent = subtitle || "";
    $("evidence-modal-sha").textContent = sha ? "SHA-256: " + sha : "";
    $("evidence-modal-open-tab").href = imgUrl;
    modal.classList.remove("hidden");
    modal.classList.add("flex");
  }

  function closeEvidenceModal() {
    const modal = $("evidence-modal");
    const imgEl = $("evidence-modal-img");
    const fallbackEl = $("evidence-modal-fallback");
    modal.classList.add("hidden");
    modal.classList.remove("flex");
    if (imgEl) {
      imgEl.removeAttribute("src");
      imgEl.classList.remove("hidden");
    }
    if (fallbackEl) fallbackEl.classList.add("hidden");
  }

  function openEditUserModal(userId) {
    const target = state.adminOperators.find((u) => u.id === userId);
    if (!target) return;

    $("edit-user-id").value = target.id;
    $("edit-user-username").value = "@" + target.username;
    $("edit-user-fullname").value = target.full_name;
    $("edit-user-role").value = target.role;
    $("edit-user-password").value = "";
    $("edit-user-error").classList.add("hidden");

    const modal = $("edit-user-modal");
    modal.classList.remove("hidden");
    modal.classList.add("flex");
  }

  function closeEditUserModal() {
    const modal = $("edit-user-modal");
    modal.classList.add("hidden");
    modal.classList.remove("flex");
  }

  // =========================================================================
  // 7. Enlace de Eventos e Inicialización
  // =========================================================================
  function bindEvents() {
    // Conectividad
    global.addEventListener("online", () => {
      updateNetworkIndicator();
      showToast("Conexión restablecida. Sincronizando datos...", "success");
      triggerBackgroundDrain();
      if (state.operator) refreshFieldData(true);
    });
    global.addEventListener("offline", () => {
      updateNetworkIndicator();
      showToast("Modo Offline activado. Las maniobras se guardarán en cola segura.", "warning");
    });

    // Fallback de carga en modal de evidencia HD
    const modalImg = $("evidence-modal-img");
    if (modalImg) {
      modalImg.addEventListener("error", () => {
        if (!modalImg.getAttribute("src")) return;
        modalImg.classList.add("hidden");
        const fallbackEl = $("evidence-modal-fallback");
        if (fallbackEl) fallbackEl.classList.remove("hidden");
      });
      modalImg.addEventListener("load", () => {
        modalImg.classList.remove("hidden");
        const fallbackEl = $("evidence-modal-fallback");
        if (fallbackEl) fallbackEl.classList.add("hidden");
      });
    }

    // Pestañas Login
    $("login-tab-operator").addEventListener("click", () => setLoginTab("operator"));
    $("login-tab-admin").addEventListener("click", () => setLoginTab("admin"));
    $("login-toggle-pw").addEventListener("click", () => {
      const inp = $("login-password");
      const nextType = inp.type === "password" ? "text" : "password";
      inp.type = nextType;
      $("login-toggle-pw").textContent = nextType === "password" ? "Mostrar" : "Ocultar";
    });

    // Submit Login
    $("login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = $("login-error-box");
      errBox.classList.add("hidden");

      const username = $("login-username").value.trim();
      const password = $("login-password").value;
      if (!username || !password) {
        errBox.textContent = "Ingrese su usuario corporativo y contraseña.";
        errBox.classList.remove("hidden");
        return;
      }

      const btn = $("login-submit-btn");
      btn.disabled = true;
      btn.textContent = "Validando credenciales...";

      try {
        const profile = await global.GasoilAPI.loginOperator(username, password);
        state.operator = profile;
        state.activeView =
          profile.role === "ADMINISTRADOR" && state.loginMode === "admin"
            ? "admin"
            : profile.role === "ADMINISTRADOR"
            ? "admin"
            : "operator";
        $("login-password").value = "";
        applyAuthenticatedView();
      } catch (err) {
        errBox.textContent =
          (err && err.message) || "No se pudo iniciar sesión. Verifique sus datos.";
        errBox.classList.remove("hidden");
      } finally {
        btn.disabled = false;
        btn.textContent = "Iniciar Sesión";
      }
    });

    // Conmutador Admin vs Campo y Logout
    $("nav-btn-admin-view").addEventListener("click", () => {
      state.activeView = "admin";
      renderActiveWorkspace();
    });
    $("nav-btn-field-view").addEventListener("click", () => {
      state.activeView = "operator";
      renderActiveWorkspace();
    });

    $("logout-btn").addEventListener("click", async () => {
      try {
        await global.GasoilAPI.logoutOperator();
      } catch (_) {
        // Ignorar errores de red al salir
      }
      showLoginScreen();
    });

    // Cola Offline
    $("sync-now-btn").addEventListener("click", () => triggerBackgroundDrain());
    $("sync-toggle-details-btn").addEventListener("click", async () => {
      state.queueExpanded = !state.queueExpanded;
      const summary = await global.GasoilOffline.getQueueSummary();
      renderQueueBanner(summary);
    });
    $("sync-queue-details").addEventListener("click", async (e) => {
      const retryBtn = e.target.closest("[data-queue-retry]");
      const removeBtn = e.target.closest("[data-queue-remove]");
      const retryKey = retryBtn && retryBtn.getAttribute("data-queue-retry");
      const removeKey = removeBtn && removeBtn.getAttribute("data-queue-remove");
      if (retryKey) {
        await global.GasoilOffline.retryDeadLetterItem(
          retryKey,
          global.GasoilAPI.submitTransaction,
          () => refreshFieldData(true)
        );
      } else if (removeKey) {
        await global.GasoilOffline.removeQueueItem(removeKey);
      }
    });

    // Formulario de Maniobra
    $("refresh-balance-btn").addEventListener("click", () => refreshFieldData(true));
    $("btn-type-carga").addEventListener("click", () => {
      const opRole = String((state.operator && state.operator.role) || "").trim().toUpperCase();
      if (opRole !== "ADMINISTRADOR" && opRole !== "CHOFER") {
        showTxFeedback("Los operadores internos solo pueden registrar descargas o traslados T2 → T1.", true);
        return;
      }
      setTransactionType("CARGA");
    });
    $("btn-type-descarga").addEventListener("click", () => setTransactionType("DESCARGA"));
    if ($("btn-type-traslado")) {
      $("btn-type-traslado").addEventListener("click", () => setTransactionType("TRASLADO"));
    }
    if ($("btn-tank-1")) $("btn-tank-1").addEventListener("click", () => setSelectedTank("TANQUE_1"));
    if ($("btn-tank-2")) $("btn-tank-2").addEventListener("click", () => setSelectedTank("TANQUE_2"));
    setSelectedTank(state.selectedTank || "TANQUE_1");
    $("tx-volume-liters").addEventListener("input", updateProjectedTankLevel);
    $("tx-tank-final-level").addEventListener("input", updateProjectedTankLevel);

    $("toggle-manual-tank-btn").addEventListener("click", () => {
      $("tx-manual-tank-wrapper").classList.toggle("hidden");
    });

    $("tx-evidence-input").addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      showTxFeedback("", false);

      try {
        const compressed = await global.GasoilOffline.compressEvidenceToWebP(file);
        if (state.previewObjectUrl) {
          URL.revokeObjectURL(state.previewObjectUrl);
        }
        state.compressedEvidence = compressed;
        state.previewObjectUrl = URL.createObjectURL(compressed.blob);
        $("tx-evidence-thumb").src = state.previewObjectUrl;
        $("tx-evidence-meta").textContent =
          compressed.fileName +
          " • " +
          Math.max(1, Math.round(compressed.compressedBytes / 1024)) +
          " KB (" +
          compressed.width +
          "x" +
          compressed.height +
          ")";
        $("tx-evidence-hash").textContent = "SHA-256: " + compressed.sha256Hex;
        $("tx-evidence-preview-box").classList.remove("hidden");
      } catch (err) {
        clearSelectedEvidence();
        showTxFeedback((err && err.message) || "Imagen inválida.", true);
      }
    });

    $("tx-evidence-clear-btn").addEventListener("click", clearSelectedEvidence);

    $("tx-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      showTxFeedback("", false);

      const operatorName = $("tx-operator-name").value.trim();
      const plate = $("tx-vehicle-plate").value.trim().toUpperCase();
      const volStr = $("tx-volume-liters").value.trim();
      const volNum = parseFloat(volStr);
      const manualTankStr = $("tx-tank-final-level").value.trim();
      const purpose = $("tx-purpose").value.trim();

      if (operatorName.length < 2 || operatorName.length > 100) {
        showTxFeedback("Indique el nombre y apellido del responsable (entre 2 y 100 caracteres).", true);
        return;
      }
      if (state.opType === "CHOFER") {
        if (!plate) {
          showTxFeedback("La placa del camión es obligatoria cuando el perfil es Chofer.", true);
          return;
        }
        if (!PLATE_REGEX.test(plate)) {
          showTxFeedback(
            "Formato de placa inválido. Use caracteres alfanuméricos y guiones (3 a 20 caracteres).",
            true
          );
          return;
        }
      }
      if (!Number.isFinite(volNum) || volNum <= 0 || volNum > MAX_VOLUME_LITERS) {
        showTxFeedback("Ingrese un volumen válido entre 0,01 y 99.999.999,99 litros.", true);
        return;
      }

      let manualTankVal = null;
      if (manualTankStr !== "") {
        const parsedManual = parseFloat(manualTankStr);
        if (!Number.isFinite(parsedManual) || parsedManual < 0 || parsedManual > MAX_VOLUME_LITERS) {
          showTxFeedback(
            "El nivel final medido en tanque debe estar entre 0,00 y 99.999.999,99 litros.",
            true
          );
          return;
        }
        manualTankVal = Number(parsedManual.toFixed(2));
      }

      const opRole = String((state.operator && state.operator.role) || "").trim().toUpperCase();
      const isOperatorOnly = opRole !== "ADMINISTRADOR" && opRole !== "CHOFER";
      if (state.txType === "CARGA" && isOperatorOnly) {
        showTxFeedback(
          "Los operadores internos no tienen permiso para registrar cargas de combustible.",
          true
        );
        return;
      }
      if (state.txType === "DESCARGA" && purpose.length < 3) {
        showTxFeedback("Indique el motivo de uso o destino para operaciones de DESCARGA.", true);
        return;
      }
      if (state.txType === "TRASLADO" && state.balance && state.balance.tanks) {
        const t2Avail = Number((state.balance.tanks.TANQUE_2 && state.balance.tanks.TANQUE_2.current_level_liters) || 0);
        const t1Avail = Number((state.balance.tanks.TANQUE_1 && state.balance.tanks.TANQUE_1.current_level_liters) || 0);
        if (volNum > t2Avail) {
          showTxFeedback(
            "Saldo insuficiente en Tanque 2 para trasladar " +
              formatLiters(volNum) +
              " (disponible: " +
              formatLiters(t2Avail) +
              ").",
            true
          );
          return;
        }
        if (t1Avail + volNum > TANK_1_CAPACITY_LITERS) {
          showTxFeedback(
            "El traslado excede la capacidad máxima del Tanque 1 (" +
              formatLiters(TANK_1_CAPACITY_LITERS) +
              ").",
            true
          );
          return;
        }
      }
      if (!state.compressedEvidence || !state.compressedEvidence.blob) {
        showTxFeedback("Debe tomar o adjuntar la fotografía de evidencia del contador.", true);
        return;
      }

      const dto = {
        transaction_type: state.txType,
        operator_type: state.opType,
        operator_name: operatorName,
        vehicle_plate: state.opType === "CHOFER" ? plate : null,
        volume_liters: Number(volNum.toFixed(2)),
        purpose: purpose || null,
        tank_final_level: state.txType === "TRASLADO" ? null : manualTankVal,
        tank_id: state.txType === "TRASLADO" ? "TANQUE_2" : (state.selectedTank || "TANQUE_1"),
        client_timestamp: new Date().toISOString(),
      };

      if (!state.pendingIdempotencyKey) {
        state.pendingIdempotencyKey = global.GasoilOffline.generateUUIDv7();
      }
      const idemKey = state.pendingIdempotencyKey;

      const submitBtn = $("tx-submit-btn");
      submitBtn.disabled = true;
      submitBtn.textContent = "Registrando maniobra...";

      try {
        if (navigator.onLine === false) {
          await global.GasoilOffline.enqueueOfflineTransaction(
            dto,
            state.compressedEvidence.blob,
            state.compressedEvidence.fileName,
            idemKey
          );
          state.pendingIdempotencyKey = null;
          resetTransactionFormInputs();
          showTxFeedback(
            "Sin red en patio: Maniobra resguardada en cola Offline cifrada. Se sincronizará automáticamente.",
            false
          );
          return;
        }

        await global.GasoilAPI.submitTransaction(
          dto,
          state.compressedEvidence.blob,
          idemKey,
          state.compressedEvidence.fileName
        );
        state.pendingIdempotencyKey = null;
        resetTransactionFormInputs();
        showTxFeedback("Maniobra registrada y auditada correctamente.", false);
        showToast("Maniobra de combustible registrada con éxito.", "success");
        await refreshFieldData(true);
      } catch (err) {
        if (err && (err.status === 0 || err.status >= 500 || err.status === 429)) {
          await global.GasoilOffline.enqueueOfflineTransaction(
            dto,
            state.compressedEvidence.blob,
            state.compressedEvidence.fileName,
            idemKey
          );
          state.pendingIdempotencyKey = null;
          resetTransactionFormInputs();
          showTxFeedback(
            "Inestabilidad de red detectada: Maniobra guardada en cola Offline para reintento automático.",
            false
          );
        } else {
          showTxFeedback((err && err.message) || "Error de validación en los datos.", true);
        }
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Registrar Movimiento";
      }
    });

    // Filtros e Historial
    let filterDebounce = null;
    $("filter-operator-name").addEventListener("input", () => {
      if (filterDebounce) clearTimeout(filterDebounce);
      filterDebounce = setTimeout(() => loadTransactionsPage(true), 320);
    });
    $("filter-tx-type").addEventListener("change", () => loadTransactionsPage(true));
    $("filter-op-type").addEventListener("change", () => loadTransactionsPage(true));
    if ($("filter-tank-id")) $("filter-tank-id").addEventListener("change", () => loadTransactionsPage(true));
    $("history-refresh-btn").addEventListener("click", () => refreshFieldData(true));
    $("history-load-more-btn").addEventListener("click", () => loadTransactionsPage(false));

    // Pestañas y Controles de Administración
    $("admin-tab-btn-movements").addEventListener("click", () => setAdminSubTab("movements"));
    $("admin-tab-btn-users").addEventListener("click", () => setAdminSubTab("users"));
    $("admin-tx-search").addEventListener("input", renderAdminTransactionsTable);
    $("admin-tx-type-filter").addEventListener("change", renderAdminTransactionsTable);
    if ($("admin-tx-tank-filter")) $("admin-tx-tank-filter").addEventListener("change", renderAdminTransactionsTable);
    $("admin-refresh-tx-btn").addEventListener("click", () => {
      loadBalance();
      loadAdminTransactions();
    });
    $("admin-refresh-users-btn").addEventListener("click", loadAdminOperators);

    // Crear Cuenta (Admin)
    $("admin-create-user-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fb = $("admin-user-feedback");
      fb.classList.add("hidden");

      const fullName = $("new-user-fullname").value.trim();
      const username = $("new-user-username").value.trim().toLowerCase();
      const role = $("new-user-role").value;
      const password = $("new-user-password").value;

      const btn = $("admin-create-user-btn");
      btn.disabled = true;

      try {
        await global.GasoilAPI.adminCreateOperator({
          full_name: fullName,
          username,
          role,
          password,
        });
        $("admin-create-user-form").reset();
        fb.className =
          "rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800";
        fb.textContent = "Cuenta @" + username + " creada y activada.";
        fb.classList.remove("hidden");
        showToast("Nueva cuenta registrada exitosamente.", "success");
        await loadAdminOperators();
      } catch (err) {
        fb.className =
          "rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700";
        fb.textContent = (err && err.message) || "No se pudo crear la cuenta.";
        fb.classList.remove("hidden");
      } finally {
        btn.disabled = false;
      }
    });

    // Acciones en Tabla de Usuarios (Editar / Suspender / Eliminar)
    $("admin-users-tbody").addEventListener("click", async (e) => {
      const btn = e.target.closest("button");
      if (!btn) return;

      const editId = btn.getAttribute("data-edit-user");
      const toggleId = btn.getAttribute("data-toggle-user");
      const deleteId = btn.getAttribute("data-delete-user");
      const deleteUsername = btn.getAttribute("data-delete-username");

      if (editId) {
        openEditUserModal(editId);
        return;
      }
      if (toggleId) {
        try {
          await global.GasoilAPI.adminToggleOperator(toggleId);
          showToast("Estado de la cuenta actualizado.", "success");
          await loadAdminOperators();
        } catch (err) {
          showToast((err && err.message) || "No se pudo cambiar el estado.", "error");
        }
        return;
      }
      if (deleteId) {
        const ok = global.confirm(
          "¿Confirma eliminar definitivamente la cuenta @" +
            (deleteUsername || "") +
            "? Las maniobras históricas registradas conservarán su trazabilidad inmutable."
        );
        if (!ok) return;
        try {
          await global.GasoilAPI.adminDeleteOperator(deleteId);
          showToast("Cuenta eliminada del directorio.", "success");
          await loadAdminOperators();
        } catch (err) {
          showToast((err && err.message) || "No se pudo eliminar la cuenta.", "error");
        }
      }
    });

    // Guardar Edición de Usuario
    $("edit-user-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = $("edit-user-error");
      errBox.classList.add("hidden");

      const id = $("edit-user-id").value;
      const fullName = $("edit-user-fullname").value.trim();
      const role = $("edit-user-role").value;
      const pw = $("edit-user-password").value.trim();

      const payload = { full_name: fullName, role };
      if (pw) payload.password = pw;

      const saveBtn = $("edit-user-save-btn");
      saveBtn.disabled = true;

      try {
        await global.GasoilAPI.adminUpdateOperator(id, payload);
        closeEditUserModal();
        showToast("Datos de la cuenta actualizados correctamente.", "success");
        await loadAdminOperators();
      } catch (err) {
        errBox.textContent = (err && err.message) || "Error al actualizar cuenta.";
        errBox.classList.remove("hidden");
      } finally {
        saveBtn.disabled = false;
      }
    });

    // Delegación Global para abrir Modal de Evidencia HD
    document.addEventListener("click", (e) => {
      const evBtn = e.target.closest("[data-open-evidence]");
      if (evBtn) {
        openEvidenceModal(
          evBtn.getAttribute("data-open-evidence"),
          evBtn.getAttribute("data-ev-title"),
          evBtn.getAttribute("data-ev-sub"),
          evBtn.getAttribute("data-ev-sha")
        );
      }
    });

    // Cierre de Modales
    $("evidence-modal-close").addEventListener("click", closeEvidenceModal);
    $("evidence-modal").addEventListener("click", (e) => {
      if (e.target === $("evidence-modal")) closeEvidenceModal();
    });

    $("edit-user-modal-close").addEventListener("click", closeEditUserModal);
    $("edit-user-cancel-btn").addEventListener("click", closeEditUserModal);
    $("edit-user-modal").addEventListener("click", (e) => {
      if (e.target === $("edit-user-modal")) closeEditUserModal();
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeEvidenceModal();
        closeEditUserModal();
      }
    });
  }

  function resetTransactionFormInputs() {
    $("tx-volume-liters").value = "";
    $("tx-vehicle-plate").value = "";
    $("tx-purpose").value = "";
    $("tx-tank-final-level").value = "";
    clearSelectedEvidence();
    if (state.txType !== "TRASLADO") {
      setSelectedTank("TANQUE_1");
    }
    updateProjectedTankLevel();
  }

  function registerPWAWorker() {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker
      .register("/sw.js")
      .then(() => {
        navigator.serviceWorker.addEventListener("message", (event) => {
          if (event.data && event.data.type === "BACKGROUND_SYNC_TRIGGER") {
            triggerBackgroundDrain();
          }
        });
      })
      .catch(() => undefined);
  }

  async function bootstrap() {
    updateNetworkIndicator();
    bindEvents();
    registerPWAWorker();

    if (global.GasoilOffline) {
      global.GasoilOffline.subscribeQueue(renderQueueBanner);
    }

    try {
      const profile = await global.GasoilAPI.getCurrentOperator();
      state.operator = profile;
      state.activeView = profile.role === "ADMINISTRADOR" ? "admin" : "operator";
      applyAuthenticatedView();
    } catch (_) {
      showLoginScreen();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrap);
  } else {
    bootstrap();
  }
})(window);

