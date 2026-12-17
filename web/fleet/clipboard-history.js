"use strict";

(() => {
    const $ = id => document.getElementById(id);
    const table = document.querySelector(".history-table");
    const body = $("history-body");
    const search = $("search");
    const filters = document.querySelectorAll("[data-type]");
    const dialog = $("detail");
    const removal = $("remove");
    const privacy = $("privacy");
    const date = new Intl.DateTimeFormat("zh-CN", {month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit", second:"2-digit", hour12:false});
    const type = kind => ({Text:"文本", Image:"图片", File:"文件", Files:"多文件", Group:"文件组"})[kind] || "其他";
    const category = kind => kind === "Text" ? "text" : kind === "Image" ? "image" : "file";
    function size(bytes) {
        if (!Number.isFinite(bytes)) return "—";
        if (bytes < 1024) return bytes + " B";
        if (bytes < 1048576) return +(bytes/1024).toFixed(1) + " KB";
        return +(bytes/1048576).toFixed(1) + " MB";
    }

    let current, records = [], selected = "all", concealed = false;
    let timer, pending, lastList = 0, detailRequest, message = "", version = "";
    let generation = new AbortController();
    let action, candidate, detailRecord, feedbackTimer;
    const thumbnails = new Map();

    async function read(path, data, signal) {
        const response = await fetch("/api/v1/clipboard/" + path, {
            method:"POST", headers:{"Content-Type":"application/json"},
            cache:"no-store", body:JSON.stringify(data),
            signal:AbortSignal.any([signal, AbortSignal.timeout(9000)])
        });
        if (!response.ok) throw new Error(String(response.status));
        return (await response.json()).data;
    }

    // Only load thumbnails near the visible rows. Discard any pending work
    // when the table changes or the user hides the clipboard.
    const queue = new Map();
    let busy = 0;
    const observer = new IntersectionObserver(entries => {
        for (const {target, isIntersecting} of entries) {
            if (isIntersecting && target.isConnected && !target.hasAttribute("src")) queue.set(target, target.dataset.key);
            else queue.delete(target);
        }
        loadVisible();
    }, {root:table, rootMargin:"80px"});

    function loadVisible() {
        while (busy < 2 && queue.size && !concealed && !document.hidden) {
            const [img, id] = queue.entries().next().value;
            queue.delete(img);
            if (!img.isConnected) continue;
            observer.unobserve(img);
            if (thumbnails.has(id)) {
                img.src = thumbnails.get(id);
                continue;
            }
            const signal = generation.signal;
            busy++;
            read("preview", {id, thumb:true}, signal).then(data => {
                if (signal.aborted || !img.isConnected) return;
                if (!data.image) {
                    img.remove();
                    return;
                }
                if (thumbnails.size >= 120) thumbnails.delete(thumbnails.keys().next().value);
                thumbnails.set(id, data.image);
                img.src = data.image;
            }).catch(() => img.remove()).finally(() => {
                busy--;
                loadVisible();
            });
        }
    }

    function entry(record) {
        const tr = $("record").content.firstElementChild.cloneNode(true);
        const isCurrent = record.id === current?.id;
        tr.dataset.key = record.id;
        tr.dataset.current = String(isCurrent);
        const time = tr.querySelector("time");
        if (record.used) {
            time.dateTime = record.used;
            time.textContent = date.format(new Date(record.used));
            time.title = new Date(record.used).toLocaleString("zh-CN", {hour12:false});
        }
        tr.querySelector(".now").hidden = !isCurrent;
        tr.querySelector(".type").textContent = type(record.kind);
        const excerpt = tr.querySelector(".excerpt");
        const snippet = tr.querySelector(".snippet");
        snippet.textContent = record.text || (record.kind === "Image" ? "图片" : "空内容");
        if (record.starred) {
            const star = document.createElement("span");
            star.textContent = "★";
            star.className = "star";
            star.title = "已收藏";
            excerpt.prepend(star);
        }
        if (record.kind === "Image") {
            const img = document.createElement("img");
            img.alt = "";
            img.dataset.key = record.id;
            img.addEventListener("error", () => img.remove());
            excerpt.prepend(img);
            if (isCurrent && current.image) img.src = current.image;
            else if (thumbnails.has(record.id)) img.src = thumbnails.get(record.id);
            else if (record.needsData) observer.observe(img);
            else img.remove();
        }
        tr.querySelector(".size").textContent = size(record.size);
        const copy = tr.querySelector(".copy-row");
        const remove = tr.querySelector(".delete-row");
        copy.disabled = remove.disabled = Boolean(action) || !Number.isInteger(record.revision);
        copy.addEventListener("click", () => apply("copy", record));
        remove.addEventListener("click", () => confirmRemove(record));
        tr.addEventListener("click", e => {
            if (e.target.closest("td:last-child") || action) return;
            if (e.target.closest(".excerpt") || window.getSelection().isCollapsed) show(record);
        });
        return tr;
    }

    function render(reset = false) {
        const query = search.value.trim().toLowerCase();
        const active = current && records.find(r => r.id === current.id);
        const all = current ? [active || current, ...records.filter(r => r.id !== current.id)] : records;
        const shown = all.filter(r => (selected === "all" || (selected === "star" ? r.starred : selected === category(r.kind))) &&
            (!query || r.text?.toLowerCase().includes(query)));
        $("total").textContent = (shown.length === all.length ? all.length : shown.length + " / " + all.length) + " 条";
        const status = $("history-status");
        status.textContent = message || (shown.length ? "" : all.length ? "没有符合条件的记录" : "暂无同步记录");
        status.hidden = !status.textContent;
        table.hidden = !shown.length;
        // Keep the same record under the reader's eyes if a new copy moves
        // the rows above it. At the top, follow the latest item instead.
        const top = table.scrollTop;
        const edge = table.getBoundingClientRect().top + table.querySelector("thead").offsetHeight;
        const anchor = !reset && top > 0 && Array.from(body.rows).find(row => row.getBoundingClientRect().bottom > edge);
        const offset = anchor && anchor.getBoundingClientRect().top;
        const focused = document.activeElement.closest("tr")?.dataset.key;
        const control = document.activeElement.classList.contains("copy-row") ? ".copy-row" :
            document.activeElement.classList.contains("delete-row") ? ".delete-row" : ".excerpt";
        observer.disconnect();
        queue.clear();
        generation.abort();
        generation = new AbortController();
        body.replaceChildren(...shown.map(entry));
        table.scrollTop = reset ? 0 : top;
        if (anchor) {
            const same = Array.from(body.rows).find(row => row.dataset.key === anchor.dataset.key);
            if (same && same.dataset.current !== "true") table.scrollTop += same.getBoundingClientRect().top - offset;
        }
        if (focused) Array.from(body.rows).find(row => row.dataset.key === focused)?.querySelector(control).focus({preventScroll:true});
    }

    function resetDetail() {
        detailRequest?.abort();
        detailRequest = null;
        $("image").hidden = $("text").hidden = $("copy").hidden = true;
        $("text").textContent = $("detail-meta").textContent = $("detail-title").textContent = "";
        $("image").removeAttribute("src");
        detailRecord = null;
        $("content-state").textContent = "";
        $("content-state").hidden = true;
    }

    function detailMessage(text) {
        $("content-state").hidden = false;
        $("content-state").textContent = text;
    }

    async function show(record) {
        resetDetail();
        detailRecord = record;
        $("copy").hidden = !Number.isInteger(record.revision);
        $("detail-title").textContent = type(record.kind);
        $("detail-meta").textContent = [record.used && date.format(new Date(record.used)),size(record.size)].filter(Boolean).join(" · ");
        dialog.showModal();
        const controller = new AbortController();
        detailRequest = controller;
        try {
            let data = record;
            if (record.id === current?.id && !current.needsData) data = current;
            else if (record.needsData) {
                detailMessage("正在读取…");
                data = await read("preview", {id:record.id}, controller.signal);
            }
            if (controller.signal.aborted) return;
            $("content-state").hidden = true;
            if (data.limited) detailMessage("内容超过 12 MB 或格式不支持预览。");
            if (data.image) {
                $("image").src = data.image;
                $("image").hidden = false;
            } else if (data.text) {
                $("text").textContent = data.text;
                $("text").hidden = false;
            } else if (!data.limited) detailMessage("暂无可显示的内容");
        } catch {
            if (!controller.signal.aborted) detailMessage("无法读取该记录，请刷新后再试。");
        }
    }
    $("image").addEventListener("error", () => detailMessage("图片无法解码。"));
    $("close").addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", resetDetail);
    $("copy").addEventListener("click", () => {
        if (!detailRecord || action) return;
        const record = detailRecord;
        dialog.close();
        apply("copy", record);
    });

    function feedback(text, error = false) {
        clearTimeout(feedbackTimer);
        $("feedback").textContent = text;
        $("feedback").dataset.error = String(error);
        $("feedback").hidden = !text;
        if (text) feedbackTimer = setTimeout(() => feedback(""), error ? 5200 : 2800);
    }

    function confirmRemove(record) {
        if (action) return;
        candidate = record;
        $("remove-title").textContent = record.starred ? "删除这条已收藏的记录？" : "删除这条同步记录？";
        $("remove-summary").textContent = record.text?.slice(0, 160) || type(record.kind) + " · " + size(record.size);
        removal.showModal();
    }
    $("cancel-remove").addEventListener("click", () => removal.close());
    removal.addEventListener("close", () => {
        candidate = null;
        $("remove-summary").textContent = "";
    });
    $("confirm-remove").addEventListener("click", () => {
        const record = candidate;
        removal.close();
        if (record) apply("delete", record);
    });

    // SyncClipboard publishes the original type to every listening client.
    // Also make plain text available immediately on the requesting computer.
    async function localText(text) {
        if (!text || !document.hasFocus()) return false;
        const temp = document.createElement("pre");
        function plain(event) {
            if (!event.clipboardData) return;
            event.clipboardData.setData("text/plain", text);
            event.preventDefault();
        }
        try {
            if (navigator.clipboard?.writeText) {
                await navigator.clipboard.writeText(text);
                return true;
            }
            temp.textContent = text;
            temp.style.cssText = "position:fixed;left:-10000px;top:0;user-select:text";
            document.body.append(temp);
            window.getSelection().selectAllChildren(temp);
            document.addEventListener("copy", plain, {once:true});
            return document.execCommand("copy");
        } catch {
            return false;
        } finally {
            document.removeEventListener("copy", plain);
            temp.remove();
        }
    }

    async function apply(verb, record) {
        if (action || concealed || document.hidden || !Number.isInteger(record.revision)) return;
        clearTimeout(timer);
        pending?.abort();
        pending = null;
        const controller = new AbortController();
        action = controller;
        const remove = verb === "delete";
        const input = {id:record.id, revision:record.revision};
        if (remove) input.confirm = true;
        body.querySelectorAll(".row-actions button").forEach(b => b.disabled = true);
        feedback("");
        try {
            const receipt = await read(verb, input, controller.signal);
            if (controller.signal.aborted) return;
            if (receipt.id !== record.id || receipt.removed !== remove) throw Error();
            records = records.filter(r => r.id !== record.id);
            if (remove) {
                thumbnails.delete(record.id);
                if (current?.id === record.id) current = null;
                feedback("已从同步历史删除");
            } else {
                const updated = {...record, revision:receipt.revision, used:receipt.used};
                records.unshift(updated);
                current = updated;
                table.scrollTop = 0;
                feedback("已移至顶部，正在同步");
                if (record.kind === "Text") {
                    const full = record.needsData ? await read("preview", {id:record.id}, controller.signal).catch(() => null) : record;
                    if (full && !full.limited && !controller.signal.aborted &&
                        await localText(full.text) && !controller.signal.aborted) {
                        feedback("已复制并移至顶部");
                    }
                }
            }
        } catch (err) {
            if (controller.signal.aborted) return;
            const reason = {"409":"记录已变化，请重新选择。","429":"正在处理其他操作，请稍后再试。","403":"当前设备无权操作。"};
            feedback(reason[err.message] || "未能确认操作结果，正在重新检查。", true);
        } finally {
            if (action === controller) {
                action = null;
                version = "";
                render(!remove && current?.id === record.id);
                sync(true);
            }
        }
    }

    function clear() {
        clearTimeout(timer);
        pending?.abort();
        pending = null;
        action?.abort();
        action = null;
        feedback("");
        removal.close();
        candidate = null;
        $("remove-summary").textContent = "";
        generation.abort();
        queue.clear();
        observer.disconnect();
        thumbnails.clear();
        dialog.close();
        resetDetail();
        current = null;
        version = "";
        records = [];
        lastList = 0;
        message = "";
        body.replaceChildren();
        table.hidden = true;
        $("total").textContent = "";
        $("history-status").hidden = false;
        $("history-status").textContent = concealed ? "内容已隐藏，已暂停读取。" : "正在读取同步历史…";
        search.value = "";
    }

    async function sync(force = false) {
        if (concealed || document.hidden || window.top !== window || pending || action) return;
        clearTimeout(timer);
        const controller = new AbortController();
        pending = controller;
        let changed = false;
        let warning = "";
        try {
            try {
                const result = await read("current", {known:version}, controller.signal);
                if (controller.signal.aborted) return;
                changed = result.kind !== "Unchanged";
                if (changed) {
                    version = result.version;
                    current = result.kind === "Empty" || result.kind === "Unknown" ||
                        (result.kind === "Text" && !result.text && !result.limited) ? null : result;
                }
            } catch (err) {
                if (controller.signal.aborted || err.message === "403") throw err;
                current = null;
                version = "";
                warning = "当前内容暂时不可用，以下为服务端历史。";
            }
            if (changed || force || message !== warning || Date.now() - lastList >= 30000) {
                const list = await read("history", {}, controller.signal);
                if (controller.signal.aborted) return;
                if (!Array.isArray(list)) throw Error();
                lastList = Date.now();
                if (message !== warning || changed || force || JSON.stringify(records) !== JSON.stringify(list)) {
                    records = list;
                    message = warning;
                    render();
                }
            }
        } catch (err) {
            if (!controller.signal.aborted) {
                if (err.message === "403") {
                    clear();
                    $("history-status").textContent = "仅限四台登记电脑查看同步内容。";
                    return;
                }
                records = [];
                lastList = 0;
                message = "暂时无法读取同步历史，正在重试…";
                render();
            }
        } finally {
            if (controller === pending) {
                pending = null;
                timer = setTimeout(sync, 2000);
            }
        }
    }

    search.addEventListener("input", () => render(true));
    for (const button of filters) button.addEventListener("click", () => {
        selected = button.dataset.type;
        for (const other of filters) other.setAttribute("aria-pressed", String(other === button));
        render(true);
    });

    privacy.addEventListener("click", () => {
        concealed = !concealed;
        privacy.textContent = concealed ? "显示内容" : "隐藏内容";
        search.disabled = concealed;
        filters.forEach(b => b.disabled = concealed);
        clear();
        if (!concealed) sync(true);
    });
    $("refresh").addEventListener("click", () => sync(true));
    document.addEventListener("visibilitychange", () => document.hidden ? clear() : sync(true));
    window.addEventListener("pagehide", clear);
    window.addEventListener("pageshow", () => sync(true));
})();
