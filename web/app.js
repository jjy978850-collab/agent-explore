/* 信息卡库前端：刷卡交互逻辑 */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const deckEl = $("deck");
  const emptyEl = $("emptyState");
  const counterEl = $("counter");
  const fillEl = $("progressFill");
  const keywordLabelEl = $("keywordLabel");
  const statusBadge = $("statusBadge");
  const toastEl = $("toast");

  let cards = [];
  let deck = [];        // 洗牌后的下标数组（无序排列）
  let pos = 0;          // 当前在 deck 中的位置
  let history = [];     // 回滚历史：记录之前的 pos
  let animating = false;
  let currentId = null;


  // ---------- 语言选择 ----------
  const I18N = {
    "zh-CN": { name: "简体中文", subtitle: "智能体懂你 · 主动推荐 · 随机刷卡", hint: "点击左右 / 左右滑 随机下一张", detail: "回车 查看详情", empty: "卡库还是空的", emptySub: "智能体正在自动为你采集，稍等片刻刷新即可。", source: "🔗 查看原文", ready: "就绪", collecting: "采集中…", standby: "待机", error: "采集出错", cards: "卡" },
    "zh-TW": { name: "繁體中文", subtitle: "智能體懂你 · 主動推薦 · 隨機刷卡", hint: "點擊左右 / 左右滑 隨機下一張", detail: "回車 查看詳情", empty: "卡庫還是空的", emptySub: "智能體正在自動為你採集，稍等片刻重新整理即可。", source: "🔗 查看原文", ready: "就緒", collecting: "採集中…", standby: "待機", error: "採集出錯", cards: "卡" },
    "en": { name: "English", subtitle: "An agent that knows you · proactive picks · random cards", hint: "Click sides / swipe for a random next card", detail: "Enter for details", empty: "No cards yet", emptySub: "Your agent is collecting for you automatically. Check back soon.", source: "🔗 View source", ready: "Ready", collecting: "Collecting…", standby: "Standby", error: "Collection error", cards: "cards" },
    "ja": { name: "日本語", subtitle: "あなたを理解するエージェント · 主動的おすすめ · ランダムカード", hint: "左右クリック / スワイプでランダムな次へ", detail: "Enterで詳細", empty: "カードはまだありません", emptySub: "エージェントが自動で収集しています。少し待ってください。", source: "🔗 原文を見る", ready: "準備完了", collecting: "収集中…", standby: "待機中", error: "収集エラー", cards: "枚" },
    "ko": { name: "한국어", subtitle: "당신을 아는 에이전트 · 능동 추천 · 랜덤 카드", hint: "좌우 클릭 / 스와이프로 랜덤 다음 카드", detail: "Enter로 상세 보기", empty: "아직 카드가 없습니다", emptySub: "에이전트가 자동으로 수집 중입니다. 잠시 후 다시 확인하세요.", source: "🔗 원문 보기", ready: "준비 완료", collecting: "수집 중…", standby: "대기 중", error: "수집 오류", cards: "장" },
    "es": { name: "Español", subtitle: "Un agente que te conoce · recomendaciones · tarjetas al azar", hint: "Clic a los lados / desliza para otra tarjeta", detail: "Enter para detalles", empty: "Aún no hay tarjetas", emptySub: "Tu agente está recopilando automáticamente. Vuelve pronto.", source: "🔗 Ver fuente", ready: "Listo", collecting: "Recopilando…", standby: "En espera", error: "Error de recopilación", cards: "tarjetas" },
    "fr": { name: "Français", subtitle: "Un agent qui vous connaît · recommandations · cartes aléatoires", hint: "Cliquez sur les côtés / glissez pour la suivante", detail: "Entrée pour les détails", empty: "Aucune carte pour le moment", emptySub: "Votre agent collecte automatiquement. Revenez bientôt.", source: "🔗 Voir la source", ready: "Prêt", collecting: "Collecte…", standby: "En attente", error: "Erreur de collecte", cards: "cartes" },
    "de": { name: "Deutsch", subtitle: "Ein Agent, der dich kennt · aktive Empfehlungen · Zufallskarten", hint: "Seitlich klicken / wischen für die nächste Karte", detail: "Enter für Details", empty: "Noch keine Karten", emptySub: "Dein Agent sammelt automatisch. Schau bald wieder vorbei.", source: "🔗 Quelle ansehen", ready: "Bereit", collecting: "Sammeln…", standby: "Bereitschaft", error: "Sammelfehler", cards: "Karten" },
  };
  let lang = localStorage.getItem("growth-agent-lang") || "zh-CN";
  if (!I18N[lang]) lang = "zh-CN";
  const t = () => I18N[lang];
  function applyLang() {
    document.documentElement.lang = lang;
    const sub = document.querySelector(".subtitle"); if (sub) sub.textContent = t().subtitle;
    const hints = document.querySelectorAll(".nav-hint .hint");
    if (hints[0]) hints[0].textContent = t().hint;
    if (hints[1]) hints[1].textContent = t().detail;
    const eh = document.querySelector(".empty h2"); if (eh) eh.textContent = t().empty;
    const ep = document.querySelector(".empty p"); if (ep) ep.textContent = t().emptySub;
    const link = $("detailLink"); if (link) link.textContent = t().source;
    const lbl = $("langBtnLabel"); if (lbl) lbl.textContent = t().name;
    localStorage.setItem("growth-agent-lang", lang);
  }


  // ---------- 语言库（添加语言模块） ----------
  // 默认语言跟随连接端 agent（zx 用简体中文）；语言库默认只加载默认语言，
  // 其他语言由用户在面板里添加，采集时按语言库预翻译对应语言卡片。
  const AGENT_LANG = "zh-CN";
  let langLibrary = JSON.parse(localStorage.getItem("growth-agent-lang-library") || "null") || [AGENT_LANG];
  if (!langLibrary.includes(AGENT_LANG)) langLibrary.unshift(AGENT_LANG);
  function saveLibrary() { localStorage.setItem("growth-agent-lang-library", JSON.stringify(langLibrary)); }
  function renderLangPanel() {
    const list = $("langList"); if (!list) return;
    list.innerHTML = Object.keys(I18N).map((code) => {
      const added = langLibrary.includes(code);
      const isDefault = code === AGENT_LANG;
      const active = code === lang;
      return `<div class="lang-row">
        <span class="lang-name">${I18N[code].name}${isDefault ? ' <em>默认 · 跟随 agent</em>' : ""}</span>
        ${added
          ? `<button class="btn ghost" data-lang-use="${code}" ${active ? "disabled" : ""}>${active ? "使用中" : "切换"}</button>
             ${isDefault ? "" : `<button class="btn ghost" data-lang-remove="${code}">移除</button>`}`
          : `<button class="btn primary" data-lang-add="${code}">＋ 添加</button>`}
      </div>`;
    }).join("");
    list.querySelectorAll("[data-lang-add]").forEach((b) => b.onclick = () => {
      langLibrary.push(b.dataset.langAdd); saveLibrary(); renderLangPanel();
      toast("已添加 " + I18N[b.dataset.langAdd].name + "，后续采集将准备该语言卡片");
    });
    list.querySelectorAll("[data-lang-remove]").forEach((b) => b.onclick = () => {
      langLibrary = langLibrary.filter((c) => c !== b.dataset.langRemove);
      if (lang === b.dataset.langRemove) { lang = AGENT_LANG; applyLang(); }
      saveLibrary(); renderLangPanel();
    });
    list.querySelectorAll("[data-lang-use]").forEach((b) => b.onclick = () => {
      lang = b.dataset.langUse; applyLang(); fetchStatus(); renderLangPanel();
    });
  }

  // ---------- 工具 ----------
  function shuffle(arr) {
    const a = arr.slice();
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  }

  function fmtTime(iso) {
    if (!iso) return "";
    try {
      const d = new Date(iso);
      return d.toLocaleString("zh-CN", { hour12: false });
    } catch { return iso; }
  }

  function toast(msg, ms = 2200) {
    toastEl.textContent = msg;
    toastEl.classList.remove("hidden");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => toastEl.classList.add("hidden"), ms);
  }

  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  // ---------- 渲染 ----------
  function cardHTML(idx, layer) {
    const c = cards[deck[idx]];
    if (!c) return "";
    const tags = (c.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join("");
    return `
      <article class="card ${layer}" data-idx="${idx}">
        <div class="card-keyword">${esc(c.keyword || "—")}</div>
        <h2 class="card-title">${esc(c.title || "无标题")}</h2>
        <p class="card-summary">${esc(c.summary || "")}</p>
        ${c.recommendation ? `<p class="card-recommendation">${esc(c.recommendation)}</p>` : ""}
        <div class="card-tags">${tags}</div>
        <div class="card-footer">
          <span>${fmtTime(c.created_at)}</span>
          <span class="card-hint">点左右 / 左右滑换卡 · 回车看详情</span>
        </div>
      </article>`;
  }

  function render(direction) {
    const total = deck.length;
    if (total === 0) {
      deckEl.innerHTML = "";
      emptyEl.classList.remove("hidden");
      counterEl.textContent = "0 / 0";
      fillEl.style.width = "0%";
      keywordLabelEl.textContent = "—";
      const kb = $("keepBtn"), sb = $("skipBtn");
      if (kb) kb.disabled = true;
      if (sb) sb.disabled = true;
      return;
    }
    emptyEl.classList.add("hidden");
    const kb = $("keepBtn"), sb = $("skipBtn");
    if (kb) kb.disabled = false;
    if (sb) sb.disabled = false;

    // 环形取后面两张作为堆叠
    const n1 = (pos + 1) % total;
    const n2 = (pos + 2) % total;
    let html = cardHTML(pos, "current");
    if (total > 1) html += cardHTML(n1, "behind-1");
    if (total > 2) html += cardHTML(n2, "behind-2");
    deckEl.innerHTML = html;

    // 进入动画
    const cur = deckEl.querySelector(".card.current");
    if (cur && direction) {
      cur.classList.add(direction === "next" ? "enter-next" : "enter-prev");
    }

    const c = cards[deck[pos]];
    currentId = c && c.id;
    counterEl.textContent = `${pos + 1} / ${total}`;
    fillEl.style.width = `${((pos + 1) / total) * 100}%`;
    keywordLabelEl.textContent = c ? `# ${c.keyword || "—"}` : "—";
  }

  // ---------- 导航 ----------
  function navigate(dir) {
    if (deck.length === 0 || animating) return;
    animating = true;
    history.push(pos);
    if (history.length > 200) history.shift();
    // 下一张：按偏好分加权随机（留下多的主题/风格更容易出现，
    // 滑走多的更少出现；没有刷卡历史时分数全 0，就是原来的均匀随机）
    if (deck.length > 1) {
      let totalWeight = 0;
      const weights = deck.map((cardIdx, i) => {
        if (i === pos) return 0;
        const score = cards[cardIdx].preference_score || 0;
        const w = Math.exp(Math.max(-3, Math.min(3, 2 * score)));
        totalWeight += w;
        return w;
      });
      let pick = Math.random() * totalWeight;
      let next = pos;
      for (let i = 0; i < weights.length; i++) {
        pick -= weights[i];
        if (pick <= 0 && weights[i] > 0) { next = i; break; }
      }
      if (next === pos) next = (pos + 1) % deck.length;
      pos = next;
    }
    render(dir > 0 ? "next" : "prev");
    setTimeout(() => { animating = false; }, 420);
  }

  function rollback() {
    if (history.length === 0) {
      toast("没有可回滚的卡片了");
      return;
    }
    const prev = history.pop();
    const dir = prev < pos ? "prev" : "next";
    pos = prev;
    render(dir);
    toast("已回滚到上一张");
  }

  // 留下/滑走：把信号发给后端学权重，失败也不挡刷卡
  async function recordSwipe(action) {
    const c = cards[deck[pos]];
    if (!c || !c.id) return;
    try {
      const res = await fetch("/api/swipe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ card_id: c.id, action }),
      });
      const data = await res.json();
      if (data && data.scores) {
        cards.forEach((card) => {
          if (card.id in data.scores) card.preference_score = data.scores[card.id];
        });
      }
    } catch { /* 学习失败不影响刷卡 */ }
  }

  function swipe(action) {
    if (deck.length === 0 || animating) return;
    recordSwipe(action);
    navigate(action === "keep" ? -1 : 1);
  }

  function reshuffle() {
    if (cards.length === 0) return;
    const keepId = currentId;
    deck = shuffle(cards.map((_, i) => i));
    // 尽量保持当前卡片不跳走
    if (keepId) {
      const realIdx = cards.findIndex((c) => c.id === keepId);
      if (realIdx >= 0) {
        const k = deck.indexOf(realIdx);
        if (k >= 0) {
          [deck[pos], deck[k]] = [deck[k], deck[pos]];
        }
      }
    }
    history = [];
    render();
    toast("已重新洗牌");
  }

  // ---------- 详情 ----------
  function openDetail() {
    const c = cards[deck[pos]];
    if (!c) return;
    $("detailKeyword").textContent = c.keyword || "—";
    $("detailTitle").textContent = c.title || "无标题";
    $("detailSummary").textContent = c.summary || "";
    $("detailTime").textContent = `采集时间：${fmtTime(c.created_at)}`;
    const tagsEl = $("detailTags");
    tagsEl.innerHTML = (c.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join("");
    const link = $("detailLink");
    link.href = c.url || "#";
    link.style.display = c.url ? "inline-block" : "none";
    $("detailOverlay").classList.remove("hidden");
  }
  function closeDetail() { $("detailOverlay").classList.add("hidden"); }

  // ---------- 数据拉取 ----------
  async function fetchCards(silent) {
    try {
      const res = await fetch("/api/cards", { cache: "no-store" });
      const data = await res.json();
      const next = data.cards || [];
      const prevLen = cards.length;
      cards = next;
      if (deck.length === 0 || silent === "init") {
        deck = shuffle(cards.map((_, i) => i));
        pos = 0; history = [];
      } else {
        // 新卡片到达：保留当前位置与卡片
        const keepId = currentId;
        deck = shuffle(cards.map((_, i) => i));
        if (keepId) {
          const realIdx = cards.findIndex((c) => c.id === keepId);
          if (realIdx >= 0) {
            const k = deck.indexOf(realIdx);
            if (k >= 0) { [deck[pos], deck[k]] = [deck[k], deck[pos]]; }
            else { pos = 0; }
          } else { pos = 0; }
        }
        if (pos >= deck.length) pos = 0;
      }
      render();
      if (!silent && next.length > prevLen) {
        toast(`新增 ${next.length - prevLen} 张卡片`);
      }
    } catch (e) {
      if (!silent) toast("拉取卡片失败：" + e.message);
    }
  }

  async function fetchStatus() {
    try {
      const res = await fetch("/api/status", { cache: "no-store" });
      const s = await res.json();
      const st = s.last_run_status || "idle";
      statusBadge.textContent =
        st === "running" ? t().collecting :
        st === "ok" ? `${t().ready} · ${s.cards_total || 0} ${t().cards}` :
        st === "error" ? t().error : t().standby;
      statusBadge.className = "badge " + (st === "running" ? "running" : st === "ok" ? "ok" : "");
    } catch { /* ignore */ }
  }

  async function triggerRun() {
    try {
      await fetch("/api/run", { method: "POST" });
      toast("已触发采集，请稍候…");
      // 轮询直到本轮采集结束（最多约 90 秒），再拉取卡片
      const startedAt = Date.now();
      const poll = async () => {
        await fetchStatus();
        try {
          const res = await fetch("/api/status", { cache: "no-store" });
          const s = await res.json();
          if (s.last_run_status === "running" && Date.now() - startedAt < 90000) {
            setTimeout(poll, 3000);
            return;
          }
        } catch { /* ignore */ }
        await fetchCards(false);
      };
      setTimeout(poll, 2000);
    } catch (e) {
      toast("触发失败：" + e.message);
    }
  }

  // ---------- 事件 ----------
  function bindEvents() {
    // 鼠标点击 / 手指滑动换卡（Pointer Events 统一处理）
    // 点击卡片左半边=上一张，右半边=下一张；左右拖拽/滑动跟手，松手判定
    let drag = null; // {x, y, moved, el}
    deckEl.addEventListener("pointerdown", (e) => {
      const card = e.target.closest(".card.current");
      if (!card || animating) return;
      drag = { x: e.clientX, y: e.clientY, moved: false, el: card };
      card.setPointerCapture && card.setPointerCapture(e.pointerId);
    });
    deckEl.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x;
      if (Math.abs(dx) > 6) drag.moved = true;
      if (drag.moved) {
        drag.el.style.transition = "none";
        drag.el.style.transform = `translateX(${dx}px) rotate(${dx / 40}deg)`;
      }
    });
    function endDrag(e) {
      if (!drag) return;
      const dx = e.clientX - drag.x;
      const el = drag.el;
      const wasDrag = drag.moved;
      drag = null;
      el.style.transition = "";
      el.style.transform = "";
      if (wasDrag && Math.abs(dx) > 60) {
        swipe(dx < 0 ? "skip" : "keep"); // 左滑=滑走，右滑=留下
      } else if (!wasDrag) {
        // 单击：按点击位置分左右
        const rect = el.getBoundingClientRect();
        navigate(e.clientX < rect.left + rect.width / 2 ? -1 : 1);
      }
    }
    deckEl.addEventListener("pointerup", endDrag);
    deckEl.addEventListener("pointercancel", () => {
      if (drag) { drag.el.style.transition = ""; drag.el.style.transform = ""; drag = null; }
    });

    // 键盘
    window.addEventListener("keydown", (e) => {
      const overlayOpen = !$("detailOverlay").classList.contains("hidden");
      if (e.key === "Escape") { closeDetail(); return; }
      if (overlayOpen) return;
      if (e.key === "ArrowRight") {
        e.preventDefault(); swipe("keep");
      } else if (e.key === "ArrowLeft") {
        e.preventDefault(); swipe("skip");
      } else if (e.key === "ArrowDown" || e.key === " ") {
        e.preventDefault(); navigate(1);
      } else if (e.key === "ArrowUp") {
        e.preventDefault(); navigate(-1);
      } else if (e.key === "Backspace") {
        e.preventDefault(); rollback();
      } else if (e.key === "Enter") {
        openDetail();
      }
    });

    // 详情关闭
    $("detailOverlay").addEventListener("click", (e) => {
      if (e.target.dataset.close !== undefined) closeDetail();
    });

  }

  // ---------- 启动 ----------
  async function init() {
    bindEvents();
    applyLang();
    const langBtn = $("langBtn");
    if (langBtn) langBtn.addEventListener("click", () => { renderLangPanel(); $("langOverlay").classList.remove("hidden"); });
    $("langOverlay").addEventListener("click", (e) => {
      if (e.target.dataset.langClose !== undefined) $("langOverlay").classList.add("hidden");
    });
    const keepBtn = $("keepBtn"), skipBtn = $("skipBtn");
    if (keepBtn) keepBtn.addEventListener("click", () => swipe("keep"));
    if (skipBtn) skipBtn.addEventListener("click", () => swipe("skip"));
    await fetchCards("init");
    triggerRun(); // 打开即自动采集，像动态一样不用点任何按钮
    fetchStatus();
    setInterval(fetchStatus, 10000);
    setInterval(() => fetchCards(true), 30000); // 静默拉新
  }

  init();
})();
