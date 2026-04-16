// Copyright (c) 2026 Rafli. Accessibilitiy WCAG AAA compliant script.

const API_BASE = "/api";
const appContainer = document.getElementById("app-container");
const ariaAnnouncer = document.getElementById("aria-announcer");

function announce(message) {
    ariaAnnouncer.textContent = message;
}

function getToken() {
    return localStorage.getItem("token");
}

function clearToken() {
    localStorage.removeItem("token");
    announce("You have been signed out.");
}

async function fetchApi(endpoint, options = {}) {
    const token = getToken();
    const headers = {
        "Accept": "application/json",
        ...(options.headers || {})
    };
    
    if (token) {
        headers["Authorization"] = `Bearer ${token}`;
    }

    try {
        const response = await fetch(`${API_BASE}${endpoint}`, { ...options, headers });
        if (response.status === 401) {
            clearToken();
            renderLogin("Session expired. Please sign in again.");
            throw new Error("Unauthorized");
        }
        
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.detail || "Server error occurred.");
        }
        return data;
    } catch (err) {
        if (err.message !== "Unauthorized") {
            announce(`Warning: ${err.message}`);
        }
        throw err;
    }
}

function formatUptime(seconds) {
    const d = Math.floor(seconds / (3600*24));
    const h = Math.floor(seconds % (3600*24) / 3600);
    const m = Math.floor(seconds % 3600 / 60);
    return `${d}d ${h}h ${m}m`;
}

// ── RENDERERS ──

function getTabsHtml(activeTab) {
    return `
        <div class="tabs" role="tablist" aria-label="Dashboard Navigation">
            <button class="tab-btn" role="tab" ${activeTab === 'dashboard' ? 'aria-selected="true" aria-current="page"' : ''} onclick="renderDashboard()">Overview</button>
            <button class="tab-btn" role="tab" ${activeTab === 'modules' ? 'aria-selected="true" aria-current="page"' : ''} onclick="renderModules()">Modules</button>
            <button class="tab-btn" role="tab" ${activeTab === 'store' ? 'aria-selected="true" aria-current="page"' : ''} onclick="renderStore()">Module Store</button>
        </div>
    `;
}

function renderLogin(errorMsg = null) {
    document.getElementById("nav-logout").classList.add("hidden");
    
    let html = `
        <div class="glass-panel" role="region" aria-labelledby="login-title">
            <h2 id="login-title">Dashboard Login</h2>
    `;
    
    if (errorMsg) {
        html += `<div class="error-text" role="alert">${errorMsg}</div>`;
    }
    
    html += `
            <form id="login-form" novalidate>
                <label for="username">Email Address:</label>
                <input type="email" id="username" name="username" required aria-required="true" autocomplete="email">
                
                <label for="password">Password:</label>
                <input type="password" id="password" name="password" required aria-required="true" autocomplete="current-password">
                
                <button type="submit" class="primary" aria-label="Submit login form">Sign In</button>
            </form>
            <p>Don't have admin credentials? Use the <strong>.webregister</strong> command in the bot chat.</p>
        </div>
    `;
    
    appContainer.innerHTML = html;
    announce("Displaying login page.");
    
    document.getElementById("login-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        
        try {
            const res = await fetch(`${API_BASE}/auth/login`, {
                method: "POST",
                body: fd
            });
            const data = await res.json();
            
            if (!res.ok) {
                renderLogin(data.detail || "Invalid credentials.");
            } else {
                localStorage.setItem("token", data.access_token);
                announce("Successfully signed in.");
                renderDashboard();
            }
        } catch (err) {
            renderLogin("Failed to connect to the server.");
        }
    });
}

async function renderDashboard() {
    document.getElementById("nav-logout").classList.remove("hidden");
    appContainer.innerHTML = getTabsHtml('dashboard') + '<div aria-live="polite">Loading telemetry...</div>';
    
    try {
        const stats = await fetchApi("/status");
        
        let html = getTabsHtml('dashboard');
        html += `<div role="region" aria-label="System Telemetry">`;
        
        html += `<div class="metric-grid">
            <div class="metric-card">
                <h3>State</h3>
                <p aria-label="Bot state: ${stats.bot_state}">${stats.bot_state}</p>
            </div>
            <div class="metric-card">
                <h3>Core Version</h3>
                <p>${stats.core_version || "?"}</p>
            </div>
            <div class="metric-card">
                <h3>Uptime</h3>
                <p aria-label="Uptime is ${formatUptime(stats.uptime)}">${formatUptime(stats.uptime)}</p>
            </div>
            <div class="metric-card">
                <h3>Modules loaded</h3>
                <p>${stats.modules_loaded}</p>
            </div>
            <div class="metric-card">
                <h3>Online Users</h3>
                <p>${stats.tt_stats.users !== undefined ? stats.tt_stats.users : '?'}</p>
            </div>
        </div>`;

        if (stats.update_available) {
            html += `<div role="alert" style="background:#2a1a00;border:2px solid #f5a623;color:#f5a623;padding:1rem;border-radius:8px;margin-bottom:1.5rem;">
                ⚠️ <strong>Core update available on GitHub!</strong> Click <em>Update Core</em> below to apply it. The bot will restart automatically.
            </div>`;
            announce("Notice: A core update is available on GitHub.");
        }
        
        html += `
            <div class="glass-panel" style="margin: 0; max-width: 100%;">
                <h2>Quick Engine Actions</h2>
                <div class="action-grid">
                    <button class="action-btn" onclick="renderDashboard()" aria-label="Refresh telemetry">Refresh</button>
                    <button class="action-btn" onclick="runEngineAction('reload_config', 'Configuration reloaded')" aria-label="Reload config.json from disk">Reload config.json</button>
                    <button class="action-btn" onclick="runEngineAction('clean_memory', 'Memory cleaned')" aria-label="Run Python garbage collector">Clear Cache (GC)</button>
                    <button class="action-btn" onclick="checkUpdatesNow()" aria-label="Check GitHub for core updates">Check for Updates</button>
                    ${stats.update_available ? `<button class="action-btn" onclick="runEngineAction('update_core', 'Update flag set. Please restart the bot.')" aria-label="Apply pending core update from GitHub" style="border-color:#f5a623;color:#f5a623;">Update Core ⬆</button>` : ''}
                    <button class="action-btn danger" onclick="runEngineAction('shutdown', 'Bot shutting down')" aria-label="Shut down the BotEngine">Shutdown Bot</button>
                </div>
            </div>
        </div>
        `;
        
        appContainer.innerHTML = html;
        announce(`Dashboard loaded. Uptime is ${formatUptime(stats.uptime)}.`);
    } catch (err) {
        if (err.message === "Unauthorized") return;
        appContainer.innerHTML = getTabsHtml('dashboard') + `<div class="error-text" role="alert">Failed to load telemetry: ${err.message}</div>`;
    }
}

async function renderModules() {
    document.getElementById("nav-logout").classList.remove("hidden");
    appContainer.innerHTML = getTabsHtml('modules') + '<div aria-live="polite">Loading module list...</div>';
    
    try {
        const modules = await fetchApi("/modules");
        let html = getTabsHtml('modules') + `<ul class="module-list" role="list" aria-label="Module List">`;
        
        modules.forEach(m => {
            html += `
                <li class="module-item">
                    <h2>${m.name} <span class="sr-only">Version ${m.version}</span></h2>
                    <p>Status: ${m.suspended ? 'Disabled' : 'Active'}</p>
                    <p>${m.description}</p>
            `;
            if (m.has_web_schema) {
                html += `<button class="primary" onclick="renderModuleConfig('${m.folder}')" aria-label="Open Settings for ${m.name}">Open Settings</button>`;
            }
            html += `</li>`;
        });
        html += `</ul>`;
        
        appContainer.innerHTML = html;
        announce(`Finished loading ${modules.length} modules.`);
    } catch (err) {
        if (err.message === "Unauthorized") return;
        appContainer.innerHTML = getTabsHtml('modules') + `<div class="error-text" role="alert">Failed to load modules: ${err.message}</div>`;
    }
}

async function runEngineAction(action_name, success_msg) {
    if (!confirm(`Are you sure you want to run: ${action_name}?`)) return;
    try {
        const res = await fetchApi(`/engine/action/${action_name}`, { method: "POST" });
        announce(res.message || success_msg);
        alert(res.message || success_msg);
    } catch(err) {
        if (err.message !== "Unauthorized") {
            alert(`Action failed: ${err.message}`);
        }
    }
}

async function checkUpdatesNow() {
    announce("Checking for updates on GitHub...");
    try {
        const res = await fetchApi("/engine/action/check_updates", { method: "POST" });
        announce(res.message);
        alert(res.message);
        if (res.update_available) {
            // Refresh dashboard to show Update Core button
            renderDashboard();
        }
    } catch(err) {
        if (err.message !== "Unauthorized") alert(`Check failed: ${err.message}`);
    }
}

async function renderModuleConfig(folderName) {
    appContainer.innerHTML = getTabsHtml('modules') + '<div aria-live="polite">Loading settings...</div>';
    
    try {
        const configData = await fetchApi(`/modules/${folderName}/config`);
        
        let html = getTabsHtml('modules') + `
            <div class="glass-panel" role="region" aria-labelledby="config-title" style="margin-top:0;">
                <h2 id="config-title">Module Settings</h2>
                <form id="config-form" novalidate>
        `;
        
        configData.schema.forEach(field => {
            const val = configData.values[field.id] || field.default || "";
            html += `<label for="${field.id}">${field.label}</label>`;
            
            if (field.type === "text" || field.type === "number") {
                html += `<input type="${field.type}" id="${field.id}" name="${field.id}" value="${val}" aria-required="false">`;
            } else if (field.type === "textarea") {
                html += `<textarea id="${field.id}" name="${field.id}">${val}</textarea>`;
            } else {
                html += `<input type="text" id="${field.id}" name="${field.id}" value="${val}">`;
            }
        });
        
        html += `
                    <button type="submit" class="primary" aria-label="Save Settings">Save</button>
                    <button type="button" onclick="renderModules()" aria-label="Return to Module List" style="margin-top:1rem;">Back</button>
                </form>
            </div>
        `;
        
        appContainer.innerHTML = html;
        announce("Displaying module settings form.");
        
        document.getElementById("config-form").addEventListener("submit", async (e) => {
            e.preventDefault();
            const fd = new FormData(e.target);
            const payload = Object.fromEntries(fd.entries());
            
            try {
                await fetchApi(`/modules/${folderName}/config`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload)
                });
                announce("Settings successfully saved.");
                renderModules();
            } catch(err) {
                if (err.message === "Unauthorized") return;
                announce("Failed to save settings.");
            }
        });
        
    } catch (err) {
        if (err.message === "Unauthorized") return;
        appContainer.innerHTML = getTabsHtml('modules') + `<div class="error-text" role="alert">Failed to load settings: ${err.message}</div>
        <button onclick="renderModules()" class="primary">Back</button>`;
    }
}

// ── MODULE STORE ──

let _storeRegistry = null; // cache registry data per render session

async function renderStore(subTab = 'installed') {
    document.getElementById("nav-logout").classList.remove("hidden");
    appContainer.innerHTML = getTabsHtml('store') + '<div aria-live="polite">Loading Module Store...</div>';

    try {
        _storeRegistry = await fetchApi("/store/registry");
        _renderStoreView(subTab, _storeRegistry);
    } catch (err) {
        if (err.message === "Unauthorized") return;
        appContainer.innerHTML = getTabsHtml('store') + `<div class="error-text" role="alert">Failed to load store: ${err.message}</div>`;
    }
}

function _getStoreSubTabsHtml(active) {
    return `
        <div class="tabs" role="tablist" aria-label="Module Store sections" style="border-bottom:1px solid #333;margin-bottom:1.5rem;">
            <button class="tab-btn" role="tab" ${active==='installed'?'aria-current="page"':''} onclick="_renderStoreView('installed', _storeRegistry)">Installed</button>
            <button class="tab-btn" role="tab" ${active==='updates'?'aria-current="page"':''} onclick="_renderStoreView('updates', _storeRegistry)">Updates</button>
            <button class="tab-btn" role="tab" ${active==='browse'?'aria-current="page"':''} onclick="_renderStoreView('browse', _storeRegistry)">Browse Online</button>
        </div>
    `;
}

function _renderStoreView(subTab, registry) {
    if (!registry) { renderStore(subTab); return; }

    let html = getTabsHtml('store');
    html += _getStoreSubTabsHtml(subTab);

    if (subTab === 'installed') {
        const installed = registry.filter(m => m.installed);
        if (installed.length === 0) {
            html += `<p style="color:var(--text-muted);">No modules installed yet. Go to <strong>Browse Online</strong> to find modules.</p>`;
        } else {
            html += `<ul class="module-list" role="list" aria-label="Installed Modules">`;
            installed.forEach(m => {
                html += _buildModuleCard(m);
            });
            html += `</ul>`;
        }
        announce(`Installed tab. ${installed.length} module(s) installed.`);

    } else if (subTab === 'updates') {
        const updates = registry.filter(m => m.update_available);
        if (updates.length === 0) {
            html += `<div style="text-align:center;padding:2rem;">
                <p style="font-size:1.5rem;">&#10003; All modules are up to date!</p>
            </div>`;
        } else {
            html += `<p style="color:#f5a623;margin-bottom:1rem;">&#9650; ${updates.length} update(s) available.</p>`;
            html += `<ul class="module-list" role="list" aria-label="Modules with updates">`;
            updates.forEach(m => {
                html += _buildModuleCard(m);
            });
            html += `</ul>`;
        }
        announce(`Updates tab. ${updates.length} update(s) available.`);

    } else { // browse
        // Collect unique categories
        const categories = [...new Set(registry.map(m => m.category || 'uncategorized').sort())];

        html += `
            <div style="display:flex;gap:1rem;flex-wrap:wrap;align-items:center;margin-bottom:1.5rem;">
                <label for="store-search" class="sr-only">Search modules</label>
                <input type="search" id="store-search" placeholder="Search modules..." 
                    aria-label="Search modules by name or description"
                    style="flex:1;min-width:200px;padding:0.6rem 1rem;background:#1a1a1a;border:1px solid #555;color:#fff;border-radius:6px;font-size:1rem;"
                    oninput="_filterStore()">

                <label for="store-category" class="sr-only">Filter by category</label>
                <select id="store-category" aria-label="Filter by category"
                    style="padding:0.6rem 1rem;background:#1a1a1a;border:1px solid #555;color:#fff;border-radius:6px;font-size:1rem;"
                    onchange="_filterStore()">
                    <option value="">All Categories</option>
                    ${categories.map(c => `<option value="${c}">${c}</option>`).join('')}
                </select>
            </div>
            <ul id="store-browse-list" class="module-list" role="list" aria-label="Online module browser">`;

        registry.forEach(m => {
            const cat = (m.category || 'uncategorized').toLowerCase();
            html += `<li class="module-item" data-name="${m.name.toLowerCase()}" data-desc="${(m.description||'').toLowerCase()}" data-category="${cat}">`;
            html += _buildModuleCardInner(m);
            html += `</li>`;
        });

        html += `</ul>`;
        announce(`Browse Online tab. ${registry.length} module(s) found. Use search or category filter to narrow results.`);
    }

    appContainer.innerHTML = html;
}

function _filterStore() {
    const query  = (document.getElementById('store-search')?.value || '').toLowerCase();
    const cat    = (document.getElementById('store-category')?.value || '').toLowerCase();
    const items  = document.querySelectorAll('#store-browse-list li');

    let visibleCount = 0;
    items.forEach(li => {
        const matchName = li.dataset.name.includes(query) || li.dataset.desc.includes(query);
        const matchCat  = !cat || li.dataset.category === cat;
        const show      = matchName && matchCat;
        li.style.display = show ? '' : 'none';
        if (show) visibleCount++;
    });
    announce(`${visibleCount} module(s) match your search.`);
}

function _buildModuleCard(m) {
    return `<li class="module-item">${_buildModuleCardInner(m)}</li>`;
}

function _buildModuleCardInner(m) {
    const statusBadge = m.active
        ? `<span style="color:#4caf50;font-weight:bold;">&#9679; Active</span>`
        : m.installed
        ? `<span style="color:#888;">&#9675; Installed (disabled)</span>`
        : `<span style="color:#aaa;">&#9675; Not installed</span>`;

    let inner = `
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;">
            <h2 style="margin:0;">${m.name} <small style="font-size:0.8rem;color:var(--text-muted);">v${m.version}</small></h2>
            ${statusBadge}
        </div>
        <p style="margin:0.25rem 0;color:var(--text-muted);font-size:0.9rem;">by ${m.author} &nbsp;&middot;&nbsp; Core &geq; v${m.min_core_version} &nbsp;&middot;&nbsp; ${m.category || 'uncategorized'}</p>
        <p style="margin:0 0 0.5rem 0;">${m.description}</p>`;

    if (m.update_available) {
        inner += `<p style="color:#f5a623;margin:0 0 0.5rem 0;">&#11014; Update: v${m.local_version} &rarr; v${m.version}</p>`;
    }

    inner += `<div style="display:flex;gap:0.5rem;flex-wrap:wrap;">`;
    if (!m.installed) {
        inner += `<button class="primary" onclick="storeAction('install','${m.folder}','${m.name}')" aria-label="Install ${m.name}">Install</button>`;
    } else {
        if (m.update_available) {
            inner += `<button class="action-btn" style="border-color:#f5a623;color:#f5a623;" onclick="storeAction('update','${m.folder}','${m.name}')" aria-label="Update ${m.name} to ${m.version}">Update &#11014;</button>`;
        }
        inner += `<button class="action-btn" onclick="toggleModule('${m.folder}','${m.name}')" aria-label="${m.active ? 'Disable' : 'Enable'} ${m.name}">${m.active ? 'Disable' : 'Enable'}</button>`;
        inner += `<button class="action-btn danger" onclick="storeAction('delete','${m.folder}','${m.name}')" aria-label="Delete ${m.name}">Delete</button>`;
    }
    inner += `</div>`;
    return inner;
}

async function storeAction(action, folder, name) {
    const confirmMsg = action === 'delete'
        ? `Are you sure you want to DELETE '${name}'? This cannot be undone.`
        : `${action.charAt(0).toUpperCase() + action.slice(1)} '${name}'?`;

    if (!confirm(confirmMsg)) return;

    announce(`${action} in progress for ${name}...`);
    appContainer.innerHTML = getTabsHtml('store') + `<div aria-live="polite">${action.charAt(0).toUpperCase() + action.slice(1)}ing ${name}... Please wait.</div>`;

    try {
        let res;
        if (action === 'install') {
            res = await fetchApi(`/store/install/${folder}`, { method: "POST" });
        } else if (action === 'update') {
            res = await fetchApi(`/store/update/${folder}`, { method: "POST" });
        } else if (action === 'delete') {
            res = await fetchApi(`/store/delete/${folder}`, { method: "DELETE" });
        }
        announce(res.message || "Done.");
        alert(res.message);
        renderStore();
    } catch (err) {
        if (err.message === "Unauthorized") return;
        alert(`Failed: ${err.message}`);
        renderStore();
    }
}

async function toggleModule(folder, name) {
    try {
        const res = await fetchApi(`/modules/${folder}/toggle`, { method: "POST" });
        announce(res.message || "Done.");
        renderStore();
    } catch (err) {
        if (err.message === "Unauthorized") return;
        alert(`Toggle failed: ${err.message}`);
    }
}

// ── EVENT LISTENERS ──

document.getElementById("nav-logout").addEventListener("click", () => {
    clearToken();
    renderLogin();
});

// App Entry
if (getToken()) {
    renderDashboard();
} else {
    renderLogin();
}
