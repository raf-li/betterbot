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
            // FastAPI validation errors return detail as an array
            const detail = data.detail;
            const msg = Array.isArray(detail)
                ? detail.map(e => `${e.loc?.slice(-1)[0] ?? 'field'}: ${e.msg}`).join(', ')
                : (detail || "Server error occurred.");
            throw new Error(msg);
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
            <button class="tab-btn" role="tab" ${activeTab === 'modules'   ? 'aria-selected="true" aria-current="page"' : ''} onclick="renderModules()">Modules</button>
            <button class="tab-btn" role="tab" ${activeTab === 'server'    ? 'aria-selected="true" aria-current="page"' : ''} onclick="renderServer()">Server</button>
            <button class="tab-btn" role="tab" ${activeTab === 'store'     ? 'aria-selected="true" aria-current="page"' : ''} onclick="renderStore()">Module Store</button>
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

        // ── Update banner ──
        if (stats.update_available) {
            html += `<div class="alert alert-warning" role="alert">
                &#9650; <strong>Core update available on GitHub!</strong>
                Click <em>Update Core</em> below to apply it. The bot will restart.
            </div>`;
            announce("Notice: A core update is available on GitHub.");
        }

        // ── Metric cards ──
        const users    = stats.tt_stats?.users    ?? '—';
        const channels = stats.tt_stats?.channels ?? '—';
        const server   = stats.tt_stats?.server_name ?? 'Unknown';

        html += `<div class="metric-grid" role="region" aria-label="System Telemetry">
            <div class="metric-card">
                <h3>State</h3>
                <p aria-label="Bot state: ${stats.bot_state}">${stats.bot_state}</p>
            </div>
            <div class="metric-card">
                <h3>Core Version</h3>
                <p>v${stats.core_version || '?'}</p>
            </div>
            <div class="metric-card">
                <h3>Uptime</h3>
                <p aria-label="Uptime: ${formatUptime(stats.uptime)}">${formatUptime(stats.uptime)}</p>
            </div>
            <div class="metric-card">
                <h3>Modules</h3>
                <p>${stats.modules_loaded}</p>
            </div>
            <div class="metric-card">
                <h3>Online Users</h3>
                <p aria-label="${users} users online">${users}</p>
            </div>
            <div class="metric-card">
                <h3>Channels</h3>
                <p>${channels}</p>
            </div>
            <div class="metric-card">
                <h3>Server</h3>
                <p style="font-size:1rem;">${server}</p>
            </div>
        </div>`;

        // ── Quick Actions ──
        html += `<div class="glass-panel" style="max-width:100%;margin:0 0 2rem 0;">
            <h2>Quick Actions</h2>
            <div class="action-grid" role="group" aria-label="Engine quick action buttons">
                <button class="action-btn" onclick="renderDashboard()" aria-label="Refresh telemetry">&#8635; Refresh</button>
                <button class="action-btn" onclick="runEngineAction('reload_config', 'Configuration reloaded')" aria-label="Reload config.json from disk">Reload Config</button>
                <button class="action-btn" onclick="runEngineAction('clean_memory', 'Memory cleaned')" aria-label="Run Python garbage collector">Clear Cache (GC)</button>
                <button class="action-btn" onclick="checkUpdatesNow()" aria-label="Check GitHub for core updates now">Check for Updates</button>
                ${stats.update_available ? `<button class="action-btn" style="border-color:var(--warning);color:var(--warning);" onclick="runEngineAction('update_core', 'Update flag set. Please restart the bot.')" aria-label="Apply pending core update from GitHub">&#11014; Update Core</button>` : ''}
                <button class="action-btn danger" onclick="runEngineAction('shutdown', 'Bot is shutting down...')" aria-label="Shut down the BotEngine">Shutdown Bot</button>
            </div>
        </div>`;

        appContainer.innerHTML = html;
        announce(`Dashboard loaded. Bot is ${stats.bot_state}. Uptime: ${formatUptime(stats.uptime)}. ${users} user(s) online.`);
    } catch (err) {
        if (err.message === "Unauthorized") return;
        appContainer.innerHTML = getTabsHtml('dashboard') + `<div class="error-text" role="alert">Failed to load telemetry: ${err.message}</div>`;
    }
}

async function renderModules() {
    document.getElementById("nav-logout").classList.remove("hidden");
    appContainer.innerHTML = getTabsHtml('modules') + '<div aria-live="polite">Loading modules...</div>';

    try {
        const modules = await fetchApi("/modules");
        let html = getTabsHtml('modules');

        if (modules.length === 0) {
            html += '<p>No modules are currently loaded.</p>';
        } else {
            html += `<ul class="module-list" role="list" aria-label="Loaded Modules">`;
            modules.forEach(m => {
                const badge = m.suspended
                    ? `<span class="badge badge-inactive">Disabled</span>`
                    : `<span class="badge badge-active">Active</span>`;

                html += `<li class="module-item">
                    <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:0.5rem;">
                        <div>
                            <h2>${m.name} <small style="font-size:0.8rem;color:var(--text-muted);font-weight:400;">v${m.version}</small></h2>
                            <p>${m.description || ''}</p>
                        </div>
                        ${badge}
                    </div>`;

                if (m.has_web_schema) {
                    html += `<div class="btn-row"><button class="action-btn" onclick="renderModuleConfig('${m.folder}')" aria-label="Open settings for ${m.name}">&#9881; Settings</button></div>`;
                }
                html += `</li>`;
            });
            html += `</ul>`;
        }

        appContainer.innerHTML = html;
        announce(`${modules.length} module(s) loaded.`);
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
            const val = configData.values[field.id] ?? field.default ?? "";
            html += `<div style="margin-bottom:1rem;">`;
            html += `<label for="${field.id}">${field.label}</label>`;
            if (field.help) {
                html += `<small style="display:block;color:var(--text-muted);margin-bottom:0.25rem;">${field.help}</small>`;
            }
            if (field.type === "password") {
                html += `<input type="password" id="${field.id}" name="${field.id}" value="${val}" autocomplete="new-password" aria-required="false">`;
            } else if (field.type === "number") {
                html += `<input type="number" id="${field.id}" name="${field.id}" value="${val}" aria-required="false">`;
            } else if (field.type === "textarea") {
                html += `<textarea id="${field.id}" name="${field.id}">${val}</textarea>`;
            } else {
                html += `<input type="text" id="${field.id}" name="${field.id}" value="${val}" aria-required="false">`;
            }
            html += `</div>`;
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

// ── SERVER MANAGEMENT ──

function _getServerSubTabsHtml(active) {
    return `
        <div class="tabs" role="tablist" aria-label="Server sections" style="border-bottom:1px solid var(--border);margin-bottom:1.5rem;">
            <button class="tab-btn" role="tab" ${active==='users'   ?'aria-current="page"':''} onclick="renderServerOnlineUsers()">Online Users</button>
            <button class="tab-btn" role="tab" ${active==='channels'?'aria-current="page"':''} onclick="renderServerChannels()">Channels</button>
            <button class="tab-btn" role="tab" ${active==='accounts'?'aria-current="page"':''} onclick="renderServerAccounts()">User Accounts</button>
            <button class="tab-btn" role="tab" ${active==='tools'   ?'aria-current="page"':''} onclick="renderServerTools()">Admin Tools</button>
        </div>
    `;
}

async function renderServer(subTab = 'users') {
    document.getElementById("nav-logout").classList.remove("hidden");
    if (subTab === 'users') await renderServerOnlineUsers();
    else await renderServerAccounts();
}

async function renderServerOnlineUsers() {
    document.getElementById("nav-logout").classList.remove("hidden");
    appContainer.innerHTML = getTabsHtml('server') + _getServerSubTabsHtml('users') + '<div aria-live="polite">Loading online users...</div>';

    try {
        const users = await fetchApi("/server/users");
        let html = getTabsHtml('server') + _getServerSubTabsHtml('users');

        html += `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:1rem;">
            <p style="margin:0;color:var(--text-muted);">${users.length} user(s) currently online</p>
            <button class="action-btn" onclick="renderServerOnlineUsers()" aria-label="Refresh user list">&#8635; Refresh</button>
        </div>`;

        if (users.length === 0) {
            html += '<p style="color:var(--text-muted);">No users online right now.</p>';
        } else {
            html += `<ul class="module-list" role="list" aria-label="Online Users">`;
            users.forEach(u => {
                const typeBadge = u.user_type === 2
                    ? `<span class="badge badge-active">Admin</span>`
                    : `<span class="badge badge-inactive">User</span>`;

                html += `<li class="module-item">
                    <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:0.5rem;">
                        <div>
                            <h2 style="margin:0;">${u.nickname || u.username || 'Unknown'}
                                <small style="font-size:0.8rem;color:var(--text-muted);font-weight:400;">
                                    ${u.username ? '(' + u.username + ')' : ''}
                                </small>
                            </h2>
                            <p>ID: ${u.user_id} &nbsp;&middot;&nbsp; Channel: ${u.channel_name || '#' + u.channel_id}${u.ip ? ' &nbsp;&middot;&nbsp; IP: ' + u.ip : ''}</p>
                        </div>
                        ${typeBadge}
                    </div>
                    <div class="btn-row">
                        <button class="action-btn" onclick="openMoveUserForm(${u.user_id}, '${(u.nickname||u.username).replace(/'/g,'')}')" aria-label="Move ${u.nickname||u.username} to another channel">Move</button>
                        <button class="action-btn" onclick="serverUserAction('kick', ${u.user_id}, '${(u.nickname||u.username).replace(/'/g,'')}')" aria-label="Kick ${u.nickname||u.username}">Kick</button>
                        <button class="action-btn danger" onclick="serverUserAction('ban', ${u.user_id}, '${(u.nickname||u.username).replace(/'/g,'')}')" aria-label="Ban ${u.nickname||u.username}">Ban</button>
                    </div>
                </li>`;
            });
            html += `</ul>`;
        }

        appContainer.innerHTML = html;
        announce(`Online Users tab. ${users.length} user(s) online.`);
    } catch (err) {
        if (err.message === "Unauthorized") return;
        appContainer.innerHTML = getTabsHtml('server') + `<div class="error-text" role="alert">Failed to load users: ${err.message}</div>`;
    }
}

async function serverUserAction(action, userId, name) {
    if (!confirm(`${action === 'kick' ? 'Kick' : 'Ban'} user "${name}" (ID: ${userId})?`)) return;
    try {
        const res = await fetchApi(`/server/users/${userId}/${action}`, { method: 'POST' });
        announce(res.message);
        alert(res.message);
        renderServerOnlineUsers();
    } catch(err) {
        if (err.message !== "Unauthorized") alert(`Failed: ${err.message}`);
    }
}

async function renderServerAccounts() {
    document.getElementById("nav-logout").classList.remove("hidden");
    appContainer.innerHTML = getTabsHtml('server') + _getServerSubTabsHtml('accounts') + '<div aria-live="polite">Fetching user accounts from server...</div>';

    try {
        const accounts = await fetchApi("/server/accounts");
        let html = getTabsHtml('server') + _getServerSubTabsHtml('accounts');

        html += `<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:1rem;margin-bottom:1.5rem;">
            <p style="margin:0;color:var(--text-muted);">${accounts.length} account(s) registered</p>
            <div style="display:flex;gap:0.5rem;">
                <button class="action-btn" onclick="renderServerAccounts()" aria-label="Refresh account list">&#8635; Refresh</button>
                <button class="action-btn" onclick="openAccountForm(null)" aria-label="Create new user account">+ New Account</button>
            </div>
        </div>`;

        if (accounts.length === 0) {
            html += '<p style="color:var(--text-muted);">No accounts found. Create one with the button above.</p>';
        } else {
            html += `<ul class="module-list" role="list" aria-label="Registered User Accounts">`;
            accounts.forEach(a => {
                const typeBadge = a.user_type === 2
                    ? `<span class="badge badge-active">Admin</span>`
                    : `<span class="badge badge-inactive">Regular</span>`;

                html += `<li class="module-item">
                    <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:0.5rem;">
                        <div>
                            <h2 style="margin:0;">${a.username} ${typeBadge}</h2>
                            ${a.note ? `<p>${a.note}</p>` : ''}
                            ${a.init_channel ? `<p style="font-size:0.88rem;">Initial channel: ${a.init_channel}</p>` : ''}
                            <p style="font-size:0.8rem;color:var(--text-muted);">Last login: ${a.last_login || 'Never'}</p>
                        </div>
                    </div>
                    <div class="btn-row">
                        <button class="action-btn" onclick="openAccountForm(${JSON.stringify(a).replace(/"/g, '&quot;')})" aria-label="Edit ${a.username}">&#9881; Edit</button>
                        <button class="action-btn danger" onclick="deleteAccount('${a.username}')" aria-label="Delete ${a.username}">Delete</button>
                    </div>
                </li>`;
            });
            html += `</ul>`;
        }

        appContainer.innerHTML = html;
        announce(`User Accounts tab. ${accounts.length} account(s) found.`);
    } catch (err) {
        if (err.message === "Unauthorized") return;
        appContainer.innerHTML = getTabsHtml('server') + `<div class="error-text" role="alert">Failed to load accounts: ${err.message}</div>`;
    }
}

function openAccountForm(account) {
    // account is null for new, or an object for edit
    const isNew = !account;
    const title = isNew ? 'Create New Account' : `Edit Account: ${account.username}`;

    const formHtml = getTabsHtml('server') + `
        <div class="glass-panel" style="max-width:520px;margin:0;" role="region" aria-labelledby="acct-form-title">
            <h2 id="acct-form-title">${title}</h2>
            <form id="account-form" novalidate>
                <div style="margin-bottom:1rem;">
                    <label for="acct-username">Username</label>
                    <input type="text" id="acct-username" name="username" value="${account?.username || ''}" ${!isNew ? 'readonly aria-readonly="true"' : ''} required>
                </div>
                <div style="margin-bottom:1rem;">
                    <label for="acct-password">Password ${!isNew ? '(leave blank to keep current)' : ''}</label>
                    <input type="password" id="acct-password" name="password" value="" autocomplete="new-password">
                </div>
                <div style="margin-bottom:1rem;">
                    <label for="acct-type">Account Type</label>
                    <select id="acct-type" name="user_type">
                        <option value="1" ${account?.user_type !== 2 ? 'selected' : ''}>Regular User</option>
                        <option value="2" ${account?.user_type === 2 ? 'selected' : ''}>Administrator</option>
                    </select>
                </div>
                <div style="margin-bottom:1rem;">
                    <label for="acct-note">Note (optional)</label>
                    <input type="text" id="acct-note" name="note" value="${account?.note || ''}">
                </div>
                <div style="margin-bottom:1rem;">
                    <label for="acct-channel">Initial Channel (optional, e.g. /Lobby)</label>
                    <input type="text" id="acct-channel" name="init_channel" value="${account?.init_channel || ''}">
                </div>
                <div style="display:flex;gap:0.75rem;margin-top:1.5rem;">
                    <button type="submit" class="primary" style="margin-top:0;flex:1;" aria-label="Save account">Save Account</button>
                    <button type="button" class="action-btn" onclick="renderServerAccounts()" aria-label="Cancel">Cancel</button>
                </div>
            </form>
        </div>`;

    appContainer.innerHTML = formHtml;
    announce(`${title}. Fill in the form and press Save Account.`);

    document.getElementById('account-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const payload = {
            username:     fd.get('username'),
            password:     fd.get('password') || '',
            user_type:    parseInt(fd.get('user_type')),
            note:         fd.get('note') || '',
            init_channel: fd.get('init_channel') || '',
        };
        try {
            const res = await fetchApi('/server/accounts', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            announce(res.message);
            alert(res.message);
            renderServerAccounts();
        } catch(err) {
            if (err.message !== "Unauthorized") alert(`Save failed: ${err.message}`);
        }
    });
}

async function deleteAccount(username) {
    if (!confirm(`Delete account "${username}"? This cannot be undone.`)) return;
    try {
        const res = await fetchApi(`/server/accounts/${encodeURIComponent(username)}`, { method: 'DELETE' });
        announce(res.message);
        alert(res.message);
        renderServerAccounts();
    } catch(err) {
        if (err.message !== "Unauthorized") alert(`Delete failed: ${err.message}`);
    }
}

// ── Channels ──

async function renderServerChannels() {
    document.getElementById("nav-logout").classList.remove("hidden");
    appContainer.innerHTML = getTabsHtml('server') + _getServerSubTabsHtml('channels') + '<div aria-live="polite">Loading channels...</div>';

    try {
        const channels = await fetchApi("/server/channels");
        // Build tree path map
        const byId = {};
        channels.forEach(c => byId[c.channel_id] = c);
        function getPath(c) {
            if (!c.parent_id || !byId[c.parent_id]) return c.name;
            return getPath(byId[c.parent_id]) + ' / ' + c.name;
        }

        let html = getTabsHtml('server') + _getServerSubTabsHtml('channels');
        html += `<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:1rem;margin-bottom:1.5rem;">
            <p style="margin:0;color:var(--text-muted);">${channels.length} channel(s) on server</p>
            <div style="display:flex;gap:0.5rem;">
                <button class="action-btn" onclick="renderServerChannels()" aria-label="Refresh channel list">&#8635; Refresh</button>
                <button class="action-btn" onclick="openCreateChannelForm(null, ${JSON.stringify(channels).replace(/"/g,'&quot;')})" aria-label="Create new channel">+ New Channel</button>
            </div>
        </div>`;

        if (channels.length === 0) {
            html += '<p style="color:var(--text-muted);">No channels found.</p>';
        } else {
            html += `<ul class="module-list" role="list" aria-label="Server Channels">`;
            channels.forEach(c => {
                const path = getPath(c);
                const permBadge = c.permanent ? `<span class="badge badge-active">Permanent</span>` : '';
                const lockBadge = c.protected  ? `<span class="badge badge-inactive">&#128274; Protected</span>` : '';

                html += `<li class="module-item">
                    <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:0.5rem;">
                        <div>
                            <h2 style="margin:0;">${c.name} ${permBadge} ${lockBadge}</h2>
                            <p style="font-size:0.88rem;">${path}</p>
                            ${c.topic ? `<p>${c.topic}</p>` : ''}
                            <p style="font-size:0.8rem;color:var(--text-muted);">Max users: ${c.max_users} &nbsp;&middot;&nbsp; ID: ${c.channel_id}</p>
                        </div>
                    </div>
                    <div class="btn-row">
                        <button class="action-btn danger" onclick="deleteServerChannel(${c.channel_id}, '${c.name.replace(/'/g,'')}')" aria-label="Delete channel ${c.name}">Delete</button>
                    </div>
                </li>`;
            });
            html += `</ul>`;
        }
        appContainer.innerHTML = html;
        announce(`Channels tab. ${channels.length} channel(s).`);
    } catch (err) {
        if (err.message === "Unauthorized") return;
        appContainer.innerHTML = getTabsHtml('server') + `<div class="error-text" role="alert">Failed to load channels: ${err.message}</div>`;
    }
}

function openCreateChannelForm(channels, channelsData) {
    // If channelsData not passed, fetch first
    if (!channelsData) {
        fetchApi("/server/channels").then(ch => openCreateChannelForm(null, ch)).catch(() => alert("Could not load channels."));
        return;
    }
    const parentOptions = channelsData.map(c =>
        `<option value="${c.channel_id}">${c.name} (ID: ${c.channel_id})</option>`
    ).join('');

    const formHtml = getTabsHtml('server') + `
        <div class="glass-panel" style="max-width:520px;margin:0;" role="region" aria-labelledby="ch-form-title">
            <h2 id="ch-form-title">Create New Channel</h2>
            <form id="channel-form" novalidate>
                <div style="margin-bottom:1rem;">
                    <label for="ch-name">Channel Name</label>
                    <input type="text" id="ch-name" name="name" required>
                </div>
                <div style="margin-bottom:1rem;">
                    <label for="ch-parent">Parent Channel</label>
                    <select id="ch-parent" name="parent_id">${parentOptions}</select>
                </div>
                <div style="margin-bottom:1rem;">
                    <label for="ch-topic">Topic (optional)</label>
                    <input type="text" id="ch-topic" name="topic" value="">
                </div>
                <div style="margin-bottom:1rem;">
                    <label for="ch-password">Password (optional)</label>
                    <input type="password" id="ch-password" name="password" autocomplete="new-password">
                </div>
                <div style="margin-bottom:1rem;">
                    <label for="ch-maxusers">Max Users</label>
                    <input type="number" id="ch-maxusers" name="max_users" value="200" min="1">
                </div>
                <div style="margin-bottom:1rem;display:flex;align-items:center;gap:0.75rem;">
                    <input type="checkbox" id="ch-permanent" name="permanent" style="width:auto;margin:0;">
                    <label for="ch-permanent" style="margin:0;">Permanent channel</label>
                </div>
                <div style="display:flex;gap:0.75rem;margin-top:1.5rem;">
                    <button type="submit" class="primary" style="margin-top:0;flex:1;">Create Channel</button>
                    <button type="button" class="action-btn" onclick="renderServerChannels()">Cancel</button>
                </div>
            </form>
        </div>`;

    appContainer.innerHTML = formHtml;
    announce("Create New Channel form. Fill in details and press Create Channel.");

    document.getElementById('channel-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const payload = {
            name:       fd.get('name'),
            parent_id:  parseInt(fd.get('parent_id')),
            topic:      fd.get('topic') || '',
            password:   fd.get('password') || '',
            max_users:  parseInt(fd.get('max_users')) || 200,
            permanent:  fd.get('permanent') === 'on',
        };
        try {
            const res = await fetchApi('/server/channels', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            announce(res.message);
            alert(res.message);
            renderServerChannels();
        } catch(err) {
            if (err.message !== "Unauthorized") alert(`Create failed: ${err.message}`);
        }
    });
}

async function deleteServerChannel(channelId, name) {
    if (!confirm(`Delete channel "${name}" (ID: ${channelId})? All sub-channels and users will be affected.`)) return;
    try {
        const res = await fetchApi(`/server/channels/${channelId}`, { method: 'DELETE' });
        announce(res.message);
        alert(res.message);
        renderServerChannels();
    } catch(err) {
        if (err.message !== "Unauthorized") alert(`Delete failed: ${err.message}`);
    }
}

// ── Move User ──

async function openMoveUserForm(userId, name) {
    let channels;
    try {
        channels = await fetchApi("/server/channels");
    } catch(err) {
        if (err.message !== "Unauthorized") alert(`Could not load channels: ${err.message}`);
        return;
    }

    const options = channels.map(c =>
        `<option value="${c.channel_id}">${c.name} (ID: ${c.channel_id})</option>`
    ).join('');

    const formHtml = getTabsHtml('server') + `
        <div class="glass-panel" style="max-width:480px;margin:0;" role="region" aria-labelledby="move-form-title">
            <h2 id="move-form-title">Move User: ${name}</h2>
            <form id="move-form" novalidate>
                <div style="margin-bottom:1.5rem;">
                    <label for="move-channel">Destination Channel</label>
                    <select id="move-channel" name="channel_id">${options}</select>
                </div>
                <div style="display:flex;gap:0.75rem;">
                    <button type="submit" class="primary" style="margin-top:0;flex:1;">Move User</button>
                    <button type="button" class="action-btn" onclick="renderServerOnlineUsers()">Cancel</button>
                </div>
            </form>
        </div>`;

    appContainer.innerHTML = formHtml;
    announce(`Move user ${name}. Select destination channel and press Move User.`);

    document.getElementById('move-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const channelId = parseInt(document.getElementById('move-channel').value);
        try {
            const res = await fetchApi(`/server/users/${userId}/move`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ channel_id: channelId })
            });
            announce(res.message);
            alert(res.message);
            renderServerOnlineUsers();
        } catch(err) {
            if (err.message !== "Unauthorized") alert(`Move failed: ${err.message}`);
        }
    });
}

// ── Admin Tools ──

async function renderServerTools() {
    document.getElementById("nav-logout").classList.remove("hidden");

    // Pre-fetch channel list for the channel message dropdown
    let channels = [];
    try { channels = await fetchApi("/server/channels"); } catch(_) {}

    const channelOptions = [
        `<option value="0">&#127760; All Channels</option>`,
        ...channels.map(c => `<option value="${c.channel_id}">${c.name} (ID: ${c.channel_id})</option>`)
    ].join('');

    const html = getTabsHtml('server') + _getServerSubTabsHtml('tools') + `

        <div style="display:grid;gap:1.5rem;">

            <!-- Broadcast Message -->
            <div class="glass-panel" style="margin:0;max-width:100%;" role="region" aria-labelledby="broadcast-title">
                <h2 id="broadcast-title">&#128226; Broadcast Message</h2>
                <p style="color:var(--text-muted);margin-top:0;">Sends a server-wide alert to all connected users.</p>
                <form id="broadcast-form" novalidate>
                    <label for="broadcast-msg">Message</label>
                    <textarea id="broadcast-msg" name="message" placeholder="Type your broadcast message..." style="min-height:80px;"></textarea>
                    <button type="submit" class="primary" style="margin-top:1rem;width:auto;padding:0.75rem 2rem;"
                        aria-label="Send broadcast message">Send Broadcast</button>
                </form>
            </div>

            <!-- Channel Message -->
            <div class="glass-panel" style="margin:0;max-width:100%;" role="region" aria-labelledby="chanmsg-title">
                <h2 id="chanmsg-title">&#128172; Channel Message</h2>
                <p style="color:var(--text-muted);margin-top:0;">Send a message to one specific channel, or to all channels at once.</p>
                <form id="chanmsg-form" novalidate>
                    <label for="chanmsg-target">Target Channel</label>
                    <select id="chanmsg-target" name="channel_id">${channelOptions}</select>
                    <label for="chanmsg-msg" style="margin-top:1rem;">Message</label>
                    <textarea id="chanmsg-msg" name="message" placeholder="Type your channel message..." style="min-height:80px;"></textarea>
                    <button type="submit" class="primary" style="margin-top:1rem;width:auto;padding:0.75rem 2rem;"
                        aria-label="Send channel message">Send Channel Message</button>
                </form>
            </div>

        </div>`;

    appContainer.innerHTML = html;
    announce("Admin Tools tab. Broadcast and channel message controls available.");

    document.getElementById('broadcast-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const message = document.getElementById('broadcast-msg').value.trim();
        if (!message) { alert('Message cannot be empty.'); return; }
        try {
            const res = await fetchApi('/server/message/broadcast', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ message })
            });
            announce(res.message);
            alert(res.message);
            document.getElementById('broadcast-msg').value = '';
        } catch(err) {
            if (err.message !== "Unauthorized") alert(`Failed: ${err.message}`);
        }
    });

    document.getElementById('chanmsg-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const channel_id = parseInt(document.getElementById('chanmsg-target').value);
        const message    = document.getElementById('chanmsg-msg').value.trim();
        if (!message) { alert('Message cannot be empty.'); return; }
        try {
            const res = await fetchApi('/server/message/channel', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ channel_id, message })
            });
            announce(res.message);
            alert(res.message);
            document.getElementById('chanmsg-msg').value = '';
        } catch(err) {
            if (err.message !== "Unauthorized") alert(`Failed: ${err.message}`);
        }
    });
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
    const badge = m.active
        ? `<span class="badge badge-active">Active</span>`
        : m.installed
        ? `<span class="badge badge-inactive">Installed</span>`
        : `<span class="badge badge-inactive">Not Installed</span>`;

    let inner = `
        <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.5rem;">
            <h2 style="margin:0;">${ m.name} <small style="font-size:0.8rem;color:var(--text-muted);font-weight:400;">v${m.version}</small></h2>
            ${badge}
        </div>
        <p style="margin:0.15rem 0;font-size:0.88rem;">by ${m.author} &nbsp;&middot;&nbsp; Core &geq; v${m.min_core_version} &nbsp;&middot;&nbsp; ${m.category || 'uncategorized'}</p>
        <p style="margin:0.25rem 0 0.75rem;">${m.description}</p>`;

    if (m.update_available) {
        inner += `<div class="badge badge-update" style="margin-bottom:0.75rem;">&#11014; Update: v${m.local_version} &rarr; v${m.version}</div>`;
    }

    inner += `<div class="btn-row">`;
    if (!m.installed) {
        inner += `<button class="action-btn" onclick="storeAction('install','${m.folder}','${m.name}')" aria-label="Install ${m.name}">Install</button>`;
    } else {
        if (m.update_available) {
            inner += `<button class="action-btn" style="border-color:var(--warning);color:var(--warning);" onclick="storeAction('update','${m.folder}','${m.name}')" aria-label="Update ${m.name} to v${m.version}">&#11014; Update</button>`;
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
