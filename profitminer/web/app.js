(() => {
  "use strict";

  let latestData = null;
  let configFormDirty = false;
  let pollTimer = null;

  const $ = (id) => document.getElementById(id);

  function fmtEur(val, decimals = 2) {
    const num = Number(val || 0);
    return `${num.toFixed(decimals).replace(".", ",")} €`;
  }

  function fmtPrice(val) {
    const num = Number(val || 0);
    if (num >= 10) return fmtEur(num, 2);
    if (num >= 0.1) return fmtEur(num, 4);
    if (num >= 0.0001) return fmtEur(num, 6);
    return `${num.toExponential(2)} €`;
  }

  function fmtCoins(val) {
    const num = Number(val || 0);
    if (num >= 1000) return num.toFixed(0);
    if (num >= 10) return num.toFixed(2).replace(".", ",");
    if (num >= 0.01) return num.toFixed(4).replace(".", ",");
    return num.toFixed(6).replace(".", ",");
  }

  function fmtNum(val, decimals = 1) {
    return Number(val || 0).toFixed(decimals).replace(".", ",");
  }

  function fmtUptime(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    if (h > 0) return `${h}h ${m}m`;
    if (m > 0) return `${m}m ${r}s`;
    return `${r}s`;
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(el._hideTimer);
    el._hideTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  async function apiRequest(path, method = "GET", body = null) {
    const opts = { method, headers: {} };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(path, opts);
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  function statePresentation(state, dryRun) {
    switch (state) {
      case "RUNNING":
        return {
          cls: "state-running",
          label: dryRun ? "Aktiv (Trockenlauf)" : "Mining aktiv",
          tag: dryRun ? "Trockenlauf" : "Live-Mining",
        };
      case "PAUSED_THERMAL":
        return { cls: "state-error", label: "Pausiert (Temperatur)", tag: "Überhitzung" };
      case "WAITING_SETUP":
        return { cls: "state-error", label: "Setup erforderlich", tag: "Aktion nötig" };
      default:
        return { cls: "state-stopped", label: "Gestoppt", tag: "Bereit" };
    }
  }

  function renderHeaderAndKpis(data) {
    const st = statePresentation(data.state, data.dry_run);
    const chip = $("state-indicator");
    chip.className = `state-chip ${st.cls}`;
    $("state-label").textContent = st.label;

    $("decision-tag").textContent = st.tag;
    $("decision-text").textContent = data.reason || "";

    const mSrc = data.market?.source === "live"
      ? "Live (CoinGecko + WhatToMine)"
      : data.market?.source === "partial"
        ? "Teilweise Live"
        : "Offline-Schätzung";
    $("market-source-badge").textContent = `Markt: ${mSrc}`;
    if (data.payout) {
      $("payout-badge").textContent = `Auszahlung: ${data.payout.label}${data.payout.wallet_valid ? " ✓" : " (Wallet fehlt)"}`;
    }

    const stratLabel = data.config.pinned_coin
      ? `Fixiert: ${data.config.pinned_coin}`
      : data.config.strategy === "rotate"
        ? `Rotation (${data.config.rotation_interval_minutes} Min.)`
        : "Max. Gewinn (Auto-Switch)";
    $("strategy-badge").textContent = `Strategie: ${stratLabel}`;

    $("toggle-dry-run").checked = Boolean(data.config.dry_run);
    $("mode-label").textContent = data.config.dry_run ? "Trockenlauf" : "Live-Modus";

    const btnStartStop = $("btn-start-stop");
    if (data.enabled) {
      btnStartStop.textContent = "Mining stoppen";
      btnStartStop.className = "btn btn-danger";
    } else {
      btnStartStop.textContent = "Mining starten";
      btnStartStop.className = "btn btn-primary";
    }

    const focusCoin = data.active_coin || data.best_coin;
    const isRunning = data.state === "RUNNING" && data.active_coin;
    const m = data.miner || {};

    const sessionShares = Number(m.total_session_shares ?? m.accepted_shares ?? 0);
    const activeShares = Number(m.accepted_shares || 0);
    const rejShares = Number(m.rejected_shares || 0);
    const spm = Number(m.shares_per_minute || 0);
    const diff = Number(m.current_difficulty || 0);
    const portMode = (data.config.share_port_mode || "low_diff").toLowerCase();
    const portLabel = portMode === "low_diff" ? "Low-Diff :13333" : (portMode === "ssl_443" ? "SSL :443" : "Port :3333");

    const sharesEl = $("kpi-shares-total");
    if (sharesEl) {
      sharesEl.innerHTML = `${sessionShares}<span class="kpi-unit">Shares</span>`;
      const totalTried = activeShares + rejShares;
      const accRatio = totalTried > 0 ? `${fmtNum((activeShares / totalTried) * 100, 1)} % OK` : portLabel;
      const diffPart = diff > 0 ? ` · Diff ${diff.toLocaleString("de-DE")}` : "";
      $("kpi-shares-rate").textContent = isRunning
        ? `${fmtNum(spm, 2)} Shares/Min · ${accRatio}${diffPart}`
        : `Bereit · ${portLabel} · ${(data.config.performance_mode || "max_shares") === "max_shares" ? "Turbo 100%" : "Balanced"}`;
    }

    const netDay = focusCoin ? focusCoin.net_eur_day : 0;
    const netMonth = focusCoin ? focusCoin.net_eur_month : 0;

    const netEl = $("kpi-net-day");
    netEl.innerHTML = `${fmtEur(netDay)}<span class="kpi-unit">/Tag</span>`;
    netEl.className = `kpi-value mono ${netDay > 0 ? "val-positive" : ""}`;
    $("kpi-net-month").textContent = `${fmtEur(netMonth)} / Monat ${isRunning ? "(aktiv)" : "(Top-Coin)"}`;

    if (focusCoin) {
      $("kpi-coins-day").textContent = `${fmtCoins(focusCoin.coins_per_day)} ${focusCoin.symbol}`;
      $("kpi-coin-price").textContent = `Kurs: ${fmtPrice(focusCoin.price_eur)} · Gebühr: ${fmtNum(focusCoin.pool_fee_pct + focusCoin.dev_fee_pct, 1)} %`;
    } else {
      $("kpi-coins-day").textContent = "–";
      $("kpi-coin-price").textContent = "Keine Hardware aktiv";
    }

    if (isRunning) {
      const hr = m.live_hashrate_display || data.active_coin.hashrate_display;
      $("kpi-active-coin").textContent = `${data.active_coin.symbol} · ${data.active_coin.algorithm}`;
      $("kpi-hashrate").textContent = `${fmtNum(hr, 2)} ${data.active_coin.unit_label} · ${m.miner_name} · ${fmtUptime(m.uptime_seconds)} · ${activeShares}/${activeShares + rejShares} OK`;
    } else if (data.best_coin) {
      $("kpi-active-coin").textContent = `Top: ${data.best_coin.symbol} (${data.best_coin.algorithm})`;
      $("kpi-hashrate").textContent = `${fmtNum(data.best_coin.hashrate_display, 2)} ${data.best_coin.unit_label} · Engine: ${data.best_coin.recommended_miner}`;
    } else {
      $("kpi-active-coin").textContent = "Keine Hardware";
      $("kpi-hashrate").textContent = "Wähle ein GPU-Profil oder aktiviere CPU-Mining";
    }

    const maxTemp = Math.max(data.hardware.max_gpu_temp_c || 0, data.hardware.cpu.temperature_c || 0);
    const tempMain = $("kpi-temp-main");
    tempMain.textContent = maxTemp > 0 ? `${fmtNum(maxTemp, 1)} °C` : "OK";
    tempMain.className = `kpi-value mono ${maxTemp >= data.config.max_gpu_temp_c ? "val-negative" : maxTemp >= data.config.max_gpu_temp_c - 6 ? "val-warning" : "val-positive"}`;
    $("kpi-temp-sub").textContent = `Limit: ${data.config.max_gpu_temp_c} °C GPU / ${data.config.max_cpu_temp_c} °C CPU`;
  }

  function renderQuickControls(data) {
    const portSel = $("quick-share-port");
    if (portSel && document.activeElement !== portSel) {
      portSel.value = data.config.share_port_mode || "low_diff";
    }
    const stratSel = $("select-strategy");
    if (document.activeElement !== stratSel) {
      stratSel.value = data.config.strategy || "max_profit";
    }
    const rotInput = $("quick-rotation-min");
    if (document.activeElement !== rotInput) {
      rotInput.value = data.config.rotation_interval_minutes || 60;
    }
    $("rotation-interval-wrap").style.display = stratSel.value === "rotate" ? "flex" : "none";

    const sel = $("select-gpu-profile");
    if (sel.options.length === 0) {
      const autoOpt = document.createElement("option");
      autoOpt.value = "auto";
      autoOpt.textContent = "Auto (Lokale Linux-GPUs)";
      sel.appendChild(autoOpt);
      for (const p of data.gpu_profiles) {
        const opt = document.createElement("option");
        opt.value = p.id;
        opt.textContent = `${p.name} (${p.vram_gb} GB)`;
        sel.appendChild(opt);
      }
    }
    if (document.activeElement !== sel) {
      sel.value = data.config.manual_gpu_profile || "auto";
    }
    const countInput = $("input-gpu-count");
    if (document.activeElement !== countInput) {
      countInput.value = data.config.manual_gpu_count || 1;
    }
    $("gpu-count-wrap").style.display = sel.value === "auto" ? "none" : "flex";
  }

  function renderCoinTable(data) {
    const tbody = $("coin-table-body");
    const activeSym = data.active_coin && data.state === "RUNNING" ? data.active_coin.symbol : "";
    const pinned = (data.config.pinned_coin || "").toUpperCase();

    if (!data.coins || data.coins.length === 0) {
      tbody.innerHTML = '<tr><td colspan="9" class="empty-cell">Keine Coins verfügbar.</td></tr>';
      return;
    }

    tbody.innerHTML = "";
    for (const coin of data.coins) {
      const tr = document.createElement("tr");
      if (coin.symbol === activeSym) tr.classList.add("row-active");
      if (coin.disabled) tr.classList.add("row-disabled");

      const isPinned = pinned === coin.symbol;

      tr.innerHTML = `
        <td>
          <div class="coin-cell">
            <span class="coin-symbol">${coin.symbol}</span>
            <span class="coin-name">${coin.name}</span>
            <span class="device-tag">${coin.device_type}</span>
          </div>
        </td>
        <td>${coin.algorithm}</td>
        <td class="mono">${coin.recommended_miner}</td>
        <td class="num">${fmtNum(coin.hashrate_display, 2)} ${coin.unit_label}</td>
        <td class="num">${fmtCoins(coin.coins_per_day)}</td>
        <td class="num">${fmtPrice(coin.price_eur)}</td>
        <td class="num ${coin.net_eur_day > 0 ? "val-positive" : ""}"><strong>${fmtEur(coin.net_eur_day)}</strong></td>
        <td class="num ${coin.net_eur_month > 0 ? "val-positive" : ""}">${fmtEur(coin.net_eur_month)}</td>
        <td class="actions-col">
          <div class="row-actions">
            <button type="button" class="btn-mini ${isPinned ? "active" : ""}" data-pin="${coin.symbol}">
              ${isPinned ? "Fixiert" : "Fixieren"}
            </button>
            <button type="button" class="btn-mini" data-toggle-coin="${coin.symbol}">
              ${coin.disabled ? "Aktivieren" : "Sperren"}
            </button>
          </div>
        </td>
      `;
      tbody.appendChild(tr);
    }
  }

  function renderHardware(data) {
    const container = $("hardware-list");
    container.innerHTML = "";

    const gpus = data.hardware.gpus || [];
    if (gpus.length === 0) {
      const empty = document.createElement("div");
      empty.className = "hw-item";
      empty.innerHTML = `
        <div class="hw-top">
          <span class="hw-name">Keine lokale NVIDIA/AMD GPU erkannt</span>
          <span class="hw-badge">Auto-Scan</span>
        </div>
        <div class="hw-metrics">
          <span>Wähle oben ein GPU-Profil (z. B. RTX 4070 oder RX 7800 XT) zum Testen oder aktiviere CPU-Mining.</span>
        </div>
      `;
      container.appendChild(empty);
    } else {
      for (const gpu of gpus) {
        const div = document.createElement("div");
        div.className = "hw-item";
        const util = Math.max(0, Math.min(100, Number(gpu.utilization_pct || 0)));
        div.innerHTML = `
          <div class="hw-top">
            <span class="hw-name">GPU #${gpu.index} · ${gpu.name}</span>
            <span class="hw-badge">${gpu.vendor.toUpperCase()} · ${Math.round(gpu.vram_mb / 1024)} GB${gpu.simulated ? " · Profil" : ""}</span>
          </div>
          <div class="hw-metrics">
            <span>Temp: ${fmtNum(gpu.temperature_c, 1)} °C</span>
            <span>Lüfter: ${Math.round(gpu.fan_pct)} %</span>
            <span>Last: ${Math.round(util)} %</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width:${util}%"></div></div>
        `;
        container.appendChild(div);
      }
    }

    const cpu = data.hardware.cpu;
    const cpuDiv = document.createElement("div");
    cpuDiv.className = "hw-item";
    cpuDiv.innerHTML = `
      <div class="hw-top">
        <span class="hw-name">CPU · ${cpu.model}</span>
        <span class="hw-badge">${cpu.logical_cores} Threads</span>
      </div>
      <div class="hw-metrics">
        <span>Load (1m): ${fmtNum(cpu.load_1m, 2)}</span>
        <span>Temp: ${cpu.temperature_c > 0 ? fmtNum(cpu.temperature_c, 1) + " °C" : "k. A."}</span>
        <span>CPU-Mining: ${data.config.enable_cpu_mining ? "Aktiv" : "Deaktiviert"}</span>
      </div>
    `;
    container.appendChild(cpuDiv);
  }

  function renderChart(history) {
    const svg = $("history-chart");
    const width = 560;
    const height = 210;
    const padL = 48;
    const padR = 14;
    const padT = 16;
    const padB = 24;

    if (!history || history.length < 2) {
      svg.innerHTML = `
        <text x="${width / 2}" y="${height / 2}" fill="#6c788b" font-size="12" text-anchor="middle" font-family="Inter, sans-serif">
          Verlaufsdaten werden aufgezeichnet, sobald das Mining läuft.
        </text>
      `;
      return;
    }

    const vals = [];
    for (const pt of history) {
      vals.push(pt.net_eur_day, pt.gross_eur_day, 0);
    }
    const minV = Math.min(0, ...vals);
    const maxV = Math.max(...vals, minV + 0.25);
    const span = maxV - minV || 1;

    const plotW = width - padL - padR;
    const plotH = height - padT - padB;
    const xAt = (i) => padL + (i / (history.length - 1)) * plotW;
    const yAt = (v) => padT + (1 - (v - minV) / span) * plotH;

    const pathFor = (key) =>
      history.map((pt, i) => `${i === 0 ? "M" : "L"}${xAt(i).toFixed(1)},${yAt(pt[key]).toFixed(1)}`).join(" ");

    const zeroY = yAt(0).toFixed(1);
    const topLabel = `${maxV.toFixed(2)} €`;
    const botLabel = `${minV.toFixed(2)} €`;

    svg.innerHTML = `
      <line x1="${padL}" y1="${zeroY}" x2="${width - padR}" y2="${zeroY}" stroke="rgba(255,255,255,0.16)" stroke-dasharray="4 4" />
      <text x="${padL - 6}" y="${padT + 8}" fill="#6c788b" font-size="10" text-anchor="end" font-family="JetBrains Mono, monospace">${topLabel}</text>
      <text x="${padL - 6}" y="${height - padB}" fill="#6c788b" font-size="10" text-anchor="end" font-family="JetBrains Mono, monospace">${botLabel}</text>
      <path d="${pathFor("gross_eur_day")}" fill="none" stroke="#38bdf8" stroke-width="1.7" stroke-dasharray="3 3" opacity="0.8" />
      <path d="${pathFor("net_eur_day")}" fill="none" stroke="#34d399" stroke-width="2.4" />
    `;
  }

  function renderConfigForm(data) {
    if (configFormDirty) return;
    const c = data.config;
    $("cfg-payout-mode").value = c.payout_mode || "btc";
    $("cfg-payout-provider").value = c.payout_provider || "unmineable";
    $("cfg-btc-wallet").value = c.btc_wallet || "";
    $("cfg-eth-wallet").value = c.eth_wallet || "";

    const msgEl = $("payout-validation-msg");
    if (data.payout) {
      msgEl.textContent = data.payout.wallet_valid
        ? `Bereit für Live-Auszahlung: ${data.payout.label} · Pool: ${data.payout.pool_url}`
        : `Hinweis: ${data.payout.error || "Bitte gültige BTC- oder ETH-Wallet eintragen."}`;
      msgEl.className = `panel-desc ${data.payout.wallet_valid ? "val-positive" : "val-warning"}`;
    }

    $("cfg-share-port-mode").value = c.share_port_mode || "low_diff";
    $("cfg-performance-mode").value = c.performance_mode || "max_shares";
    $("cfg-cpu-threads-pct").value = c.cpu_threads_pct ?? 100;
    $("cfg-strategy").value = c.strategy || "max_profit";
    $("cfg-rotation-min").value = c.rotation_interval_minutes || 60;
    $("cfg-margin").value = c.min_switch_margin_pct;
    $("cfg-dwell").value = c.min_dwell_seconds;
    $("cfg-max-gpu-temp").value = c.max_gpu_temp_c;
    $("cfg-max-cpu-temp").value = c.max_cpu_temp_c;
    $("cfg-worker").value = c.worker_name;
    $("cfg-refresh-sec").value = c.refresh_interval_seconds;
    $("cfg-enable-gpu").checked = Boolean(c.enable_gpu_mining);
    $("cfg-enable-cpu").checked = Boolean(c.enable_cpu_mining);
    $("cfg-auto-switch").checked = Boolean(c.auto_switch);

    const tbody = $("wallets-table-body");
    tbody.innerHTML = "";
    for (const coin of data.coins) {
      const sym = coin.symbol;
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><span class="coin-symbol">${sym}</span> <span class="coin-name">${coin.name}</span></td>
        <td>${coin.algorithm}</td>
        <td><input class="table-input" data-wallet="${sym}" type="text" placeholder="Deine ${sym}-Wallet-Adresse" value="${(c.wallets[sym] || "").replace(/"/g, "&quot;")}" /></td>
        <td><input class="table-input" data-pool="${sym}" type="text" value="${(c.pools[sym] || "").replace(/"/g, "&quot;")}" /></td>
        <td class="num"><input class="table-input fee-input" data-fee="${sym}" type="number" step="0.1" min="0" max="15" value="${Number(c.pool_fees_pct[sym] ?? coin.pool_fee_pct)}" /></td>
      `;
      tbody.appendChild(tr);
    }
  }

  function renderMinersAndConsole(data) {
    const grid = $("miners-grid");
    grid.innerHTML = "";
    const installing = Boolean(data.installing_miners);
    const btnAll = $("btn-install-all-miners");
    if (btnAll) {
      btnAll.disabled = installing;
      btnAll.textContent = installing ? "Installation läuft…" : "Alle 5 Miner installieren";
    }

    for (const [name, binPath] of Object.entries(data.installed_miners || {})) {
      const card = document.createElement("div");
      card.className = "miner-card";
      card.innerHTML = `
        <div class="miner-name">${name}</div>
        <div class="miner-status ${binPath ? "val-positive" : "val-warning"}">
          ${binPath ? "Installiert ✓" : (installing ? "Wird geladen…" : "Nicht installiert")}
        </div>
        <div class="miner-path">${binPath || ""}</div>
        ${!binPath ? `<button type="button" class="btn-mini" style="margin-top:8px;" data-install-miner="${name}" ${installing ? "disabled" : ""}>Installieren</button>` : ""}
      `;
      grid.appendChild(card);
    }

    $("command-preview-text").textContent = data.miner?.command_preview
      ? `Befehl: ${data.miner.command_preview}`
      : "Kein aktiver Miner-Befehl.";

    const consoleBox = $("console-output");
    consoleBox.textContent = (data.logs && data.logs.length)
      ? data.logs.join("\n")
      : "Noch keine Konsolenausgabe. Starte ProfitMiner, um Logs zu sehen.";
    consoleBox.scrollTop = consoleBox.scrollHeight;

    const evList = $("events-list");
    evList.innerHTML = "";
    const events = data.events || [];
    if (events.length === 0) {
      evList.innerHTML = '<div class="event-row">Noch keine Ereignisse protokolliert.</div>';
      return;
    }
    for (const ev of events) {
      const dt = new Date(ev.ts * 1000).toLocaleTimeString("de-DE");
      const row = document.createElement("div");
      row.className = `event-row event-${ev.level || "info"}`;
      row.innerHTML = `
        <div class="event-head">
          <span class="event-cat">${(ev.category || "info").toUpperCase()}</span>
          <span>${dt}</span>
        </div>
        <div>${ev.message}</div>
      `;
      evList.appendChild(row);
    }
  }

  function renderWalletBalances(data) {
    const bal = data.balances;
    const grid = $("wallet-balances-grid");
    if (!grid || !bal) return;

    const totalEur = Number(bal.combined_total_eur || 0);
    const totalEl = $("wallet-combined-eur");
    totalEl.textContent = totalEur > 0 && totalEur < 0.01 ? fmtEur(totalEur, 4) : fmtEur(totalEur, 2);

    const btnRefresh = $("btn-refresh-balances");
    if (btnRefresh) {
      btnRefresh.disabled = Boolean(bal.fetching);
      btnRefresh.textContent = bal.fetching ? "Prüfe Live…" : "Guthaben aktualisieren";
    }

    const bothConfigured = Boolean(bal.btc?.configured && bal.eth?.configured);
    const btnQuickGen = $("btn-quick-gen-wallets");
    if (btnQuickGen) {
      btnQuickGen.style.display = bothConfigured ? "none" : "inline-flex";
    }

    const metaEl = $("wallet-balance-meta");
    if (bal.updated_at > 0) {
      const dt = new Date(bal.updated_at * 1000).toLocaleTimeString("de-DE");
      metaEl.textContent = `Live synchronisiert um ${dt} · BTC-Kurs: ${fmtEur(bal.btc?.price_eur || 0, 0)} · ETH-Kurs: ${fmtEur(bal.eth?.price_eur || 0, 0)}`;
    } else if (!bal.btc?.configured && !bal.eth?.configured) {
      metaEl.textContent = "Noch keine BTC- oder ETH-Wallet hinterlegt – klicke rechts auf „BTC & ETH Wallets erstellen“.";
    } else {
      metaEl.textContent = "Rufe Live-Blockchain- & Pool-Guthaben ab…";
    }

    const activeMode = (data.config?.payout_mode || "btc").toLowerCase();
    const entries = [
      { key: "btc", sym: "BTC", title: "Bitcoin (SegWit)", decimals: 8, info: bal.btc },
      { key: "eth", sym: "ETH", title: "Ethereum (Mainnet)", decimals: 6, info: bal.eth },
    ];

    grid.innerHTML = "";
    for (const item of entries) {
      const w = item.info || {};
      const isTarget = activeMode === item.key;
      const card = document.createElement("div");
      card.className = `wallet-card ${isTarget ? "wallet-active-payout" : ""}`;

      if (!w.configured) {
        card.innerHTML = `
          <div class="wallet-head">
            <div class="wallet-title">
              <span class="coin-symbol">${item.sym}</span>
              <span>${item.title}</span>
              ${isTarget ? '<span class="device-tag" style="color:var(--accent-primary);">Aktives Ziel</span>' : ""}
            </div>
            <span class="wallet-eur-total text-muted">0,00 €</span>
          </div>
          <div class="panel-desc">Keine gültige ${item.sym}-Adresse hinterlegt. Erstelle lokal neue Wallets oder trage deine Adresse unter „BTC/ETH Auszahlung“ ein.</div>
        `;
        grid.appendChild(card);
        continue;
      }

      const onchainStr = `${Number(w.onchain || 0).toFixed(item.decimals).replace(".", ",")} ${item.sym}`;
      const pendingVal = Number(w.pending || 0);
      const pendingStr = pendingVal !== 0
        ? `Unbestätigt: ${pendingVal > 0 ? "+" : ""}${pendingVal.toFixed(item.decimals).replace(".", ",")} ${item.sym}`
        : (item.key === "btc" ? `${w.tx_count || 0} On-Chain TXs` : "Mainnet verifiziert ✓");

      const unpaidStr = `${Number(w.pool_unpaid || 0).toFixed(item.decimals).replace(".", ",")} ${item.sym}`;
      const threshStr = `${Number(w.pool_threshold || 0).toFixed(item.key === "btc" ? 5 : 4).replace(".", ",")} ${item.sym}`;
      const prog = Math.max(0, Math.min(100, Number(w.pool_progress_pct || 0)));
      const eurVal = Number(w.total_eur || 0);
      const eurDisp = eurVal > 0 && eurVal < 0.01 ? fmtEur(eurVal, 4) : fmtEur(eurVal, 2);
      const safeAddr = String(w.address || "");

      card.innerHTML = `
        <div class="wallet-head">
          <div class="wallet-title">
            <span class="coin-symbol">${item.sym}</span>
            <span>${item.title}</span>
            ${isTarget ? '<span class="device-tag" style="color:var(--accent-primary);">Aktives Ziel</span>' : ""}
          </div>
          <span class="wallet-eur-total ${eurVal > 0 ? "val-positive" : ""}">${eurDisp}</span>
        </div>

        <div class="wallet-addr-row">
          <span class="wallet-addr-text" title="${safeAddr}">${safeAddr}</span>
          <div class="wallet-links">
            <button type="button" class="btn-mini" data-copy-addr="${safeAddr}">Kopieren</button>
            ${w.explorer_url ? `<a class="wallet-link" href="${w.explorer_url}" target="_blank" rel="noopener noreferrer">Blockchain ↗</a>` : ""}
            ${w.pool_dashboard_url ? `<a class="wallet-link" href="${w.pool_dashboard_url}" target="_blank" rel="noopener noreferrer">Pool ↗</a>` : ""}
          </div>
        </div>

        <div class="wallet-stats-row">
          <div class="wallet-stat-box">
            <div class="wallet-stat-label">Wallet-Guthaben (On-Chain)</div>
            <div class="wallet-stat-val">${onchainStr}</div>
            <div class="wallet-stat-sub">${pendingStr}</div>
          </div>
          <div class="wallet-stat-box">
            <div class="wallet-stat-label">Pool-Guthaben (Live-Mining)</div>
            <div class="wallet-stat-val">${unpaidStr}</div>
            <div class="wallet-stat-sub">Auszahlung ab ${threshStr} (${fmtNum(prog, 1)} %)</div>
          </div>
        </div>

        <div class="bar-track" title="Fortschritt bis zur automatischen Pool-Auszahlung (${fmtNum(prog, 1)} %)">
          <div class="bar-fill" style="width:${prog}%"></div>
        </div>
      `;
      grid.appendChild(card);
    }
  }

  function renderAll(data) {
    latestData = data;
    renderHeaderAndKpis(data);
    renderWalletBalances(data);
    renderQuickControls(data);
    renderCoinTable(data);
    renderHardware(data);
    renderChart(data.history || []);
    renderConfigForm(data);
    renderMinersAndConsole(data);
  }

  async function refreshStatus() {
    try {
      const data = await apiRequest("/api/status");
      renderAll(data);
    } catch (err) {
      console.error("Status-Fehler:", err);
    }
  }

  async function patchConfig(patch, toastMsg) {
    try {
      const data = await apiRequest("/api/config", "POST", patch);
      configFormDirty = false;
      renderAll(data);
      if (toastMsg) showToast(toastMsg);
    } catch (err) {
      showToast(`Fehler: ${err.message}`);
    }
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tab;
        document.querySelectorAll(".tab-btn").forEach((b) => {
          b.classList.toggle("active", b === btn);
          b.setAttribute("aria-selected", b === btn ? "true" : "false");
        });
        document.querySelectorAll(".tab-panel").forEach((panel) => {
          panel.classList.toggle("active", panel.id === `tab-${target}`);
        });
      });
    });

    $("btn-start-stop").addEventListener("click", async () => {
      if (!latestData) return;
      try {
        const endpoint = latestData.enabled ? "/api/stop" : "/api/start";
        const data = await apiRequest(endpoint, "POST", {});
        renderAll(data);
        showToast(data.enabled ? "Multi-Coin Mining gestartet." : "Mining gestoppt.");
      } catch (err) {
        showToast(`Fehler: ${err.message}`);
      }
    });

    $("btn-rotate-next").addEventListener("click", async () => {
      try {
        const data = await apiRequest("/api/rotate-next", "POST", {});
        renderAll(data);
        const sym = data.active_coin ? data.active_coin.symbol : "nächster Coin";
        showToast(`Gewechselt auf ${sym}.`);
      } catch (err) {
        showToast(`Fehler: ${err.message}`);
      }
    });

    $("btn-refresh").addEventListener("click", async () => {
      try {
        const data = await apiRequest("/api/refresh", "POST", { force_market: true });
        renderAll(data);
        showToast("Live-Kurse & Rangliste aktualisiert.");
      } catch (err) {
        showToast(`Fehler: ${err.message}`);
      }
    });

    $("btn-install-all-miners").addEventListener("click", async () => {
      try {
        const data = await apiRequest("/api/install-miners", "POST", { target: "all" });
        renderAll(data);
        showToast("Installation aller 5 Miner gestartet (siehe Live-Konsole).");
      } catch (err) {
        showToast(`Fehler: ${err.message}`);
      }
    });

    $("btn-generate-wallets").addEventListener("click", async () => {
      const mode = $("cfg-payout-mode").value === "eth" ? "eth" : "btc";
      try {
        const data = await apiRequest("/api/generate-wallets", "POST", { payout_mode: mode });
        configFormDirty = false;
        renderAll(data);
        const pathInfo = data.wallet_backup_path || "~/.profitminer-wallets/";
        showToast(`Neue BTC & ETH Wallets erstellt! Private Keys gesichert in: ${pathInfo}`);
      } catch (err) {
        showToast(`Fehler: ${err.message}`);
      }
    });

    $("btn-quick-gen-wallets").addEventListener("click", () => {
      $("btn-generate-wallets").click();
    });

    $("btn-refresh-balances").addEventListener("click", async () => {
      const btn = $("btn-refresh-balances");
      btn.disabled = true;
      btn.textContent = "Prüfe Live…";
      try {
        const data = await apiRequest("/api/refresh-balances", "POST", {});
        renderAll(data);
        showToast("BTC- & ETH-Guthaben live von Blockchain & Pool abgerufen.");
      } catch (err) {
        showToast(`Fehler: ${err.message}`);
      } finally {
        btn.disabled = false;
      }
    });

    $("wallet-balances-grid").addEventListener("click", async (ev) => {
      const copyBtn = ev.target.closest("[data-copy-addr]");
      if (!copyBtn) return;
      const addr = copyBtn.dataset.copyAddr || "";
      try {
        await navigator.clipboard.writeText(addr);
        showToast("Wallet-Adresse in die Zwischenablage kopiert.");
      } catch {
        showToast(addr);
      }
    });

    $("miners-grid").addEventListener("click", async (ev) => {
      const btn = ev.target.closest("[data-install-miner]");
      if (!btn) return;
      const target = btn.dataset.installMiner;
      try {
        const data = await apiRequest("/api/install-miners", "POST", { target });
        renderAll(data);
        showToast(`Installation von ${target} gestartet.`);
      } catch (err) {
        showToast(`Fehler: ${err.message}`);
      }
    });

    $("toggle-dry-run").addEventListener("change", (ev) => {
      const dryRun = ev.target.checked;
      patchConfig(
        { dry_run: dryRun },
        dryRun ? "Trockenlauf aktiviert." : "Live-Modus aktiviert."
      );
    });

    const quickPort = $("quick-share-port");
    if (quickPort) {
      quickPort.addEventListener("change", (ev) => {
        const mode = ev.target.value;
        const label = mode === "low_diff" ? "Low-Diff :13333 (Max. Shares)" : (mode === "ssl_443" ? "SSL/TLS :443" : "Standard :3333");
        patchConfig({ share_port_mode: mode }, `Share-Modus gewechselt auf ${label}.`);
      });
    }

    $("select-strategy").addEventListener("change", (ev) => {
      const strat = ev.target.value;
      patchConfig(
        { strategy: strat, pinned_coin: "" },
        strat === "rotate" ? "Multi-Coin-Rotation aktiviert." : "Max. Gewinn (Auto-Switch) aktiviert."
      );
    });

    $("quick-rotation-min").addEventListener("change", (ev) => {
      patchConfig({ rotation_interval_minutes: Number(ev.target.value || 60) }, "Rotations-Intervall gespeichert.");
    });

    $("select-gpu-profile").addEventListener("change", (ev) => {
      patchConfig({ manual_gpu_profile: ev.target.value }, "GPU-Profil aktualisiert.");
    });

    $("input-gpu-count").addEventListener("change", (ev) => {
      patchConfig({ manual_gpu_count: Number(ev.target.value || 1) }, "GPU-Anzahl aktualisiert.");
    });

    $("coin-table-body").addEventListener("click", (ev) => {
      const pinBtn = ev.target.closest("[data-pin]");
      if (pinBtn && latestData) {
        const sym = pinBtn.dataset.pin;
        const current = (latestData.config.pinned_coin || "").toUpperCase();
        const nextPin = current === sym ? "" : sym;
        patchConfig(
          { pinned_coin: nextPin },
          nextPin ? `${nextPin} fest ausgewählt.` : "Automatischer Multi-Coin-Wechsel wieder aktiv."
        );
        return;
      }

      const toggleBtn = ev.target.closest("[data-toggle-coin]");
      if (toggleBtn && latestData) {
        const sym = toggleBtn.dataset.toggleCoin;
        const set = new Set(latestData.config.disabled_coins || []);
        if (set.has(sym)) set.delete(sym);
        else set.add(sym);
        patchConfig({ disabled_coins: Array.from(set) }, `Coin ${sym} aktualisiert.`);
      }
    });

    $("config-form").addEventListener("input", () => {
      configFormDirty = true;
    });

    $("config-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const wallets = {};
      const pools = {};
      const poolFees = {};

      document.querySelectorAll("[data-wallet]").forEach((el) => {
        wallets[el.dataset.wallet] = el.value.trim();
      });
      document.querySelectorAll("[data-pool]").forEach((el) => {
        pools[el.dataset.pool] = el.value.trim();
      });
      document.querySelectorAll("[data-fee]").forEach((el) => {
        poolFees[el.dataset.fee] = Number(el.value || 0);
      });

      patchConfig(
        {
          electricity_eur_per_kwh: 0.0,
          system_overhead_watts: 0.0,
          pause_when_unprofitable: false,
          payout_mode: $("cfg-payout-mode").value,
          payout_provider: $("cfg-payout-provider").value,
          btc_wallet: $("cfg-btc-wallet").value.trim(),
          eth_wallet: $("cfg-eth-wallet").value.trim(),
          share_port_mode: $("cfg-share-port-mode").value,
          performance_mode: $("cfg-performance-mode").value,
          cpu_threads_pct: Number($("cfg-cpu-threads-pct").value || 100),
          strategy: $("cfg-strategy").value,
          rotation_interval_minutes: Number($("cfg-rotation-min").value),
          min_switch_margin_pct: Number($("cfg-margin").value),
          min_dwell_seconds: Number($("cfg-dwell").value),
          max_gpu_temp_c: Number($("cfg-max-gpu-temp").value),
          max_cpu_temp_c: Number($("cfg-max-cpu-temp").value),
          worker_name: $("cfg-worker").value.trim() || "linux-rig-01",
          refresh_interval_seconds: Number($("cfg-refresh-sec").value),
          enable_gpu_mining: $("cfg-enable-gpu").checked,
          enable_cpu_mining: $("cfg-enable-cpu").checked,
          auto_switch: $("cfg-auto-switch").checked,
          wallets,
          pools,
          pool_fees_pct: poolFees,
        },
        "Max-Shares, Auszahlung & Einstellungen gespeichert."
      );
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    refreshStatus();
    pollTimer = setInterval(refreshStatus, 4000);
  });
})();
