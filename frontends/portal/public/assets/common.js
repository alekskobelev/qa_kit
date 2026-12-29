(function initQAKitPortalCommon(global) {
    "use strict";

    function getHost() {
        return global.location.hostname || "localhost";
    }

    function getProtocol() {
        return global.location.protocol === "https:" ? "https:" : "http:";
    }

    function isGatewayOrigin() {
        return global.location.port === "8087";
    }

    function ensureLiveRegion() {
        let el = document.getElementById("qa-kit-live-announcer");
        if (!el && document.body) {
            el = document.createElement("div");
            el.id = "qa-kit-live-announcer";
            el.className = "sr-only";
            el.setAttribute("role", "status");
            el.setAttribute("aria-live", "polite");
            el.setAttribute("aria-atomic", "true");
            document.body.appendChild(el);
        }
        return el;
    }

    function announce(message) {
        const el = ensureLiveRegion();
        if (!el) return;
        el.textContent = "";
        setTimeout(() => {
            el.textContent = String(message ?? "");
        }, 20);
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
        const proto = getProtocol();
        const useGateway = isGatewayOrigin();
        const openExternalBlank = Boolean(options.openExternalBlank);
        const gatewayPortMap = {
            "8000": "/api",
            "8001": "",
            "8002": "/ws-api",
            "8082": "/soap",
            "8084": "/grpcui",
            "8086": "/jmeter",
            "8087": "",
            "8090": "",
            "8091": "/playground",
        };
        for (const link of root.querySelectorAll('a[href^="http://localhost:"]')) {
            try {
                const url = new URL(link.href);
                if (useGateway && Object.prototype.hasOwnProperty.call(gatewayPortMap, url.port)) {
                    const prefix = gatewayPortMap[url.port];
                    const path = url.pathname || "/";
                    const nextPath = prefix && !path.startsWith(prefix + "/") && path !== prefix
                        ? `${prefix}${path}`
                        : path;
                    link.href = `${global.location.origin}${nextPath}${url.search}${url.hash}`;
                } else if (host !== "localhost" || proto === "https:") {
                    url.hostname = host;
                    url.protocol = proto;
                    link.href = url.href;
                }
            } catch {}
            if (openExternalBlank && !link.target) {
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                const aria = link.getAttribute("aria-label");
                if (aria && !aria.includes("новой вкладке")) {
                    link.setAttribute("aria-label", `${aria} (откроется в новой вкладке)`);
                }
            }
        }
    }

    async function fetchWithTimeout(url, options = {}) {
        const timeoutMs = options.timeoutMs ?? 15000;
        const externalSignal = options.signal || null;
        const fetchOptions = { ...options };
        delete fetchOptions.timeoutMs;
        delete fetchOptions.signal;

        const controller = new AbortController();
        let timedOut = false;
        const onExternalAbort = () => controller.abort();
        if (externalSignal) {
            if (externalSignal.aborted) {
                controller.abort();
            } else {
                externalSignal.addEventListener("abort", onExternalAbort, { once: true });
            }
        }

        const timer = timeoutMs > 0
            ? setTimeout(() => {
                timedOut = true;
                controller.abort();
            }, timeoutMs)
            : null;

        try {
            return await fetch(url, { ...fetchOptions, signal: controller.signal });
        } catch (err) {
            if (err && err.name === "AbortError" && timedOut) {
                throw new Error(`Таймаут запроса (${Math.round(timeoutMs / 1000)}с)`);
            }
            throw err;
        } finally {
            if (timer) clearTimeout(timer);
            if (externalSignal) {
                externalSignal.removeEventListener("abort", onExternalAbort);
            }
        }
    }

    let pulseSeq = 0;

    async function checkHealthPulse(options = {}) {
        const containerId = options.containerId || "pulse-items";
        const wrap = document.getElementById(containerId);
        if (!wrap) return [];

        const refreshBtn = options.refreshButton || document.getElementById("pulse-refresh");
        const mySeq = ++pulseSeq;
        if (refreshBtn) {
            refreshBtn.disabled = true;
            refreshBtn.setAttribute("aria-busy", "true");
        }
        wrap.setAttribute("aria-busy", "true");

        const host = getHost();
        const proto = getProtocol();
        const useGateway = isGatewayOrigin();
        const origin = global.location.origin;
        const gatewayLabel = options.gatewayLabel || "Gateway";
        const targets = useGateway
            ? [
                { id: "gateway", name: gatewayLabel, url: `${origin}/health`, href: `${origin}/` },
                { id: "api-rest", name: "REST API", url: `${origin}/api/health`, href: `${origin}/api/docs`, extra: true },
                { id: "graphql", name: "GraphQL", url: `${origin}/graphql-health`, href: `${origin}/graphql` },
                { id: "websocket", name: "WebSocket", url: `${origin}/ws-api/health`, href: `${origin}/ws-api/docs` },
                { id: "jmeter", name: "Load Runner (JMX)", url: `${origin}/jmeter/health`, href: `${origin}/jmeter/` },
                { id: "sentry", name: "Sentry", url: `${proto}//${host}:9999/health`, href: `${proto}//${host}:9999` },
            ]
            : [
                { id: "gateway", name: gatewayLabel, url: `${proto}//${host}:8087/health`, href: `${proto}//${host}:8087` },
                { id: "api-rest", name: "REST API", url: `${proto}//${host}:8000/health`, href: `${proto}//${host}:8000/docs`, extra: true },
                { id: "graphql", name: "GraphQL", url: `${proto}//${host}:8001/health`, href: `${proto}//${host}:8001/graphql` },
                { id: "websocket", name: "WebSocket", url: `${proto}//${host}:8002/health`, href: `${proto}//${host}:8002/docs` },
                { id: "jmeter", name: "Load Runner (JMX)", url: `${proto}//${host}:8086/health`, href: `${proto}//${host}:8086` },
                { id: "sentry", name: "Sentry", url: `${proto}//${host}:9999/health`, href: `${proto}//${host}:9999` },
            ];

        try {
            const chips = await Promise.all(targets.map(async (t) => {
                try {
                    const res = await fetchWithTimeout(t.url, { timeoutMs: 5000 });
                    const data = await res.json().catch(() => ({}));
                    const baseOk = res.ok && data.status === "ok";
                    let stateClass = baseOk ? "pulse-ok" : "pulse-fail";
                    let detail = "";
                    if (t.extra && baseOk) {
                        const redisOk = data.redis === "ok" || data.redis === "pong" || data.redis === "up" || data.redis === true;
                        const pgOk = (data.postgres || "ok") === "ok";
                        if (!redisOk || !pgOk) {
                            stateClass = "pulse-warn";
                        }
                        detail = ` · БД:${data.postgres || "ok"} · Кэш:${data.redis ?? "?"}`;
                    }
                    const statusLabel = stateClass === "pulse-ok" ? "в сети" : stateClass === "pulse-warn" ? "частично деградировал" : "ошибка";
                    return `<a class="pulse-chip ${stateClass}" data-testid="pulse-${esc(t.id)}" href="${esc(t.href)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(t.name)}: ${esc(statusLabel)}${esc(detail)}"><span class="pulse-dot" aria-hidden="true"></span>${esc(t.name)}${esc(detail)}</a>`;
                } catch {
                    return `<a class="pulse-chip pulse-fail" data-testid="pulse-${esc(t.id)}" href="${esc(t.href)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(t.name)}: не в сети"><span class="pulse-dot" aria-hidden="true"></span>${esc(t.name)} (не в сети)</a>`;
                }
            }));
            if (mySeq === pulseSeq) {
                wrap.innerHTML = chips.join("");
            }
            return chips;
        } finally {
            if (mySeq === pulseSeq) {
                wrap.removeAttribute("aria-busy");
                if (refreshBtn) {
                    refreshBtn.disabled = false;
                    refreshBtn.removeAttribute("aria-busy");
                }
            }
        }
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
            if (btn.hasAttribute("aria-label") && !btn.dataset.origAriaLabel) {
                btn.dataset.origAriaLabel = btn.getAttribute("aria-label") || "";
            }
            const labelEl = btn.querySelector("[data-copy-label]");
            if (labelEl) {
                if (!labelEl.dataset.origText) labelEl.dataset.origText = labelEl.textContent;
                labelEl.textContent = "Скопировано ✓";
            } else {
                btn.textContent = "Скопировано ✓";
            }
            btn.dataset.copied = "true";
            btn.setAttribute("aria-label", "Скопировано в буфер обмена");
            announce("Скопировано в буфер обмена");
            clearTimeout(Number(btn.dataset.copyTimer || 0));
            const timer = setTimeout(() => {
                if (labelEl && labelEl.dataset.origText) {
                    labelEl.textContent = labelEl.dataset.origText;
                } else if (btn.dataset.origLabel) {
                    btn.innerHTML = btn.dataset.origLabel;
                }
                if (btn.dataset.origAriaLabel) {
                    btn.setAttribute("aria-label", btn.dataset.origAriaLabel);
                } else {
                    btn.removeAttribute("aria-label");
                }
                delete btn.dataset.copied;
            }, 1500);
            btn.dataset.copyTimer = String(timer);
        } else if (!copied) {
            announce("Не удалось скопировать в буфер обмена");
        }
        return copied;
    }

    global.QAKitPortal = {
        getHost,
        getProtocol,
        isGatewayOrigin,
        announce,
        esc,
        rewriteLocalhostLinks,
        fetchWithTimeout,
        checkHealthPulse,
        copyText,
    };
})(window);
