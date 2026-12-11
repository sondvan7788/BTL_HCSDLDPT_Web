// app.js - Frontend Logic for Voice Retrieval Web Application

let selectedFile = null;
let ingestSelectedFile = null;
let ingestStagingId = null;
let lastSearchData = null;
let editingFileId = null;
let deletingFileId = null;
let comparisonChartInstance = null;
let f0ChartInstance = null;
let durationChartInstance = null;
let currentDbPage = 1;

document.addEventListener("DOMContentLoaded", () => {
    initDropZone();
    initIngestDropZone();
    loadDatabaseStats();
    loadRecentAudioFiles();
    loadDatabasePage(1);
});

// ====================================================================
// TAB SWITCHING
// ====================================================================
/** Chuyển đổi giữa các tab giao diện (search, explorer, analytics, ingest). */
function switchTab(tabId) {
    const tabs = ['search', 'explorer', 'analytics', 'ingest'];
    tabs.forEach(t => {
        document.getElementById(`tab-${t}`).classList.add('hidden');
        const btn = document.getElementById(`tab-btn-${t}`);
        btn.classList.remove('border-indigo-500', 'text-indigo-400');
        btn.classList.add('border-transparent', 'text-slate-400');
    });

    document.getElementById(`tab-${tabId}`).classList.remove('hidden');
    const activeBtn = document.getElementById(`tab-btn-${tabId}`);
    activeBtn.classList.remove('border-transparent', 'text-slate-400');
    activeBtn.classList.add('border-indigo-500', 'text-indigo-400');

    if (tabId === 'analytics') {
        loadAnalyticsCharts();
    }
}

// ====================================================================
// DRAG & DROP AND FILE SELECTION
// ====================================================================
/** Khởi tạo vùng kéo-thả và chọn file âm thanh cho tab Tìm kiếm. */
function initDropZone() {
    const dropZone = document.getElementById("drop-zone");
    const fileInput = document.getElementById("audio-input-file");

    fileInput.addEventListener("change", (e) => {
        if (e.target.files.length > 0) {
            handleSelectedFile(e.target.files[0]);
        }
    });

    dropZone.addEventListener("dragover", (e) => {
        e.preventDefault();
        dropZone.classList.add("border-indigo-500", "bg-indigo-950/20");
    });

    dropZone.addEventListener("dragleave", (e) => {
        e.preventDefault();
        dropZone.classList.remove("border-indigo-500", "bg-indigo-950/20");
    });

    dropZone.addEventListener("drop", (e) => {
        e.preventDefault();
        dropZone.classList.remove("border-indigo-500", "bg-indigo-950/20");
        if (e.dataTransfer.files.length > 0) {
            handleSelectedFile(e.dataTransfer.files[0]);
        }
    });
}

/** Lưu file truy vấn vừa chọn và hiển thị tên file xem trước. */
function handleSelectedFile(file) {
    selectedFile = file;
    document.getElementById("selected-file-name").textContent = file.name;
    document.getElementById("selected-file-preview").classList.remove("hidden");
}

/** Xóa file truy vấn đang chọn ở tab Tìm kiếm. */
function clearSelectedFile() {
    selectedFile = null;
    document.getElementById("audio-input-file").value = "";
    document.getElementById("selected-file-preview").classList.add("hidden");
}

// ====================================================================
// EXECUTE SEARCH (API CALL)
// ====================================================================
/** Gửi file truy vấn và tham số (Top K, F0, chế độ xếp hạng) tới API /api/search. */
async function executeSearch() {
    if (!selectedFile) {
        alert("Vui lòng kéo thả hoặc tải lên một file âm thanh để tìm kiếm!");
        return;
    }

    const loadingEl = document.getElementById("search-loading");
    const emptyEl = document.getElementById("search-empty-state");
    const resultsWrapper = document.getElementById("search-results-wrapper");
    const submitBtn = document.getElementById("btn-submit-search");

    emptyEl.classList.add("hidden");
    resultsWrapper.classList.add("hidden");
    loadingEl.classList.remove("hidden");
    submitBtn.disabled = true;

    const formData = new FormData();
    formData.append("file", selectedFile);

    const topK = document.getElementById("param-top-k").value;
    formData.append("top_k", topK);

    const searchModeEl = document.getElementById("param-search-mode");
    if (searchModeEl) formData.append("search_mode", searchModeEl.value);

    const f0Min = document.getElementById("param-f0-min").value;
    const f0Max = document.getElementById("param-f0-max").value;
    if (f0Min) formData.append("f0_min", f0Min);
    if (f0Max) formData.append("f0_max", f0Max);

    try {
        const res = await fetch("/api/search", {
            method: "POST",
            body: formData
        });
        const resData = await res.json();

        loadingEl.classList.add("hidden");
        submitBtn.disabled = false;

        if (resData.success) {
            renderSearchResults(resData.data);
            resultsWrapper.classList.remove("hidden");
        } else {
            alert("Lỗi tìm kiếm: " + resData.error);
            emptyEl.classList.remove("hidden");
        }
    } catch (err) {
        loadingEl.classList.add("hidden");
        submitBtn.disabled = false;
        emptyEl.classList.remove("hidden");
        alert("Lỗi kết nối tới máy chủ: " + err.message);
    }
}

// ====================================================================
// RENDER SEARCH RESULTS
// ====================================================================
/** Hiển thị thông tin file truy vấn và danh sách Top K kết quả tương đồng. */
function renderSearchResults(data) {
    lastSearchData = data;
    const q = data.query_info;
    const lat = data.latency;
    const results = data.top_results;
    const searchMode = data.search_mode || "ecapa_192d";

    const subtitleEl = document.getElementById("res-ranking-subtitle");
    if (subtitleEl) {
        if (searchMode === "hybrid") {
            subtitleEl.textContent = "Xếp hạng Cosine 221D (chuẩn hóa L2: 70% 192D + 30% 29D)";
        } else if (searchMode === "acoustic_29d") {
            subtitleEl.textContent = "Xếp hạng tăng dần theo Euclid (29D Z-Score)";
        } else {
            subtitleEl.textContent = "Xếp hạng giảm dần theo Cosine (192D)";
        }
    }

    const queryF0 = q.f0_mean ?? q.pitch_f0_mean ?? "-";
    const queryCentroid = q.spectral_centroid ?? q.spectral_centroid_mean ?? "-";
    const totalMs = lat.total_pipeline_ms ?? lat.total_ms ?? "-";
    const sqlMs = lat.sql_retrieval_ms ?? lat.postgres_query_ms ?? "-";

    // 1. Render Query Info
    document.getElementById("res-query-name").textContent = q.file_name;
    document.getElementById("res-query-duration").textContent = `${q.duration_s} s`;
    document.getElementById("res-query-f0").textContent = `${queryF0} Hz`;
    document.getElementById("res-query-voiced").textContent = `${q.voiced_pct}%`;
    document.getElementById("res-query-centroid").textContent = `${queryCentroid} Hz`;
    document.getElementById("res-latency-badge").textContent = `Tổng: ${totalMs}ms (Postgres: ${sqlMs}ms)`;

    const queryAudioPlayer = document.getElementById("query-audio-player");
    queryAudioPlayer.src = q.audio_url;

    // 2. Render Top Results Cards
    const container = document.getElementById("top-results-container");
    container.innerHTML = "";

    results.forEach((r, idx) => {
        let badgeClass = "badge-normal";
        let rankIcon = `<span class="text-xs font-mono font-bold">#${r.rank}</span>`;
        if (r.rank === 1) {
            badgeClass = "badge-gold";
            rankIcon = `<i class="fa-solid fa-crown text-xs"></i> <span class="font-bold">#1</span>`;
        } else if (r.rank === 2) {
            badgeClass = "badge-silver";
            rankIcon = `<span class="font-bold">#2</span>`;
        } else if (r.rank === 3) {
            badgeClass = "badge-bronze";
            rankIcon = `<span class="font-bold">#3</span>`;
        }

        const scorePct = r.similarity_score_pct ?? Math.min(100, Math.max(0, r.cosine_similarity * 100));
        const simPercent = Math.min(100, Math.max(0, scorePct)).toFixed(1);
        let barColor = "from-emerald-500 to-teal-400";
        if (
            (searchMode === "acoustic_29d" && r.acoustic_similarity < 0.35) ||
            (searchMode === "ecapa_192d" && r.cosine_similarity < 0.6) ||
            (searchMode === "hybrid" && scorePct < 55)
        ) {
            barColor = "from-amber-500 to-yellow-400";
        }
        const metricText = searchMode === "acoustic_29d"
            ? `Euclid 29D: ${r.euclidean_distance_29d} • Cosine 192D: ${r.cosine_similarity}`
            : searchMode === "hybrid"
                ? `Cosine 221D: ${Number(scorePct).toFixed(2)}% • 192D: ${r.cosine_similarity} • 29D: ${r.cosine_29d}`
                : `Cosine 192D: ${r.cosine_similarity} • Euclid 29D: ${r.euclidean_distance_29d}`;

        const card = document.createElement("div");
        card.className = "glass-card glass-card-hover rounded-xl p-4 border border-slate-800 space-y-3";
        card.innerHTML = `
            <div class="flex items-center justify-between">
                <div class="flex items-center space-x-3">
                    <span class="px-2.5 py-1 rounded-lg text-xs flex items-center space-x-1 ${badgeClass}">
                        ${rankIcon}
                    </span>
                    <div>
                        <h4 class="font-bold text-sm text-slate-100">${r.file_name}</h4>
                        <p class="text-xs text-slate-400 font-mono">
                            ${r.duration_s}s • F0: ${r.pitch_f0_mean} Hz (Δ ${r.delta_f0_hz > 0 ? '+' : ''}${r.delta_f0_hz}Hz) • Centroid: ${r.spectral_centroid_mean} Hz
                        </p>
                    </div>
                </div>
                <div class="text-right">
                    <div class="text-sm font-extrabold text-emerald-400 font-mono">${Number(scorePct).toFixed(2)}%</div>
                    <div class="text-[10px] text-slate-400">${metricText}</div>
                </div>
            </div>

            <!-- Progress Bar -->
            <div class="w-full bg-slate-900 rounded-full h-1.5 overflow-hidden">
                <div class="bg-gradient-to-r ${barColor} h-1.5 rounded-full" style="width: ${simPercent}%"></div>
            </div>

            <!-- Audio Player and Explanation -->
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-1 border-t border-slate-800/60">
                <p class="text-xs text-slate-300 italic flex items-center space-x-1.5">
                    <i class="fa-solid fa-circle-info text-indigo-400 text-[10px]"></i>
                    <span>${r.explanation}</span>
                </p>
                <div class="flex items-center space-x-2 flex-shrink-0">
                    <button onclick="openDbFeatureModal(${r.file_id})" class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-indigo-600/30 border border-slate-700 hover:border-indigo-500/40 text-indigo-300 text-[11px] font-semibold flex items-center space-x-1 transition-colors">
                        <i class="fa-solid fa-table-list"></i>
                        <span>29D + 192D</span>
                    </button>
                    <audio controls src="${r.audio_url}" class="w-full sm:w-44 h-7"></audio>
                </div>
            </div>
        `;
        container.appendChild(card);
    });

    // 3. Render Comparison Chart
    renderComparisonChart(q, results);
}

// ====================================================================
// COMPARISON CHART (CHART.JS)
// ====================================================================
/** Vẽ biểu đồ cột đối chiếu Cao độ F0 và Trọng tâm phổ giữa Query và Top K. */
function renderComparisonChart(query, results) {
    const ctx = document.getElementById("comparisonChart").getContext("2d");
    if (comparisonChartInstance) {
        comparisonChartInstance.destroy();
    }

    const labels = ["Query File", ...results.map(r => `Top ${r.rank}`)];
    const f0Data = [query.f0_mean ?? query.pitch_f0_mean ?? 0, ...results.map(r => r.pitch_f0_mean)];
    const centroidData = [query.spectral_centroid ?? query.spectral_centroid_mean ?? 0, ...results.map(r => r.spectral_centroid_mean)];

    comparisonChartInstance = new Chart(ctx, {
        type: "bar",
        data: {
            labels: labels,
            datasets: [
                {
                    label: "Cao độ F0 (Hz)",
                    data: f0Data,
                    backgroundColor: "rgba(16, 185, 129, 0.7)",
                    borderColor: "#10b981",
                    borderWidth: 1,
                    yAxisID: "y"
                },
                {
                    label: "Trọng tâm phổ (Hz)",
                    data: centroidData,
                    backgroundColor: "rgba(99, 102, 241, 0.5)",
                    borderColor: "#6366f1",
                    borderWidth: 1,
                    yAxisID: "y1"
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    labels: { color: "#cbd5e1", font: { size: 11 } }
                }
            },
            scales: {
                x: {
                    ticks: { color: "#94a3b8", font: { size: 10 } },
                    grid: { color: "rgba(255, 255, 255, 0.05)" }
                },
                y: {
                    type: "linear",
                    position: "left",
                    title: { display: true, text: "F0 (Hz)", color: "#10b981" },
                    ticks: { color: "#10b981" },
                    grid: { color: "rgba(255, 255, 255, 0.05)" }
                },
                y1: {
                    type: "linear",
                    position: "right",
                    title: { display: true, text: "Centroid (Hz)", color: "#6366f1" },
                    ticks: { color: "#6366f1" },
                    grid: { drawOnChartArea: false }
                }
            }
        }
    });
}

// ====================================================================
// DATABASE EXPLORER
// ====================================================================
const DB_RANGE_FILTER_IDS = [
    ["duration_min", "db-duration-min"],
    ["duration_max", "db-duration-max"],
    ["f0_min", "db-f0-min"],
    ["f0_max", "db-f0-max"],
    ["voiced_min", "db-voiced-min"],
    ["voiced_max", "db-voiced-max"],
    ["centroid_min", "db-centroid-min"],
    ["centroid_max", "db-centroid-max"],
];

/** Tải danh sách file phân trang và áp dụng bộ lọc tên/khoảng giá trị từ PostgreSQL. */
async function loadDatabasePage(page) {
    currentDbPage = page;
    const params = new URLSearchParams({
        page: String(page),
        limit: "15",
        search: document.getElementById("db-search-input").value.trim(),
    });
    DB_RANGE_FILTER_IDS.forEach(([paramKey, elId]) => {
        const el = document.getElementById(elId);
        if (el && el.value.trim() !== "") {
            params.set(paramKey, el.value.trim());
        }
    });

    try {
        const res = await fetch(`/api/database/list?${params.toString()}`);
        const data = await res.json();
        if (data.success) {
            if (data.items.length === 0 && data.page > 1 && data.total > 0) {
                return loadDatabasePage(Math.ceil(data.total / data.limit));
            }
            renderDatabaseTable(data);
        }
    } catch (err) {
        console.error("Lỗi load CSDL:", err);
    }
}

/** Xóa toàn bộ bộ lọc tìm kiếm và tải lại trang đầu tiên của CSDL. */
function resetDbFilters() {
    document.getElementById("db-search-input").value = "";
    DB_RANGE_FILTER_IDS.forEach(([, elId]) => {
        const el = document.getElementById(elId);
        if (el) el.value = "";
    });
    loadDatabasePage(1);
}

/** Tải 5 file âm thanh mới thêm gần đây nhất từ /api/database/recent. */
async function loadRecentAudioFiles() {
    const container = document.getElementById("recent-audio-list");
    if (!container) return;
    try {
        const res = await fetch("/api/database/recent?limit=5");
        const payload = await res.json();
        if (!payload.success) return;

        container.innerHTML = "";
        (payload.items || []).forEach(item => {
            const card = document.createElement("div");
            card.className = "rounded-xl bg-slate-900/70 border border-slate-800 p-3 space-y-2 flex flex-col justify-between";
            card.innerHTML = `
                <div class="space-y-1">
                    <div class="flex items-center justify-between gap-1 text-[11px]">
                        <span class="font-mono text-emerald-400 font-bold">#${item.file_id}</span>
                        <span class="text-slate-500 font-mono truncate">${item.created_at}</span>
                    </div>
                    <p class="text-xs font-semibold text-white truncate" title="${item.file_name}">${item.file_name}</p>
                    <p class="text-[11px] text-slate-400 font-mono">${item.duration_s}s • F0: ${item.pitch_f0_mean} Hz</p>
                </div>
                <audio controls src="${item.audio_url}" class="w-full h-7"></audio>
                <div class="flex items-center justify-between gap-1 pt-1 border-t border-slate-800/80">
                    <button onclick="openDbFeatureModal(${item.file_id})" class="px-2 py-1 rounded bg-slate-800 hover:bg-indigo-600/30 text-indigo-300 text-[10px] font-semibold">
                        29D+192D
                    </button>
                    <div class="flex items-center space-x-1">
                        <button onclick='openEditModal(${item.file_id}, ${JSON.stringify(item.file_name)})' class="px-2 py-1 rounded bg-slate-800 hover:bg-amber-500/20 text-amber-300 text-[10px] font-semibold">
                            Sửa
                        </button>
                        <button onclick='openDeleteModal(${item.file_id}, ${JSON.stringify(item.file_name)})' class="px-2 py-1 rounded bg-slate-800 hover:bg-red-500/20 text-red-400 text-[10px] font-semibold">
                            Xóa
                        </button>
                    </div>
                </div>
            `;
            container.appendChild(card);
        });
    } catch (err) {
        console.error("Lỗi tải file mới thêm:", err);
    }
}

/** Kích hoạt lọc CSDL khi người dùng nhấn phím Enter. */
function handleDbSearch(e) {
    if (e.key === "Enter") {
        loadDatabasePage(1);
    }
}

/** Chuyển trang trước/sau trong bảng Khám phá CSDL. */
function changeDbPage(delta) {
    loadDatabasePage(Math.max(1, currentDbPage + delta));
}

/** Render dữ liệu các bản ghi âm thanh và thông tin phân trang vào bảng. */
function renderDatabaseTable(data) {
    const tbody = document.getElementById("db-table-body");
    tbody.innerHTML = "";

    data.items.forEach(item => {
        const tr = document.createElement("tr");
        tr.className = "hover:bg-slate-900/60 transition-colors";
        tr.innerHTML = `
            <td class="py-2.5 px-3 font-mono text-slate-400">#${item.file_id}</td>
            <td class="py-2.5 px-3 font-semibold text-slate-200">${item.file_name}</td>
            <td class="py-2.5 px-3 font-mono">${item.duration_s} s</td>
            <td class="py-2.5 px-3 font-mono text-emerald-400">${item.pitch_f0_mean} Hz</td>
            <td class="py-2.5 px-3 font-mono">${item.voiced_pct}%</td>
            <td class="py-2.5 px-3 font-mono text-indigo-400">${item.spectral_centroid_mean} Hz</td>
            <td class="py-2.5 px-3 text-center">
                <audio controls src="${item.audio_url}" class="h-6 w-36 mx-auto"></audio>
            </td>
            <td class="py-2.5 px-3 text-center">
                <button onclick="openDbFeatureModal(${item.file_id})" class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-indigo-600/30 border border-slate-700 hover:border-indigo-500/40 text-indigo-300 text-[11px] font-semibold inline-flex items-center space-x-1 transition-colors">
                    <i class="fa-solid fa-table-list"></i>
                    <span>Xem 29D + 192D</span>
                </button>
            </td>
            <td class="py-2.5 px-3 text-center">
                <div class="inline-flex items-center space-x-1.5">
                    <button onclick='openEditModal(${item.file_id}, ${JSON.stringify(item.file_name)})' class="px-2 py-1 rounded-lg bg-slate-800 hover:bg-amber-500/20 border border-slate-700 hover:border-amber-500/40 text-amber-300 text-[11px] font-semibold inline-flex items-center space-x-1 transition-colors" title="Sửa file">
                        <i class="fa-solid fa-pen"></i>
                        <span>Sửa</span>
                    </button>
                    <button onclick='openDeleteModal(${item.file_id}, ${JSON.stringify(item.file_name)})' class="px-2 py-1 rounded-lg bg-slate-800 hover:bg-red-500/20 border border-slate-700 hover:border-red-500/40 text-red-400 text-[11px] font-semibold inline-flex items-center space-x-1 transition-colors" title="Xóa file">
                        <i class="fa-solid fa-trash"></i>
                        <span>Xóa</span>
                    </button>
                </div>
            </td>
        `;
        tbody.appendChild(tr);
    });

    document.getElementById("db-current-page").textContent = data.page;
    const startIdx = data.total === 0 ? 0 : (data.page - 1) * data.limit + 1;
    const endIdx = Math.min(data.page * data.limit, data.total);
    document.getElementById("db-pagination-info").textContent = 
        `Hiển thị ${startIdx} - ${endIdx} trong tổng số ${data.total} files`;
    document.getElementById("db-btn-prev").disabled = (data.page <= 1);
    document.getElementById("db-btn-next").disabled = (data.page * data.limit >= data.total);
}

// ====================================================================
// ANALYTICS CHARTS & STATS
// ====================================================================
/** Tải số liệu thống kê tổng quan (số file, F0, thời lượng, dung lượng DB). */
async function loadDatabaseStats() {
    try {
        const res = await fetch("/api/stats");
        const data = await res.json();
        if (data.success) {
            const s = data.data;
            const countStr = s.num_files.toLocaleString();

            const totalEl = document.getElementById("analytics-total-files");
            if (totalEl) totalEl.textContent = countStr;

            const badgeEl = document.getElementById("top-db-badge");
            if (badgeEl) badgeEl.textContent = `${s.engine} Active (${countStr} files)`;

            const tabCountEl = document.getElementById("tab-explorer-count");
            if (tabCountEl) tabCountEl.textContent = countStr;

            const headingCountEl = document.getElementById("explorer-heading-count");
            if (headingCountEl) headingCountEl.textContent = countStr;

            document.getElementById("analytics-avg-dur").textContent = `${s.duration.avg} s`;
            const durRangeEl = document.getElementById("analytics-dur-range");
            if (durRangeEl) durRangeEl.textContent = `Dải: ${s.duration.min}s - ${s.duration.max}s`;

            document.getElementById("analytics-avg-f0").textContent = `${s.pitch_f0.avg} Hz`;
            const f0RangeEl = document.getElementById("analytics-f0-range");
            if (f0RangeEl) f0RangeEl.textContent = `Dải: ${s.pitch_f0.min} - ${s.pitch_f0.max} Hz`;

            document.getElementById("analytics-db-size").textContent = s.database_size;
        }
    } catch (err) {
        console.error("Lỗi stats:", err);
    }
}

/** Tải dữ liệu và vẽ 2 biểu đồ phân bố F0 và thời lượng cho tab Thống kê. */
async function loadAnalyticsCharts() {
    try {
        const res = await fetch("/api/database/chart_data");
        const data = await res.json();
        if (!data.success) return;

        // F0 Distribution Chart
        const f0Ctx = document.getElementById("f0DistributionChart").getContext("2d");
        if (f0ChartInstance) f0ChartInstance.destroy();
        f0ChartInstance = new Chart(f0Ctx, {
            type: "bar",
            data: {
                labels: data.f0_distribution.bins,
                datasets: [{
                    label: "Số lượng file giọng nữ",
                    data: data.f0_distribution.counts,
                    backgroundColor: "rgba(168, 85, 247, 0.7)",
                    borderColor: "#a855f7",
                    borderWidth: 1
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: {
                    x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(255,255,255,0.05)" } },
                    y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(255,255,255,0.05)" } }
                }
            }
        });

        // Duration Distribution Chart
        const durCtx = document.getElementById("durationDistributionChart").getContext("2d");
        if (durationChartInstance) durationChartInstance.destroy();
        durationChartInstance = new Chart(durCtx, {
            type: "bar",
            data: {
                labels: data.duration_distribution.bins,
                datasets: [{
                    label: "Số lượng file",
                    data: data.duration_distribution.counts,
                    backgroundColor: "rgba(59, 130, 246, 0.7)",
                    borderColor: "#3b82f6",
                    borderWidth: 1
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: {
                    x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(255,255,255,0.05)" } },
                    y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(255,255,255,0.05)" } }
                }
            }
        });

    } catch (err) {
        console.error("Lỗi chart data:", err);
    }
}

// ====================================================================
// THÊM FILE ÂM THANH VÀO CSDL (CHUẨN HÓA -> TRÍCH XUẤT -> XÁC NHẬN)
// ====================================================================
/** Khởi tạo vùng kéo-thả và chọn file cho tab Thêm file âm thanh. */
function initIngestDropZone() {
    const dropZone = document.getElementById("ingest-drop-zone");
    const fileInput = document.getElementById("ingest-input-file");
    if (!dropZone || !fileInput) return;

    dropZone.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", (e) => {
        if (e.target.files.length > 0) {
            handleIngestFile(e.target.files[0]);
        }
    });
    dropZone.addEventListener("dragover", (e) => {
        e.preventDefault();
        dropZone.classList.add("border-emerald-500", "bg-emerald-500/5");
    });
    dropZone.addEventListener("dragleave", () => {
        dropZone.classList.remove("border-emerald-500", "bg-emerald-500/5");
    });
    dropZone.addEventListener("drop", (e) => {
        e.preventDefault();
        dropZone.classList.remove("border-emerald-500", "bg-emerald-500/5");
        if (e.dataTransfer.files.length > 0) {
            handleIngestFile(e.dataTransfer.files[0]);
        }
    });
}

/** Lưu file âm thanh mới được chọn để chuẩn bị chuẩn hóa & trích xuất. */
function handleIngestFile(file) {
    ingestSelectedFile = file;
    document.getElementById("ingest-selected-name").textContent = file.name;
    document.getElementById("ingest-selected-size").textContent = `${(file.size / 1024).toFixed(1)} KB`;
    document.getElementById("ingest-file-preview").classList.remove("hidden");
    document.getElementById("btn-ingest-prepare").disabled = false;
    document.getElementById("ingest-success-banner").classList.add("hidden");
    setIngestStatus("", false);
}

/** Xóa file đang chọn ở tab Thêm file âm thanh. */
function clearIngestFile() {
    ingestSelectedFile = null;
    document.getElementById("ingest-input-file").value = "";
    document.getElementById("ingest-file-preview").classList.add("hidden");
    document.getElementById("btn-ingest-prepare").disabled = true;
}

/** Hiển thị thông báo trạng thái hoặc lỗi trong quy trình thêm file mới. */
function setIngestStatus(msg, isError = false) {
    const box = document.getElementById("ingest-status-msg");
    if (!msg) {
        box.classList.add("hidden");
        return;
    }
    box.textContent = msg;
    box.className = isError
        ? "text-xs rounded-xl px-3 py-2 border border-red-500/40 bg-red-500/10 text-red-300"
        : "text-xs rounded-xl px-3 py-2 border border-emerald-500/40 bg-emerald-500/10 text-emerald-300";
    box.classList.remove("hidden");
}

/** Gửi file mới lên /api/database/prepare_add để chuẩn hóa và trích xuất xem trước. */
async function prepareAddAudio() {
    if (!ingestSelectedFile) return;

    const btn = document.getElementById("btn-ingest-prepare");
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i><span>Đang chuẩn hóa & trích xuất...</span>`;
    setIngestStatus("", false);
    document.getElementById("ingest-success-banner").classList.add("hidden");

    const formData = new FormData();
    formData.append("file", ingestSelectedFile);
    const customName = document.getElementById("ingest-custom-name").value.trim();
    if (customName) {
        formData.append("file_name", customName);
    }

    try {
        const res = await fetch("/api/database/prepare_add", { method: "POST", body: formData });
        const payload = await res.json();
        if (!payload.success) {
            setIngestStatus(payload.error || "Không thể chuẩn hóa và trích xuất file.", true);
            return;
        }
        renderIngestPreview(payload.data);
    } catch (err) {
        setIngestStatus(`Lỗi kết nối máy chủ: ${err.message}`, true);
    } finally {
        btn.disabled = false;
        btn.innerHTML = `<i class="fa-solid fa-wand-magic-sparkles"></i><span>Chuẩn hóa & Trích xuất đặc trưng</span>`;
    }
}

/** Hiển thị bản nghe thử đã chuẩn hóa, bảng 29D và 192D để người dùng kiểm tra. */
function renderIngestPreview(data) {
    ingestStagingId = data.staging_id;

    document.getElementById("ingest-empty-state").classList.add("hidden");
    document.getElementById("ingest-preview-panel").classList.remove("hidden");
    document.getElementById("ingest-processing-time").textContent = `${data.processing_ms} ms`;

    document.getElementById("ingest-preview-audio").src = data.preview_audio_url;
    document.getElementById("ingest-confirm-filename").value = data.suggested_file_name;
    document.getElementById("ingest-duplicate-warning").classList.toggle("hidden", !data.already_exists);

    document.getElementById("ingest-meta-duration").textContent = `${data.metadata.duration_s} s`;
    document.getElementById("ingest-meta-voiced").textContent = `${data.metadata.voiced_pct}%`;
    document.getElementById("ingest-meta-f0").textContent = `${data.metadata.f0_mean} Hz`;
    document.getElementById("ingest-meta-centroid").textContent = `${data.metadata.spectral_centroid} Hz`;

    document.getElementById("ingest-ecapa-norm").textContent = `L2 = ${data.emb_192d_norm}`;
    const ecapaTbody = document.getElementById("ingest-ecapa-tbody");
    ecapaTbody.innerHTML = "";
    const embValues = data.emb_192d || data.emb_192d_preview || [];
    embValues.forEach((val, idx) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
            <td class="py-1.5 px-3 text-slate-300">emb_${idx}</td>
            <td class="py-1.5 px-3 text-right text-purple-300">${val}</td>
        `;
        ecapaTbody.appendChild(tr);
    });

    const tbody = document.getElementById("ingest-features-tbody");
    tbody.innerHTML = "";
    data.feature_names.forEach((fname, idx) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
            <td class="py-1.5 px-3 text-slate-300">${fname}</td>
            <td class="py-1.5 px-3 text-right text-indigo-300">${data.raw_29d[idx]}</td>
            <td class="py-1.5 px-3 text-right text-emerald-300">${data.z_29d[idx]}</td>
        `;
        tbody.appendChild(tr);
    });
}

/** Xác nhận lưu file đã chuẩn hóa và các đặc trưng vào PostgreSQL. */
async function confirmAddAudio() {
    if (!ingestStagingId) return;

    const targetName = document.getElementById("ingest-confirm-filename").value.trim();
    if (!targetName) {
        setIngestStatus("Vui lòng nhập tên file .wav hợp lệ trước khi xác nhận.", true);
        return;
    }

    const btn = document.getElementById("btn-ingest-confirm");
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i><span>Đang lưu vào PostgreSQL...</span>`;
    setIngestStatus("", false);

    try {
        const res = await fetch("/api/database/confirm_add", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ staging_id: ingestStagingId, file_name: targetName }),
        });
        const payload = await res.json();
        if (!payload.success) {
            if (res.status === 409) {
                document.getElementById("ingest-duplicate-warning").classList.remove("hidden");
            }
            setIngestStatus(payload.error || "Không thể lưu file vào CSDL.", true);
            return;
        }

        ingestStagingId = null;
        document.getElementById("ingest-preview-panel").classList.add("hidden");
        document.getElementById("ingest-empty-state").classList.remove("hidden");
        clearIngestFile();

        const banner = document.getElementById("ingest-success-banner");
        document.getElementById("ingest-success-detail").textContent =
            `File #${payload.data.file_id}: ${payload.data.file_name} đã được chuẩn hóa và lưu vào PostgreSQL.`;
        document.getElementById("ingest-success-audio").src = payload.data.audio_url;
        banner.classList.remove("hidden");

        loadDatabaseStats();
        loadRecentAudioFiles();
        loadDatabasePage(1);
    } catch (err) {
        setIngestStatus(`Lỗi khi lưu vào CSDL: ${err.message}`, true);
    } finally {
        btn.disabled = false;
        btn.innerHTML = `<i class="fa-solid fa-database"></i><span>Xác nhận thêm vào CSDL</span>`;
    }
}

/** Hủy phiên chuẩn hóa đang chờ xác nhận và xóa file tạm trên server. */
async function cancelAddAudio() {
    if (ingestStagingId) {
        try {
            await fetch("/api/database/cancel_add", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ staging_id: ingestStagingId }),
            });
        } catch (err) {
            console.error(err);
        }
        ingestStagingId = null;
    }
    document.getElementById("ingest-preview-panel").classList.add("hidden");
    document.getElementById("ingest-empty-state").classList.remove("hidden");
    setIngestStatus("", false);
}

// ====================================================================
// MODAL XEM CHI TIẾT 29D & 192D (TAB 1 & TAB 2)
// ====================================================================
/** Mở modal xem chi tiết 29D + 192D cho file truy vấn hiện tại. */
function openQueryFeatureModal() {
    if (!lastSearchData || !lastSearchData.query_info) return;
    const q = lastSearchData.query_info;
    renderFeatureModal({
        file_name: q.file_name,
        duration_s: q.duration_s,
        voiced_pct: q.voiced_pct,
        f0_mean: q.f0_mean ?? q.pitch_f0_mean,
        spectral_centroid: q.spectral_centroid ?? q.spectral_centroid_mean,
        audio_url: q.audio_url,
        feature_names: q.feature_names,
        raw_29d: q.raw_29d,
        z_29d: q.z_29d,
        emb_192d: q.emb_192d || q.emb_192d_preview || [],
        emb_192d_norm: q.emb_192d_norm ?? 1.0,
    });
}

/** Tải và mở modal xem chi tiết 29D + 192D cho một bản ghi trong PostgreSQL. */
async function openDbFeatureModal(fileId) {
    try {
        const res = await fetch(`/api/database/detail/${fileId}`);
        const payload = await res.json();
        if (!payload.success) {
            alert(payload.error || "Không thể tải chi tiết đặc trưng.");
            return;
        }
        renderFeatureModal(payload.data);
    } catch (err) {
        alert(`Lỗi kết nối máy chủ: ${err.message}`);
    }
}

/** Đổ dữ liệu 192 chiều ECAPA và 29 đặc trưng âm học vào modal chi tiết. */
function renderFeatureModal(detail) {
    document.getElementById("modal-feature-title").textContent = detail.file_name;
    document.getElementById("modal-feature-subtitle").textContent =
        `Thời lượng: ${detail.duration_s}s • Hữu thanh: ${detail.voiced_pct}% • F0: ${detail.f0_mean} Hz • Centroid: ${detail.spectral_centroid} Hz`;

    const audioEl = document.getElementById("modal-feature-audio");
    audioEl.src = detail.audio_url || "";

    document.getElementById("modal-ecapa-norm").textContent = `L2 = ${detail.emb_192d_norm}`;
    const ecapaTbody = document.getElementById("modal-ecapa-tbody");
    ecapaTbody.innerHTML = "";
    (detail.emb_192d || []).forEach((val, idx) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
            <td class="py-1.5 px-3 text-slate-300">emb_${idx}</td>
            <td class="py-1.5 px-3 text-right text-purple-300">${val}</td>
        `;
        ecapaTbody.appendChild(tr);
    });

    const tbody29 = document.getElementById("modal-29d-tbody");
    tbody29.innerHTML = "";
    (detail.feature_names || []).forEach((fname, idx) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
            <td class="py-1.5 px-3 text-slate-300">${fname}</td>
            <td class="py-1.5 px-3 text-right text-indigo-300">${detail.raw_29d[idx]}</td>
            <td class="py-1.5 px-3 text-right text-emerald-300">${detail.z_29d[idx]}</td>
        `;
        tbody29.appendChild(tr);
    });

    document.getElementById("feature-detail-modal").classList.remove("hidden");
}

/** Đóng modal chi tiết đặc trưng và tạm dừng trình phát âm thanh. */
function closeFeatureModal() {
    const modal = document.getElementById("feature-detail-modal");
    if (modal) modal.classList.add("hidden");
    const audioEl = document.getElementById("modal-feature-audio");
    if (audioEl) audioEl.pause();
}

document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
        closeFeatureModal();
        closeEditModal();
        closeDeleteModal();
    }
});

// ====================================================================
// SỬA & XÓA FILE ÂM THANH TRONG CSDL (TAB 2)
// ====================================================================
/** Mở modal sửa tên hoặc thay thế file âm thanh cho bản ghi fileId. */
function openEditModal(fileId, fileName) {
    editingFileId = fileId;
    document.getElementById("edit-file-name").value = fileName;
    document.getElementById("edit-replacement-file").value = "";
    const errEl = document.getElementById("edit-modal-error");
    errEl.classList.add("hidden");
    errEl.textContent = "";
    document.getElementById("edit-audio-modal").classList.remove("hidden");
}

/** Đóng modal sửa thông tin file âm thanh. */
function closeEditModal() {
    editingFileId = null;
    const modal = document.getElementById("edit-audio-modal");
    if (modal) modal.classList.add("hidden");
}

/** Gửi yêu cầu PUT /api/database/update/<fileId> để lưu tên mới hoặc file thay thế. */
async function submitEditAudio() {
    if (!editingFileId) return;
    const newName = document.getElementById("edit-file-name").value.trim();
    const replacementInput = document.getElementById("edit-replacement-file");
    const errEl = document.getElementById("edit-modal-error");
    const btn = document.getElementById("btn-save-edit");

    errEl.classList.add("hidden");
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i><span>Đang lưu...</span>`;

    try {
        let res;
        if (replacementInput.files.length > 0) {
            const formData = new FormData();
            formData.append("file_name", newName);
            formData.append("file", replacementInput.files[0]);
            res = await fetch(`/api/database/update/${editingFileId}`, { method: "PUT", body: formData });
        } else {
            res = await fetch(`/api/database/update/${editingFileId}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ file_name: newName }),
            });
        }

        const payload = await res.json();
        if (!payload.success) {
            errEl.textContent = payload.error || "Không thể cập nhật file âm thanh.";
            errEl.classList.remove("hidden");
            return;
        }

        closeEditModal();
        loadDatabaseStats();
        loadRecentAudioFiles();
        loadDatabasePage(currentDbPage);
    } catch (err) {
        errEl.textContent = `Lỗi kết nối: ${err.message}`;
        errEl.classList.remove("hidden");
    } finally {
        btn.disabled = false;
        btn.innerHTML = `<i class="fa-solid fa-floppy-disk"></i><span>Lưu thay đổi</span>`;
    }
}

/** Mở modal xác nhận xóa file âm thanh khỏi kho và CSDL. */
function openDeleteModal(fileId, fileName) {
    deletingFileId = fileId;
    document.getElementById("delete-file-label").textContent = `#${fileId} (${fileName})`;
    const errEl = document.getElementById("delete-modal-error");
    errEl.classList.add("hidden");
    errEl.textContent = "";
    document.getElementById("delete-audio-modal").classList.remove("hidden");
}

/** Đóng modal xác nhận xóa file âm thanh. */
function closeDeleteModal() {
    deletingFileId = null;
    const modal = document.getElementById("delete-audio-modal");
    if (modal) modal.classList.add("hidden");
}

/** Gửi yêu cầu DELETE /api/database/delete/<fileId> và làm mới danh sách CSDL. */
async function submitDeleteAudio() {
    if (!deletingFileId) return;
    const errEl = document.getElementById("delete-modal-error");
    const btn = document.getElementById("btn-confirm-delete");

    errEl.classList.add("hidden");
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i><span>Đang xóa...</span>`;

    try {
        const res = await fetch(`/api/database/delete/${deletingFileId}`, { method: "DELETE" });
        const payload = await res.json();
        if (!payload.success) {
            errEl.textContent = payload.error || "Không thể xóa file âm thanh.";
            errEl.classList.remove("hidden");
            return;
        }

        closeDeleteModal();
        loadDatabaseStats();
        loadRecentAudioFiles();
        loadDatabasePage(currentDbPage);
    } catch (err) {
        errEl.textContent = `Lỗi kết nối: ${err.message}`;
        errEl.classList.remove("hidden");
    } finally {
        btn.disabled = false;
        btn.innerHTML = `<i class="fa-solid fa-trash"></i><span>Xóa vĩnh viễn</span>`;
    }
}
