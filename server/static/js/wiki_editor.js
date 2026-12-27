(function () {
    const bar = document.getElementById("wiki-editor");
    const form = bar && bar.closest("form");
    const textarea = form && form.querySelector("textarea[name=content]");
    if (!textarea) {
        return;
    }

    const preview = document.createElement("div");
    preview.className = "wiki-preview wiki-content d-none";
    textarea.before(bar);
    textarea.after(preview);
    bar.classList.remove("d-none");

    function replaceSelection(text, selectFrom, selectTo) {
        const start = textarea.selectionStart;
        textarea.focus();
        if (!document.execCommand("insertText", false, text)) {
            textarea.setRangeText(text, start, textarea.selectionEnd, "end");
        }
        textarea.setSelectionRange(start + selectFrom, start + selectTo);
        textarea.dispatchEvent(new Event("input", {bubbles: true}));
    }

    function wrap(before, after, placeholder) {
        const selected = textarea.value.slice(textarea.selectionStart, textarea.selectionEnd) || placeholder;
        replaceSelection(before + selected + after, before.length, before.length + selected.length);
    }

    function previousLine(lineStart) {
        return textarea.value.slice(textarea.value.lastIndexOf("\n", lineStart - 2) + 1, Math.max(lineStart - 1, 0));
    }

    function prefixLines(makePrefix, sameKind) {
        const value = textarea.value;
        const start = value.lastIndexOf("\n", textarea.selectionStart - 1) + 1;
        let selectionEnd = textarea.selectionEnd;
        if (selectionEnd > textarea.selectionStart && value[selectionEnd - 1] === "\n") {
            selectionEnd -= 1;
        }
        let end = value.indexOf("\n", selectionEnd);
        end = end === -1 ? value.length : end;
        textarea.setSelectionRange(start, end);
        const before = start > 0 ? previousLine(start) : "";
        const continues = sameKind !== null && sameKind.test(before);
        const lead = before.trim() !== "" && !continues ? "\n" : "";
        const lines = value.slice(start, end).split("\n");
        const text = lead + lines.map((line, index) => makePrefix(index, before) + line).join("\n");
        replaceSelection(text, text.length, text.length);
    }

    function insertBlock(block) {
        const start = textarea.selectionStart;
        const before = textarea.value.slice(0, start);
        let lead = "\n\n";
        if (before.trim() === "" || before.endsWith("\n\n")) {
            lead = "";
        } else if (before.endsWith("\n")) {
            lead = "\n";
        }
        const after = textarea.value.slice(textarea.selectionEnd);
        let trail = "\n\n";
        if (after === "" || after.startsWith("\n\n")) {
            trail = "";
        } else if (after.startsWith("\n")) {
            trail = "\n";
        }
        const head = lead + block + "\n\n";
        replaceSelection(head + trail, head.length, head.length);
    }

    const actions = {
        bold: () => wrap("**", "**", bar.dataset.text),
        italic: () => wrap("*", "*", bar.dataset.text),
        heading: () => prefixLines(() => "## ", null),
        link: () => {
            const selected = textarea.value.slice(textarea.selectionStart, textarea.selectionEnd) || bar.dataset.text;
            const text = "[" + selected + "](https://)";
            replaceSelection(text, selected.length + 3, text.length - 1);
        },
        quote: () => prefixLines(() => "> ", /^\s*>/),
        code: () => {
            const selected = textarea.value.slice(textarea.selectionStart, textarea.selectionEnd);
            if (selected.includes("\n")) {
                insertBlock("```\n" + selected + "\n```");
            } else {
                wrap("`", "`", bar.dataset.text);
            }
        },
        ul: () => prefixLines(() => "- ", /^\s*[-*+]\s/),
        ol: () =>
            prefixLines((index, before) => {
                const previous = before.match(/^\s*(\d+)\.\s/);
                return (previous ? Number(previous[1]) : 0) + index + 1 + ". ";
            }, /^\s*\d+\.\s/),
        table: () => {
            const column = bar.dataset.column;
            insertBlock("| " + column + " | " + column + " |\n| --- | --- |\n|  |  |");
        },
        tiles: () => wrap("{{t:", "}}", "123m456p789s11z"),
    };

    bar.querySelectorAll("[data-md]").forEach((button) => {
        button.addEventListener("click", () => actions[button.dataset.md]());
    });

    textarea.addEventListener("keydown", (event) => {
        if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) {
            return;
        }
        const action = {b: "bold", i: "italic", k: "link"}[event.key.toLowerCase()];
        if (action) {
            event.preventDefault();
            actions[action]();
        }
    });

    const letters = {
        а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "e", ж: "zh", з: "z", и: "i", й: "i", к: "k",
        л: "l", м: "m", н: "n", о: "o", п: "p", р: "r", с: "s", т: "t", у: "u", ф: "f", х: "kh", ц: "ts",
        ч: "ch", ш: "sh", щ: "shh", ъ: "ie", ь: "", ы: "y", э: "e", ю: "yu", я: "ya",
    };
    const titleInput = form.querySelector("[name=title]");
    const slugInput = form.querySelector("[name=slug]");
    function slugFromTitle(title) {
        return Array.from(title.toLowerCase(), (letter) => letters[letter] ?? letter)
            .join("")
            .normalize("NFKD")
            .replace(/\p{M}/gu, "")
            .replace(/[^a-z0-9]+/g, "-")
            .replace(/^-+|-+$/g, "")
            .slice(0, 100)
            .replace(/-+$/, "");
    }

    if (titleInput && slugInput) {
        let slugEdited = slugInput.value !== "" && slugInput.value !== slugFromTitle(titleInput.value);
        slugInput.addEventListener("input", () => {
            slugEdited = slugInput.value !== "";
        });
        titleInput.addEventListener("input", () => {
            if (!slugEdited) {
                slugInput.value = slugFromTitle(titleInput.value);
            }
        });
    }

    let previewRequest = 0;

    async function loadPreview() {
        const request = previewRequest;
        if (!textarea.value.trim()) {
            preview.textContent = bar.dataset.empty;
            return;
        }
        preview.textContent = bar.dataset.loading;
        const body = new FormData();
        body.append("content", textarea.value);
        body.append("csrfmiddlewaretoken", form.querySelector("[name=csrfmiddlewaretoken]").value);
        try {
            const response = await fetch(bar.dataset.previewUrl, {method: "POST", body: body, redirect: "error"});
            if (response.status === 413) {
                if (request === previewRequest) {
                    preview.textContent = bar.dataset.tooLong;
                }
                return;
            }
            if (!response.ok) {
                throw new Error(String(response.status));
            }
            const html = await response.text();
            if (request === previewRequest) {
                preview.innerHTML = html;
            }
        } catch (error) {
            if (request === previewRequest) {
                preview.textContent = bar.dataset.error;
            }
        }
    }

    bar.querySelectorAll("[data-wiki-tab]").forEach((tab) => {
        tab.addEventListener("click", () => {
            const showPreview = tab.dataset.wikiTab === "preview";
            bar.querySelectorAll("[data-wiki-tab]").forEach((other) => other.classList.toggle("active", other === tab));
            bar.querySelector(".wiki-toolbar").classList.toggle("invisible", showPreview);
            preview.style.minHeight = textarea.offsetHeight + "px";
            textarea.classList.toggle("d-none", showPreview);
            preview.classList.toggle("d-none", !showPreview);
            previewRequest += 1;
            if (showPreview) {
                loadPreview();
            } else {
                textarea.focus();
            }
        });
    });

    textarea.addEventListener("invalid", () => {
        if (textarea.classList.contains("d-none")) {
            bar.querySelector("[data-wiki-tab=write]").click();
        }
    });
})();
