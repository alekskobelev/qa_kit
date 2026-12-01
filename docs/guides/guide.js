(() => {
    const article = document.getElementById("guide-content");
    const status = document.getElementById("guide-status");
    const sourcePath = document.body.dataset.source;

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

    function formatInline(value) {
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
            return stash(`<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${formatInline(label)}</a>`);
        });

        text = escapeHtml(text)
            .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
            .replace(/\*(.+?)\*/g, "<em>$1</em>")
            .replace(/https?:\/\/[^\s<>"']+/g, (rawUrl) => {
                const trailing = rawUrl.match(/[.,;:!?]+$/)?.[0] || "";
                const value = rawUrl.slice(0, rawUrl.length - trailing.length);
                const href = safeHref(value);
                return href
                    ? `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${value}</a>${trailing}`
                    : rawUrl;
            });

        return text.replace(/\u0000(\d+)\u0000/g, (_, index) => fragments[Number(index)]);
    }

    function splitTableRow(line) {
        return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
    }

    function isTableDelimiter(line) {
        const cells = splitTableRow(line);
        return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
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

            const listItem = trimmed.match(/^([-*+]|\d+[.)])\s+(.+)$/);
            if (listItem) {
                const ordered = /^\d/.test(listItem[1]);
                const tag = ordered ? "ol" : "ul";
                const items = [];
                while (index < lines.length) {
                    const match = lines[index].trim().match(/^([-*+]|\d+[.)])\s+(.+)$/);
                    if (!match || /^\d/.test(match[1]) !== ordered) {
                        break;
                    }
                    items.push(`<li>${formatInline(match[2])}</li>`);
                    index += 1;
                }
                output.push(`<${tag}>${items.join("")}</${tag}>`);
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
        status.hidden = true;
    }

    loadGuide().catch((error) => {
        console.error("Не удалось загрузить страницу руководства:", error);
        if (status) {
            status.textContent = `Не удалось открыть инструкцию: ${error.message}`;
            status.setAttribute("role", "alert");
        }
    });
})();
