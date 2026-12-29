(() => {
    const article = document.getElementById("guide-content");
    const status = document.getElementById("guide-status");
    const sourcePath = document.body.dataset.source;

    if (document.head && !document.head.querySelector('link[rel="icon"]')) {
        const icon = document.createElement("link");
        icon.rel = "icon";
        icon.type = "image/svg+xml";
        icon.href = "/favicon.svg";
        document.head.appendChild(icon);
    }

    function escapeHtml(value) {
        return value.replace(/[&<>"']/g, (character) => ({
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            "\"": "&quot;",
            "'": "&#39;"
        })[character]);
    }

    function safeHref(value) {
        try {
            const url = new URL(value, window.location.href);
            if (!["http:", "https:", "file:"].includes(url.protocol)) {
                return null;
            }
            if (url.pathname.toLowerCase().endsWith(".md") && url.origin === window.location.origin) {
                url.pathname = `${url.pathname.slice(0, -3)}.html`;
            }
            return url.href;
        } catch {
            return null;
        }
    }

    function formatInline(value, allowAutoLink = true) {
        const fragments = [];
        const stash = (html) => {
            const marker = `\u0000${fragments.length}\u0000`;
            fragments.push(html);
            return marker;
        };

        let text = value.replace(/`([^`]+)`/g, (_, code) =>
            stash(`<code>${escapeHtml(code)}</code>`));
        text = text.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, label, rawHref) => {
            const href = safeHref(rawHref.trim());
            if (!href) {
                return label;
            }
            const parsed = new URL(href, window.location.href);
            const isExternal = parsed.origin !== window.location.origin;
            const targetAttr = isExternal ? ` target="_blank" rel="noopener noreferrer"` : "";
            return stash(`<a href="${escapeHtml(href)}"${targetAttr}>${formatInline(label, false)}</a>`);
        });

        text = escapeHtml(text)
            .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
            .replace(/\*(.+?)\*/g, "<em>$1</em>");

        if (allowAutoLink) {
            text = text.replace(/https?:\/\/[^\s<>"']+/g, (rawUrl) => {
                const trailing = rawUrl.match(/[.,;:!?]+$/)?.[0] || "";
                const bare = rawUrl.slice(0, rawUrl.length - trailing.length);
                const href = safeHref(bare);
                return href
                    ? `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${bare}</a>${trailing}`
                    : rawUrl;
            });
        }

        return text.replace(/\u0000(\d+)\u0000/g, (_, index) => fragments[Number(index)]);
    }

    function splitTableRow(line) {
        return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
    }

    function isTableDelimiter(line) {
        const cells = splitTableRow(line);
        return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
    }

    function parseListItem(line) {
        const match = line.match(/^([ \t]*)([-*+]|\d+[.)])\s+(.+)$/);
        if (!match) {
            return null;
        }
        const indent = match[1].replace(/\t/g, "  ").length;
        return {
            indent,
            ordered: /^\d/.test(match[2]),
            text: match[3]
        };
    }

    function renderList(lines, startIndex, baseIndent, ordered) {
        const tag = ordered ? "ol" : "ul";
        const items = [];
        let index = startIndex;

        while (index < lines.length) {
            const item = parseListItem(lines[index]);
            if (!item || item.indent < baseIndent || (item.indent === baseIndent && item.ordered !== ordered)) {
                break;
            }
            if (item.indent > baseIndent) {
                const nested = renderList(lines, index, item.indent, item.ordered);
                if (items.length > 0) {
                    items[items.length - 1] = items[items.length - 1].replace(/<\/li>$/, `${nested.html}</li>`);
                } else {
                    items.push(`<li>${nested.html}</li>`);
                }
                index = nested.nextIndex;
                continue;
            }
            items.push(`<li>${formatInline(item.text)}</li>`);
            index += 1;
        }

        return { html: `<${tag}>${items.join("")}</${tag}>`, nextIndex: index };
    }

    function renderBlocks(lines) {
        const output = [];
        let index = 0;

        while (index < lines.length) {
            const line = lines[index];
            const trimmed = line.trim();
            if (!trimmed) {
                index += 1;
                continue;
            }

            const heading = trimmed.match(/^(#{1,6})\s+(.+?)\s*#*$/);
            if (heading) {
                const level = heading[1].length;
                output.push(`<h${level}>${formatInline(heading[2])}</h${level}>`);
                index += 1;
                continue;
            }

            if (/^(?:---+|\*\*\*+|___+)\s*$/.test(trimmed)) {
                output.push("<hr>");
                index += 1;
                continue;
            }

            if (/^```/.test(trimmed)) {
                const codeLines = [];
                index += 1;
                while (index < lines.length && !/^```/.test(lines[index].trim())) {
                    codeLines.push(lines[index]);
                    index += 1;
                }
                if (index < lines.length) {
                    index += 1;
                }
                output.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
                continue;
            }

            if (trimmed.startsWith("|") && index + 1 < lines.length && isTableDelimiter(lines[index + 1])) {
                const headers = splitTableRow(line);
                index += 2;
                const rows = [];
                while (index < lines.length && lines[index].trim().startsWith("|")) {
                    rows.push(splitTableRow(lines[index]));
                    index += 1;
                }
                output.push(
                    `<table><thead><tr>${headers.map((cell) => `<th>${formatInline(cell)}</th>`).join("")}</tr></thead>` +
                    `<tbody>${rows.map((row) => `<tr>${headers.map((_, column) =>
                        `<td>${formatInline(row[column] || "")}</td>`).join("")}</tr>`).join("")}</tbody></table>`
                );
                continue;
            }

            if (/^>\s?/.test(trimmed)) {
                const quoteLines = [];
                while (index < lines.length && /^>\s?/.test(lines[index].trim())) {
                    quoteLines.push(lines[index].trim().replace(/^>\s?/, ""));
                    index += 1;
                }
                output.push(`<blockquote>${renderBlocks(quoteLines)}</blockquote>`);
                continue;
            }

            const listItem = parseListItem(line);
            if (listItem) {
                const rendered = renderList(lines, index, listItem.indent, listItem.ordered);
                output.push(rendered.html);
                index = rendered.nextIndex;
                continue;
            }

            const paragraph = [trimmed];
            index += 1;
            while (index < lines.length) {
                const next = lines[index].trim();
                if (!next || /^(#{1,6})\s|^```|^>\s?|^(?:---+|\*\*\*+|___+)\s*$/.test(next) ||
                    /^([-*+]|\d+[.)])\s+/.test(next) ||
                    (next.startsWith("|") && index + 1 < lines.length && isTableDelimiter(lines[index + 1]))) {
                    break;
                }
                paragraph.push(next);
                index += 1;
            }
            output.push(`<p>${formatInline(paragraph.join(" "))}</p>`);
        }

        return output.join("\n");
    }

    const TRANSLIT = {
        а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "yo", ж: "zh", з: "z", и: "i",
        й: "y", к: "k", л: "l", м: "m", н: "n", о: "o", п: "p", р: "r", с: "s", т: "t",
        у: "u", ф: "f", х: "kh", ц: "ts", ч: "ch", ш: "sh", щ: "shch", ъ: "", ы: "y",
        ь: "", э: "e", ю: "yu", я: "ya"
    };

    function slugify(text, used) {
        const mapped = String(text || "").toLowerCase().split("").map((ch) => TRANSLIT[ch] ?? ch).join("");
        const base = mapped.replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "section";
        let candidate = base;
        let idx = 2;
        while (used.has(candidate)) {
            candidate = `${base}-${idx}`;
            idx += 1;
        }
        used.add(candidate);
        return candidate;
    }

    function enhanceHeadingsAndToc() {
        const headings = [...article.querySelectorAll("h2, h3")];
        const used = new Set();
        const entries = [];

        for (const h of headings) {
            const label = h.textContent.trim();
            if (!label) continue;
            const id = slugify(label, used);
            h.id = id;
            const anchor = document.createElement("a");
            anchor.className = "heading-anchor";
            anchor.href = `#${id}`;
            anchor.setAttribute("aria-label", `Ссылка на раздел: ${label}`);
            anchor.textContent = "#";
            h.appendChild(anchor);
            entries.push({ id, label, level: h.tagName.toLowerCase() });
        }

        if (entries.length >= 2) {
            const nav = document.createElement("nav");
            nav.className = "guide-toc";
            nav.setAttribute("aria-label", "Содержание");
            const heading = document.createElement("p");
            heading.className = "guide-toc-title";
            heading.textContent = "Содержание";
            const list = document.createElement("ul");
            list.className = "guide-toc-list";
            for (const entry of entries) {
                const li = document.createElement("li");
                li.className = `toc-${entry.level}`;
                const a = document.createElement("a");
                a.href = `#${entry.id}`;
                a.textContent = entry.label;
                li.appendChild(a);
                list.appendChild(li);
            }
            nav.append(heading, list);
            const h1 = article.querySelector("h1");
            if (h1 && h1.nextSibling) {
                article.insertBefore(nav, h1.nextSibling);
            } else {
                article.prepend(nav);
            }
        }
    }

    function enhanceCodeBlocks() {
        for (const pre of [...article.querySelectorAll("pre")]) {
            const wrapper = document.createElement("div");
            wrapper.className = "code-block";
            pre.parentNode.insertBefore(wrapper, pre);
            wrapper.appendChild(pre);

            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "code-copy-btn";
            btn.textContent = "Копировать";
            btn.addEventListener("click", async () => {
                const code = pre.querySelector("code")?.textContent ?? pre.textContent ?? "";
                let copied = false;
                try {
                    if (navigator.clipboard?.writeText) {
                        await navigator.clipboard.writeText(code);
                        copied = true;
                    }
                } catch {}
                if (!copied) {
                    try {
                        const ta = document.createElement("textarea");
                        ta.value = code;
                        ta.setAttribute("readonly", "");
                        ta.style.position = "fixed";
                        ta.style.opacity = "0";
                        document.body.appendChild(ta);
                        ta.select();
                        copied = document.execCommand("copy");
                        document.body.removeChild(ta);
                    } catch {}
                }
                if (copied) {
                    btn.textContent = "Скопировано ✓";
                    btn.classList.add("copied");
                } else {
                    btn.textContent = "Ошибка";
                }
                clearTimeout(Number(btn.dataset.copyTimer || 0));
                btn.dataset.copyTimer = String(setTimeout(() => {
                    btn.textContent = "Копировать";
                    btn.classList.remove("copied");
                }, 1500));
            });
            wrapper.appendChild(btn);
        }
    }

    async function loadGuide() {
        if (!article || !status || !sourcePath) {
            throw new Error("На странице не настроен источник руководства.");
        }

        const response = await fetch(new URL(sourcePath, window.location.href));
        if (!response.ok) {
            throw new Error(`Источник руководства вернул HTTP ${response.status}.`);
        }

        article.innerHTML = renderBlocks((await response.text()).replace(/\r\n/g, "\n").split("\n"));
        const title = article.querySelector("h1");
        if (title) {
            document.title = `${title.textContent} — QA Kit`;
        }
        enhanceHeadingsAndToc();
        enhanceCodeBlocks();
        status.hidden = true;

        if (window.location.hash) {
            const target = document.getElementById(decodeURIComponent(window.location.hash.slice(1)));
            if (target) {
                target.scrollIntoView();
            }
        }
    }

    loadGuide().catch((error) => {
        console.error("Не удалось загрузить страницу руководства:", error);
        if (status) {
            status.textContent = `Не удалось открыть инструкцию: ${error.message}`;
            status.setAttribute("role", "alert");
        }
    });
})();
