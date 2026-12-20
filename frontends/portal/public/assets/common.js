(function initQAKitPortalCommon(global) {
    "use strict";

    function getHost() {
        return global.location.hostname || "localhost";
    }

    function esc(value) {
        return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            "\"": "&quot;",
            "'": "&#39;",
        }[ch]));
    }

    function rewriteLocalhostLinks(root = document, options = {}) {
        const host = getHost();
        const openExternalBlank = Boolean(options.openExternalBlank);
        for (const link of root.querySelectorAll('a[href^="http://localhost:"]')) {
            if (host !== "localhost") {
                try {
                    const url = new URL(link.href);
                    url.hostname = host;
                    link.href = url.href;
                } catch {}
            }
            if (openExternalBlank) {
                link.target = "_blank";
                link.rel = "noopener noreferrer";
            }
        }
    }

    async function fetchWithTimeout(url, options = {}) {
        const timeoutMs = options.timeoutMs || 15000;
        const fetchOptions = { ...options };
        delete fetchOptions.timeoutMs;

        const controller = new AbortController();
        let timedOut = false;
        const timer = setTimeout(() => {
            timedOut = true;
            controller.abort();
        }, timeoutMs);

        try {
            return await fetch(url, { ...fetchOptions, signal: controller.signal });
        } catch (err) {
            if (err && err.name === "AbortError" && timedOut) {
                throw new Error(`Таймаут запроса (${Math.round(timeoutMs / 1000)}с)`);
            }
            throw err;
        } finally {
            clearTimeout(timer);
        }
    }

    async function checkHealthPulse(options = {}) {
        const containerId = options.containerId || "pulse-items";
        const wrap = document.getElementById(containerId);
        if (!wrap) return [];

        const host = getHost();
        const gatewayLabel = options.gatewayLabel || "Gateway";
        const targets = [
            { name: gatewayLabel, url: `http://${host}:8088/health`, href: `http://${host}:8088` },
            { name: "REST API", url: `http://${host}:8000/health`, href: `http://${host}:8000/docs`, extra: true },
            { name: "GraphQL", url: `http://${host}:8001/health`, href: `http://${host}:8001/graphql` },
            { name: "WebSocket", url: `http://${host}:8002/health`, href: `http://${host}:8002/docs` },
            { name: "Load Runner (JMX)", url: `http://${host}:8086/health`, href: `http://${host}:8086` },
            { name: "Sentry", url: `http://${host}:9999/health`, href: `http://${host}:9999` },
        ];

        const chips = await Promise.all(targets.map(async (t) => {
            try {
                const res = await fetchWithTimeout(t.url, { timeoutMs: 5000 });
                const data = await res.json().catch(() => ({}));
                const ok = res.ok && data.status === "ok";
                let detail = "";
                if (t.extra && ok) {
                    detail = ` · БД:${data.postgres || "ok"} · Кэш:${data.redis || "?"}`;
                }
                return `<a class="pulse-chip ${ok ? "pulse-ok" : "pulse-fail"}" href="${esc(t.href)}" target="_blank" rel="noopener noreferrer"><span class="pulse-dot"></span>${esc(t.name)}${esc(detail)}</a>`;
            } catch {
                return `<a class="pulse-chip pulse-fail" href="${esc(t.href)}" target="_blank" rel="noopener noreferrer"><span class="pulse-dot"></span>${esc(t.name)} (не в сети)</a>`;
            }
        }));
        wrap.innerHTML = chips.join("");
        return chips;
    }

    async function copyText(text, btn) {
        const value = String(text ?? "");
        if (!value) return false;
        let copied = false;
        try {
            if (global.navigator?.clipboard?.writeText) {
                await global.navigator.clipboard.writeText(value);
                copied = true;
            }
        } catch {}
        if (!copied) {
            try {
                const ta = document.createElement("textarea");
                ta.value = value;
                ta.setAttribute("readonly", "");
                ta.style.position = "fixed";
                ta.style.opacity = "0";
                document.body.appendChild(ta);
                ta.select();
                copied = document.execCommand("copy");
                document.body.removeChild(ta);
            } catch {}
        }
        if (copied && btn) {
            if (!btn.dataset.origLabel) {
                btn.dataset.origLabel = btn.innerHTML;
            }
            const labelEl = btn.querySelector("[data-copy-label]");
            if (labelEl) {
                if (!labelEl.dataset.origText) labelEl.dataset.origText = labelEl.textContent;
                labelEl.textContent = "Скопировано ✓";
            } else {
                btn.textContent = "Скопировано ✓";
            }
            btn.dataset.copied = "true";
            clearTimeout(Number(btn.dataset.copyTimer || 0));
            const timer = setTimeout(() => {
                if (labelEl && labelEl.dataset.origText) {
                    labelEl.textContent = labelEl.dataset.origText;
                } else if (btn.dataset.origLabel) {
                    btn.innerHTML = btn.dataset.origLabel;
                }
                delete btn.dataset.copied;
            }, 1500);
            btn.dataset.copyTimer = String(timer);
        }
        return copied;
    }

    global.QAKitPortal = {
        getHost,
        esc,
        rewriteLocalhostLinks,
        fetchWithTimeout,
        checkHealthPulse,
        copyText,
    };
})(window);
