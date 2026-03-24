/* ── Web Crawler & Search Engine — Frontend Logic ────────────────── */
(function () {
    "use strict";

    const API = "";  // same origin

    // ── DOM refs ──────────────────────────────────────────────────────
    const tabs      = document.querySelectorAll(".tab");
    const panels    = document.querySelectorAll(".panel");

    const crawlForm    = document.getElementById("crawl-form");
    const crawlMsg     = document.getElementById("crawl-message");
    const searchForm   = document.getElementById("search-form");
    const searchInfo   = document.getElementById("search-info");
    const searchResults = document.getElementById("search-results");
    const dashStatus   = document.getElementById("dashboard-status");
    const jobsList     = document.getElementById("jobs-list");

    let dashboardInterval = null;

    // ── Tab switching ─────────────────────────────────────────────────
    tabs.forEach(tab => {
        tab.addEventListener("click", () => {
            tabs.forEach(t => t.classList.remove("active"));
            panels.forEach(p => p.classList.remove("active"));
            tab.classList.add("active");
            document.getElementById("panel-" + tab.dataset.tab).classList.add("active");

            // Auto-refresh dashboard when active
            if (tab.dataset.tab === "dashboard") {
                refreshDashboard();
                dashboardInterval = setInterval(refreshDashboard, 2000);
            } else if (dashboardInterval) {
                clearInterval(dashboardInterval);
                dashboardInterval = null;
            }
        });
    });

    // ── Crawl form ────────────────────────────────────────────────────
    crawlForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        showMessage(crawlMsg, "Starting crawl...", "success");

        const body = {
            origin:     document.getElementById("origin-url").value.trim(),
            depth:      parseInt(document.getElementById("crawl-depth").value, 10),
            max_rate:   parseFloat(document.getElementById("crawl-rate").value),
            workers:    parseInt(document.getElementById("crawl-workers").value, 10),
            queue_size: parseInt(document.getElementById("crawl-queue").value, 10),
        };

        try {
            const res = await fetch(API + "/api/index", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            const data = await res.json();
            if (res.ok) {
                showMessage(crawlMsg, `✅ Crawl started — Job #${data.job_id}`, "success");
            } else {
                showMessage(crawlMsg, `❌ ${data.error}`, "error");
            }
        } catch (err) {
            showMessage(crawlMsg, `❌ Network error: ${err.message}`, "error");
        }
    });

    // ── Search form ───────────────────────────────────────────────────
    searchForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const q = document.getElementById("search-query").value.trim();
        if (!q) return;

        searchResults.innerHTML = '<p style="color:var(--text-muted)">Searching...</p>';
        searchInfo.classList.add("hidden");

        try {
            const res = await fetch(API + `/api/search?q=${encodeURIComponent(q)}`);
            const data = await res.json();
            if (!res.ok) {
                searchResults.innerHTML = `<p class="message error">${data.error}</p>`;
                return;
            }

            searchInfo.textContent = `Found ${data.count} result${data.count !== 1 ? "s" : ""} for "${data.query}"`;
            searchInfo.classList.remove("hidden");

            if (data.results.length === 0) {
                searchResults.innerHTML = '<p style="color:var(--text-muted)">No results found.</p>';
                return;
            }

            searchResults.innerHTML = data.results.map(r => `
                <div class="result-item">
                    <a href="${escapeHtml(r.relevant_url)}" class="result-url" target="_blank" rel="noopener">${escapeHtml(r.relevant_url)}</a>
                    ${r.title ? `<div class="result-title">${escapeHtml(r.title)}</div>` : ""}
                    <div class="result-meta">
                        <span>Origin: ${escapeHtml(r.origin_url)}</span>
                        <span>Depth: ${r.depth}</span>
                        <span>Score: ${r.score.toFixed(1)}</span>
                    </div>
                </div>
            `).join("");
        } catch (err) {
            searchResults.innerHTML = `<p class="message error">Network error: ${err.message}</p>`;
        }
    });

    // ── Dashboard ─────────────────────────────────────────────────────
    async function refreshDashboard() {
        try {
            const [statusRes, jobsRes] = await Promise.all([
                fetch(API + "/api/status"),
                fetch(API + "/api/jobs"),
            ]);
            const statusData = await statusRes.json();
            const jobsData   = await jobsRes.json();

            renderStatus(statusData.active_crawlers);
            renderJobs(jobsData.jobs);
        } catch (err) {
            dashStatus.innerHTML = `<p class="message error">Could not reach server.</p>`;
        }
    }

    function renderStatus(crawlers) {
        if (!crawlers || crawlers.length === 0) {
            dashStatus.innerHTML = `
                <div class="stat-card"><div class="stat-value">0</div><div class="stat-label">Active Crawlers</div></div>
                <div class="stat-card"><div class="stat-value">0</div><div class="stat-label">Pages Crawled</div></div>
                <div class="stat-card"><div class="stat-value">0</div><div class="stat-label">Queue Depth</div></div>
                <div class="stat-card"><div class="stat-value">—</div><div class="stat-label">Back Pressure</div></div>
            `;
            return;
        }

        const total = crawlers.reduce((s, c) => ({
            crawled:    s.crawled + c.pages_crawled,
            discovered: s.discovered + c.pages_discovered,
            queue:      s.queue + c.queue_depth,
            workers:    s.workers + c.active_workers,
            throttled:  s.throttled || c.is_throttled,
        }), { crawled: 0, discovered: 0, queue: 0, workers: 0, throttled: false });

        dashStatus.innerHTML = `
            <div class="stat-card"><div class="stat-value">${crawlers.length}</div><div class="stat-label">Active Crawlers</div></div>
            <div class="stat-card"><div class="stat-value">${total.crawled}</div><div class="stat-label">Pages Crawled</div></div>
            <div class="stat-card"><div class="stat-value">${total.discovered}</div><div class="stat-label">Discovered</div></div>
            <div class="stat-card"><div class="stat-value">${total.queue}</div><div class="stat-label">Queue Depth</div></div>
            <div class="stat-card"><div class="stat-value">${total.workers}</div><div class="stat-label">Workers Active</div></div>
            <div class="stat-card"><div class="stat-value ${total.throttled ? 'throttle-on' : 'throttle-off'}">${total.throttled ? "THROTTLED" : "NORMAL"}</div><div class="stat-label">Back Pressure</div></div>
        `;
    }

    function renderJobs(jobs) {
        if (!jobs || jobs.length === 0) {
            jobsList.innerHTML = "<h3>Crawl Jobs</h3><p style='color:var(--text-muted)'>No jobs yet.</p>";
            return;
        }

        jobsList.innerHTML = "<h3>Crawl Jobs</h3>" + jobs.map(j => `
            <div class="job-item">
                <div class="job-info">
                    <div class="job-url">${escapeHtml(j.origin_url)}</div>
                    <div class="job-meta">
                        <span>Job #${j.id}</span>
                        <span>Depth: ${j.max_depth}</span>
                        <span>Crawled: ${j.pages_crawled} / ${j.pages_discovered}</span>
                        <span>${j.created_at}</span>
                    </div>
                </div>
                <span class="badge badge-${j.status}">${j.status}</span>
                <div class="job-actions">
                    ${j.status === "running" ? `<button class="btn btn-sm btn-danger" onclick="stopJob(${j.id})">Stop</button>` : ""}
                    ${["interrupted","stopped"].includes(j.status) ? `<button class="btn btn-sm btn-success" onclick="resumeJob(${j.id})">Resume</button>` : ""}
                </div>
            </div>
        `).join("");
    }

    // ── Global actions (used by onclick in rendered HTML) ──────────────
    window.stopJob = async function (jobId) {
        try {
            await fetch(API + `/api/jobs/${jobId}/stop`, { method: "POST" });
            refreshDashboard();
        } catch (e) { /* ignore */ }
    };

    window.resumeJob = async function (jobId) {
        try {
            await fetch(API + `/api/jobs/${jobId}/resume`, { method: "POST" });
            refreshDashboard();
        } catch (e) { /* ignore */ }
    };

    // ── Helpers ───────────────────────────────────────────────────────
    function showMessage(el, text, type) {
        el.textContent = text;
        el.className = `message ${type}`;
        el.classList.remove("hidden");
    }

    function escapeHtml(str) {
        const map = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" };
        return String(str).replace(/[&<>"']/g, c => map[c]);
    }
})();
