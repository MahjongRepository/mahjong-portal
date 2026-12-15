(function () {
    function revealInside(container, element) {
        if (!container || !element || container.scrollHeight <= container.clientHeight) {
            return;
        }
        const offset = element.getBoundingClientRect().top - container.getBoundingClientRect().top;
        container.scrollTop += offset - container.clientHeight / 3;
    }

    const desktop = window.matchMedia("(min-width: 768px)");
    const tocOpenLimit = 12;
    const toc = document.querySelector(".wiki-toc");
    if (toc && desktop.matches && toc.querySelectorAll("a").length <= tocOpenLimit) {
        toc.open = true;
    }

    const boundedTableRatio = 1.5;
    const pinnedColumnShare = 0.4;

    function markWideTables() {
        document.querySelectorAll(".wiki-content .wiki-table").forEach(function (table) {
            table.classList.remove("wiki-table-wide", "wiki-table-pin-first");
            const visibleWidth = table.clientWidth;
            const fullWidth = table.scrollWidth;
            if (fullWidth <= visibleWidth + 1) {
                return;
            }

            const firstCells = Array.from(table.querySelectorAll("tr > :first-child"));
            const widest = Math.max.apply(null, firstCells.map(function (cell) {
                return cell.getBoundingClientRect().width;
            }));
            if (fullWidth > visibleWidth * boundedTableRatio) {
                table.classList.add("wiki-table-wide");
            }
            if (widest <= visibleWidth * pinnedColumnShare) {
                table.classList.add("wiki-table-pin-first");
            }
        });
    }

    let tablesQueued = false;

    function queueWideTables() {
        if (tablesQueued) {
            return;
        }
        tablesQueued = true;
        window.requestAnimationFrame(function () {
            tablesQueued = false;
            markWideTables();
        });
    }

    function revealTarget() {
        let id;
        try {
            id = decodeURIComponent(window.location.hash.slice(1));
        } catch (error) {
            if (error instanceof URIError) {
                return;
            }
            throw error;
        }
        const target = id && document.getElementById(id);
        if (target && target.closest(".wiki-content table")) {
            target.scrollIntoView({block: "center", behavior: "instant"});
        }
    }

    markWideTables();
    revealTarget();
    window.addEventListener("load", function () {
        markWideTables();
        window.setTimeout(revealTarget, 0);
    });
    const content = document.querySelector(".wiki-content");
    if (content) {
        content.addEventListener("load", queueWideTables, true);
        if ("ResizeObserver" in window) {
            new ResizeObserver(queueWideTables).observe(content);
        }
    }
    window.addEventListener("hashchange", revealTarget);

    const nav = document.querySelector("[data-wiki-nav]");
    if (!nav) {
        return;
    }

    const treeScroll = nav.querySelector(".wiki-nav-body");
    const current = nav.querySelector(".wiki-tree-row.current");

    nav.addEventListener("click", function (event) {
        const toggle = event.target.closest(".wiki-tree-toggle");
        if (!toggle) {
            return;
        }

        const list = document.getElementById(toggle.getAttribute("aria-controls"));
        const expanded = toggle.getAttribute("aria-expanded") === "true";
        toggle.setAttribute("aria-expanded", String(!expanded));
        list.hidden = expanded;
    });

    const navToggle = document.querySelector(".wiki-nav-toggle");
    if (!navToggle) {
        return;
    }

    function setNavOpen(open) {
        nav.classList.toggle("wiki-nav-open", open);
        navToggle.setAttribute("aria-expanded", String(open));
        if (open) {
            revealInside(treeScroll, current);
        }
    }

    nav.classList.add("wiki-nav-collapsible");
    navToggle.hidden = false;
    navToggle.addEventListener("click", function () {
        setNavOpen(!nav.classList.contains("wiki-nav-open"));
    });
    function closeOnOutside(event) {
        if (nav.classList.contains("wiki-nav-open") && !nav.contains(event.target) && !navToggle.contains(event.target)) {
            setNavOpen(false);
        }
    }
    document.addEventListener("click", closeOnOutside);
    document.addEventListener("focusin", closeOnOutside);
    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && nav.classList.contains("wiki-nav-open")) {
            setNavOpen(false);
            navToggle.focus();
        }
    });

    revealInside(treeScroll, current);
    desktop.addEventListener("change", function () {
        revealInside(treeScroll, current);
    });
})();
