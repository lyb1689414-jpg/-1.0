const { createApp, ref, computed, onMounted, nextTick, watch } = Vue;

const app = createApp({
  setup() {
    const page = ref("dashboard");
    const connected = ref(false);
    const testnet = ref(true);

    const balance = ref({ total: 0, free: 0, used: 0 });
    const positions = ref([]);

    const runningGrids = ref([]);
    const allGrids = ref([]);

    const calcForm = ref({
      symbol: "BTCUSDT", investment: 100, leverage: 10,
      grid_profit_rate: 0.5, direction: "neutral",
    });
    const calcResult = ref(null);
    const calculating = ref(false);
    const showConfirm = ref(false);

    const detailGrid = ref(null);
    const chartPeriod = ref("1h");
    const modifyForm = ref({ stop_loss_price: null, take_profit_price: null });
    let priceChart = null;

    const settings = ref({
      api_key: "", api_secret: "", use_testnet: true,
      default_leverage: 10, default_grid_profit_rate: 0.5,
      max_leverage: 20, max_loss_ratio: 30,
    });
    const saving = ref(false);
    const saveMsg = ref("");
    const saveOk = ref(false);

    const totalPnl = computed(() => runningGrids.value.reduce((s, g) => s + (g.total_pnl || 0), 0));
    const historyPnl = computed(() => allGrids.value.reduce((s, g) => s + (g.total_pnl || 0), 0));
    const runningCount = computed(() => allGrids.value.filter(g => g.status === "running").length);
    const stoppedCount = computed(() => allGrids.value.filter(g => g.status !== "running").length);

    // API
    const api = async (url, opts = {}) => {
      const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || res.statusText);
      }
      return res.json();
    };
    const apiPost = (url, body) => api(url, { method: "POST", body: JSON.stringify(body) });

    // 工具
    const fmt = (v) => {
      if (v === null || v === undefined) return "-";
      if (typeof v === "number") {
        if (Math.abs(v) >= 1000) return v.toFixed(2);
        if (Math.abs(v) >= 1) return v.toFixed(v >= 100 ? 2 : 4);
        return v.toFixed(6);
      }
      return String(v);
    };
    const timeStr = (ts) => {
      if (!ts) return "-";
      const d = new Date(ts * 1000);
      const pad = (n) => String(n).padStart(2, "0");
      return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    };
    const directionLabel = (d) => ({ long: "做多", short: "做空", neutral: "中性" }[d] || d);

    // 数据加载
    const loadBalance = async () => { try { balance.value = await api("/api/account/balance"); } catch (e) {} };
    const loadRunningGrids = async () => { try { runningGrids.value = await api("/api/grids?status=running"); } catch (e) {} };
    const loadAllGrids = async () => { try { allGrids.value = await api("/api/grids"); } catch (e) {} };
    const loadConfig = async () => {
      try {
        const cfg = await api("/api/config");
        settings.value.use_testnet = cfg.use_testnet;
        settings.value.default_leverage = cfg.default_leverage;
        settings.value.default_grid_profit_rate = cfg.default_grid_profit_rate;
        settings.value.max_leverage = cfg.max_leverage;
        settings.value.max_loss_ratio = cfg.max_loss_ratio * 100;
        calcForm.value.leverage = cfg.default_leverage;
        calcForm.value.grid_profit_rate = cfg.default_grid_profit_rate;
        testnet.value = cfg.use_testnet;
      } catch (e) {}
    };
    const checkConnection = async () => {
      try {
        const r = await api("/api/connection/status");
        connected.value = r.connected; testnet.value = r.testnet;
      } catch (e) { connected.value = false; }
    };
    const loadAll = async () => {
      await Promise.all([checkConnection(), loadBalance(), loadRunningGrids(), loadAllGrids()]);
    };

    // 创建网格
    const calculateGrid = async () => {
      calculating.value = true;
      try { calcResult.value = await apiPost("/api/grid/calculate", calcForm.value); }
      catch (e) { alert("计算失败: " + e.message); }
      finally { calculating.value = false; }
    };

    const confirmStart = () => { showConfirm.value = true; };

    const startGrid = async () => {
      const payload = {
        symbol: calcForm.value.symbol, investment: calcForm.value.investment,
        leverage: calcForm.value.leverage, grid_profit_rate: calcForm.value.grid_profit_rate,
        direction: calcForm.value.direction,
        price_lower: calcResult.value.price_lower, price_upper: calcResult.value.price_upper,
        grid_count: calcResult.value.grid_count,
        stop_loss_price: calcResult.value.stop_loss_price,
        take_profit_price: calcResult.value.take_profit_price,
      };
      try {
        const r = await apiPost("/api/grids/start", payload);
        showConfirm.value = false;
        alert(`网格已创建! 币安订单ID: ` + r.grid_order_id);
        page.value = "dashboard";
        await loadAll();
      } catch (e) { alert("创建失败: " + e.message); }
    };

    // 停止
    const stopGrid = async (gridOrderId) => {
      if (!confirm("确定停止此网格？")) return;
      try {
        await apiPost("/api/grids/stop", { grid_order_id: gridOrderId });
        detailGrid.value = null;
        await loadAll();
      } catch (e) { alert("停止失败: " + e.message); }
    };

    const emergencyStop = async () => {
      if (!confirm("⚠️ 确定停止所有运行中的网格？")) return;
      try {
        const r = await apiPost("/api/grids/stop-all", {});
        alert(`已停止 ${r.results.length} 个网格`);
        await loadAll();
      } catch (e) { alert("操作失败: " + e.message); }
    };

    // 修改止损止盈
    const modifyGrid = async () => {
      if (!detailGrid.value) return;
      try {
        await apiPost("/api/grids/modify", {
          grid_order_id: detailGrid.value.grid_order_id,
          stop_loss_price: modifyForm.value.stop_loss_price,
          take_profit_price: modifyForm.value.take_profit_price,
        });
        alert("已更新");
        await openDetail(detailGrid.value.grid_order_id);
      } catch (e) { alert("修改失败: " + e.message); }
    };

    // 快照
    const saveSnapshot = async () => {
      if (!detailGrid.value) return;
      try {
        await apiPost(`/api/grids/snapshot/${detailGrid.value.grid_order_id}`, {});
        await openDetail(detailGrid.value.grid_order_id);
      } catch (e) { alert("存档失败: " + e.message); }
    };

    // 详情
    const openDetail = async (gridOrderId) => {
      try {
        detailGrid.value = await api("/api/grids/" + gridOrderId);
        modifyForm.value.stop_loss_price = detailGrid.value.stop_loss_price;
        modifyForm.value.take_profit_price = detailGrid.value.take_profit_price;
        page.value = "detail";
        await nextTick();
        renderChart();
      } catch (e) { alert("获取详情失败: " + e.message); }
    };

    // 图表
    const renderChart = async () => {
      if (!detailGrid.value) return;
      await nextTick();
      const canvas = document.getElementById("priceChart");
      if (!canvas) return;
      const ohlcv = await api(`/api/market/ohlcv/${detailGrid.value.symbol}?timeframe=${chartPeriod.value}&limit=100`);
      if (!ohlcv || ohlcv.length === 0) return;

      const labels = ohlcv.map(o => new Date(o.time).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }));
      const prices = ohlcv.map(o => o.close);

      if (priceChart) priceChart.destroy();

      const low = detailGrid.value.price_lower;
      const high = detailGrid.value.price_upper;
      const count = detailGrid.value.grid_count || 1;
      const step = (high - low) / count;
      const gridLines = [];
      for (let i = 0; i <= count; i++) {
        gridLines.push({ price: low + step * i, color: "rgba(14,203,129,0.3)", label: "" });
      }

      const plugins = {
        id: "gridLines",
        afterDraw(chart) {
          const ctx2 = chart.ctx;
          const xAxis = chart.scales.x;
          const yAxis = chart.scales.y;
          ctx2.save();
          for (const line of gridLines) {
            const y = yAxis.getPixelForValue(line.price);
            if (y > yAxis.top && y < yAxis.bottom) {
              ctx2.beginPath();
              ctx2.setLineDash([2, 6]);
              ctx2.strokeStyle = line.color;
              ctx2.lineWidth = 0.5;
              ctx2.moveTo(xAxis.left, y);
              ctx2.lineTo(xAxis.right, y);
              ctx2.stroke();
            }
          }
          ctx2.restore();
        },
      };

      priceChart = new Chart(canvas.getContext("2d"), {
        type: "line",
        data: { labels, datasets: [{ label: detailGrid.value.symbol, data: prices, borderColor: "#3b82f6", borderWidth: 1.5, pointRadius: 0, tension: 0.1, fill: false }] },
        options: {
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            x: { ticks: { color: "#6b6f75", maxTicksLimit: 10 }, grid: { color: "rgba(58,63,72,0.3)" } },
            y: { ticks: { color: "#6b6f75" }, grid: { color: "rgba(58,63,72,0.3)" } },
          },
        },
        plugins: [plugins],
      });
    };

    watch(chartPeriod, () => { if (page.value === "detail") renderChart(); });

    // 设置
    const saveSettings = async () => {
      saving.value = true; saveMsg.value = "";
      try {
        await apiPost("/api/config", { ...settings.value, max_loss_ratio: settings.value.max_loss_ratio / 100 });
        calcForm.value.leverage = settings.value.default_leverage;
        calcForm.value.grid_profit_rate = settings.value.default_grid_profit_rate;
        saveOk.value = true; saveMsg.value = "保存成功！";
        await checkConnection();
      } catch (e) {
        saveOk.value = false; saveMsg.value = "保存失败: " + e.message;
      } finally { saving.value = false; }
    };

    // WebSocket
    let ws = null;
    const connectWs = () => {
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      ws = new WebSocket(`${proto}//${location.host}/ws`);
      ws.onopen = () => { ws.send(JSON.stringify({ type: "subscribe_all" })); };
      ws.onmessage = (e) => {
        try {
          const data = JSON.parse(e.data);
          if (data.type === "grids_update" && data.grids) {
            runningGrids.value = data.grids;
            allGrids.value = data.grids;
            connected.value = true;
          }
        } catch (err) {}
      };
      ws.onclose = () => { connected.value = false; setTimeout(connectWs, 5000); };
      ws.onerror = () => { ws?.close(); };
    };

    onMounted(async () => {
      await loadConfig();
      await loadAll();
      connectWs();
    });

    return {
      page, connected, testnet,
      balance, positions,
      runningGrids, allGrids,
      calcForm, calcResult, calculating, showConfirm,
      detailGrid, chartPeriod, modifyForm,
      settings, saving, saveMsg, saveOk,
      totalPnl, historyPnl, runningCount, stoppedCount,
      fmt, timeStr, directionLabel,
      calculateGrid, confirmStart, startGrid,
      stopGrid, emergencyStop, modifyGrid, saveSnapshot,
      openDetail, saveSettings, loadAll,
    };
  },
});

app.mount("#app");
