/* Sedjem: assistants over MCP (the server side is app/assistants.py; app/mcp.py is the server an assistant
   starts). Settings → Assistants has what assistants can see (two switches, and what is hidden one by one), what
   they can do (save new versions of transcripts, start transcriptions from links or from files in the folders
   listed, and use hosted models: each off until turned on), the setting that connects each assistant, the connection
   over HTTP (app/mcp_http.py) with its address and token, and what they asked, with the versions they saved standing out. A transcription's page says whether assistants can read
   it and hides it or shows it again, and says when an assistant started it; a lecture's course bar does the same
   for its whole course. Loaded before app.js: it only defines things, and uses app.js's helpers (S, SET, api, $,
   $$, esc, when, toast, ICON, brandTile, renderSettings, desktopApi) and youtube.js's YT_ICON when they run. */
"use strict";

const AI_ICON = {
  eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  eyeOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.6 5.1A10 10 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-2.4 3.2M6.6 6.6C3.7 8.4 2 12 2 12s3.6 7 10 7a9.6 9.6 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2M3 3l18 18"/></svg>',
  chat: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/></svg>',
  folder: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2.5h8.5A1.5 1.5 0 0 1 21 9v9.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z"/></svg>',
};
// The two switches: a transcription follows one of them by its kind (app/assistants.py kind); saving; and starting
// transcriptions from links, from files in the folders listed, and with hosted models
const AI_SWITCH = { mcp_courses: "Courses and YouTube videos", mcp_recordings: "Meetings and other recordings",
  mcp_write: "Let assistants save new versions of transcripts", mcp_links: "Start jobs from YouTube and Google Drive links",
  mcp_files: "Transcribe files in these folders", mcp_hosted: "Use hosted models (uploads the recording)" };
const AI_SAVE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>';
// What GET /api/assistants answered: {settings, folders, hidden, log, snippets, http}. Fetched each time the tab opens;
// load counts the requests, so that only the last one's answer is taken. draft: the folder being typed in the browser,
// kept while Settings is drawn again. token: the HTTP token while it is shown, and null otherwise (aiForgetToken)
const AI = { data: null, error: "", load: 0, draft: "", token: null, forgot: 0 };

// ---------------------------------------------------------------------------------------------
// Settings → Assistants
// ---------------------------------------------------------------------------------------------
function assistantsPanel() {
  const set = S.status.settings || {}, d = AI.data;
  const sw = (key, hint, on = set[key] !== false) => `<label class="set-row">
      <div class="set-text"><b>${esc(AI_SWITCH[key])}</b><span class="hint">${esc(hint)}</span></div>
      <input type="checkbox" class="switch" data-setting="${key}" ${on ? "checked" : ""}></label>`;
  const rest = d ? aiHiddenSection(d.hidden) + aiConnectSection(d.snippets, d.http) + aiLogSection(d.log)
    : `<p class="hint">${AI.error ? esc(`Couldn't load the rest: ${AI.error}`) : "Loading…"}</p>`;
  return `<h3>Assistants</h3>
    <p class="hint ai-intro">Assistants such as Claude Desktop, Claude Code, Cursor and VS Code can read and search these
      transcripts through MCP. What an assistant reads goes to its model, like anything else shared in a chat with it. Assistants only read, unless you let them do more below.</p>
    <section class="ai-sec" aria-labelledby="ai-see"><h4 id="ai-see">What assistants can see</h4>
      <div class="set-list">${sw("mcp_courses", "Lectures of YouTube playlists, Google Drive folders and courses of files on this computer, and YouTube videos added on their own.")}
        ${sw("mcp_recordings", "Every other transcription: meetings, calls and other files.")}</div></section>
    <section class="ai-sec" aria-labelledby="ai-do"><h4 id="ai-do">What assistants can do</h4>
      <p class="hint ai-lead">Each is off unless you turn it on. Words in a transcript or on a web page can try to steer an
        assistant, so it acts only where you allow it here. Starting jobs needs Sedjem to be open.</p>
      <div class="set-list">${sw("mcp_write", "An assistant saves a corrected version when you ask it to. A save never deletes anything: it is a new version, and History can undo it.", set.mcp_write === true)}
        ${sw("mcp_links", "An assistant starts transcriptions of the YouTube videos and playlists and Google Drive files and folders you ask it to.", set.mcp_links === true)}
        ${sw("mcp_files", "An assistant transcribes a recording you ask it to, when the file is inside one of these folders.", set.mcp_files === true)}
        ${aiFolders(set)}
        ${sw("mcp_hosted", "An assistant may choose a hosted model, which uploads the recording to its service. Without this, assistants use the models on this computer only.", set.mcp_hosted === true)}</div></section>
    ${rest}`;
}

// The folders assistants may transcribe files from (mcp_folders), under their switch: each with Remove, and a way to
// add one: the folder picker in the desktop window, a text field in a browser
function aiFolders(set) {
  const saved = Array.isArray(set.mcp_folders) ? set.mcp_folders : [];
  const found = new Map((AI.data?.folders || []).map((f) => [f.path, f.found]));
  const rows = saved.map((f, i) => `<li><span class="ai-folder-path">${AI_ICON.folder}<bdi>${esc(f)}</bdi></span>
      ${found.get(f) === false ? '<span class="pill ai-missing">Not found</span>' : ""}
      <button type="button" class="btn btn-sm btn-ghost btn-danger" data-ai-folder-remove="${i}" aria-label="Remove the folder ${esc(f)}">Remove</button></li>`).join("");
  const add = desktopApi()?.pick_folder
    ? '<button type="button" class="btn btn-sm" id="aiFolderPick">Add a folder…</button>'
    : `<form class="ai-folder-add" id="aiFolderAdd" autocomplete="off"><label class="ai-folder-field"><span>Add a folder by its full path</span>
        <input type="text" id="aiFolderPath" value="${esc(AI.draft)}" spellcheck="false" placeholder="The folder's full path"></label>
        <button type="submit" class="btn btn-sm">Add</button></form>`;
  return `<div class="set-sub ai-folders" role="group" aria-labelledby="ai-folders-label">
      <span class="ai-folders-label" id="ai-folders-label">Folders assistants may transcribe files from</span>
      ${rows ? `<ul class="ai-folder-list">${rows}</ul>` : '<p class="hint ai-no-folder">No folder yet. Without one, assistants can\'t transcribe any file.</p>'}
      ${add}</div>`;
}

function aiHiddenSection(hidden) {
  const rows = hidden.map((h) => `<div class="set-item"><div class="set-item-row">
      ${brandTile(null, h.kind === "course" ? YT_ICON.course : ICON.wave, true)}
      <div class="set-item-text">${h.title ? `<b><bdi>${esc(h.title)}</bdi></b>` : `<b><code class="mono">${esc(h.key)}</code></b>`}
        <span>${esc(h.detail || "")}</span></div>
      <div class="set-item-actions"><button type="button" class="btn btn-sm" data-ai-show="${esc(h.key)}">Show again</button></div>
    </div></div>`).join("");
  return `<section class="ai-sec" aria-labelledby="ai-hidden"><h4 id="ai-hidden" tabindex="-1">Hidden from assistants</h4>
    ${rows ? `<div class="set-items ai-hidden">${rows}</div>`
      : '<p class="ai-empty">Nothing is hidden. A transcription\'s page can hide it from assistants, and a lecture\'s course bar its whole course.</p>'}</section>`;
}

// Beside a command that adds Sedjem, in both lists of settings: Claude Code refuses a name that it has already, as when
// it changes to HTTP or gets a new token
const aiRemoveFirst = (s) => (s.remove
  ? ` If sedjem is set up there already, run <code class="mono">${esc(s.remove)}</code> first.` : "");

function aiConnectSection(snippets, http) {
  const blocks = snippets.map((s, i) => `<div class="ai-snippet">
      <div class="ai-snippet-head"><div class="set-text"><b>${esc(s.client)}</b>
        <span class="hint">${s.kind === "command" ? "Run it in" : "Add it to"} ${esc(s.where)}${s.remove ? "." : ""}${aiRemoveFirst(s)}</span></div>
        <button type="button" class="btn btn-sm" data-ai-copy="${i}" aria-label="Copy the setting for ${esc(s.client)}">${ICON.copy} Copy</button></div>
      <pre class="ai-code" tabindex="0" aria-label="The setting for ${esc(s.client)}"><code>${esc(s.text)}</code></pre></div>`).join("");
  return `<section class="ai-sec" aria-labelledby="ai-connect"><h4 id="ai-connect">Connect an assistant</h4>
    <p class="hint ai-lead">Add the setting for your assistant, then restart it; where a file already lists other servers,
      sedjem goes next to them. Sedjem doesn't need to be running for assistants to read; to start, follow or cancel
      transcriptions, it must be open.</p>
    <div class="ai-snippets">${blocks}</div>${aiHttp(http)}</section>`;
}

// ---- over HTTP: its switch; while Sedjem listens, the address, the token and a setting for each assistant; while it
// can't, why, and what to do about it ----
const aiListening = (http) => http.on && http.listening;
const aiNewTokenRow = (hint) => `<div class="ai-http-new">
        <button type="button" class="btn btn-sm btn-ghost btn-danger" id="aiHttpNew" aria-describedby="aiHttpNewHint">Make a new token</button>
        <span class="hint" id="aiHttpNewHint">${hint}</span></div>`;

function aiHttp(http) {
  const sub = aiListening(http) ? aiHttpOpen(http) : http.on ? aiHttpTrouble(http) : "";
  return `<div class="ai-http" role="group" aria-labelledby="ai-http-h"><h5 id="ai-http-h" class="ai-http-h" tabindex="-1">Over HTTP</h5>
    <div class="set-list"><label class="set-row">
      <div class="set-text"><b>Let assistants connect over HTTP</b><span class="hint">Off unless you turn it on. For an assistant
        that connects to an address instead of starting Sedjem itself. It works only while Sedjem is open; the tray is
        enough. On a computer that other people sign in to, keep this off and use the settings above.</span></div>
      <input type="checkbox" class="switch" data-setting="mcp_http" ${http.on ? "checked" : ""}></label>${sub}</div>
    ${aiListening(http) ? aiHttpSettings(http.snippets) : ""}</div>`;
}

function aiHttpOpen(http) {
  const shown = AI.token !== null;  // hidden, the field holds as many other letters, never the token
  return `<div class="set-sub ai-http-sub">
      <p class="ai-state">${ICON.check}<span>Listening. Assistants on this computer can connect while Sedjem is open.</span></p>
      <div class="ai-http-field"><label for="aiHttpUrl">Address</label>
        <div class="ai-http-row"><input type="text" id="aiHttpUrl" readonly value="${esc(http.url)}" spellcheck="false">
          <button type="button" class="btn btn-sm" id="aiHttpUrlCopy" aria-label="Copy the address">${ICON.copy} Copy</button></div></div>
      <div class="ai-http-field"><label for="aiHttpToken">Token</label>
        <div class="ai-http-row"><input type="${shown ? "text" : "password"}" id="aiHttpToken" readonly value="${shown ? esc(AI.token) : "x".repeat(43)}" spellcheck="false" autocomplete="off">
          <button type="button" class="btn btn-sm" id="aiHttpShow" aria-label="${shown ? "Hide" : "Show"} the token">${shown ? `${AI_ICON.eyeOff} Hide` : `${AI_ICON.eye} Show`}</button>
          <button type="button" class="btn btn-sm" id="aiHttpTokenCopy" aria-label="Copy the token">${ICON.copy} Copy</button></div></div>
      ${aiNewTokenRow("Every connected assistant then has to get the new one.")}</div>`;
}

function aiHttpTrouble(http) {
  const code = (text) => `<code class="mono">${esc(text)}</code>`;
  const port = `et another port: ${code("http_port")} under ${code("[assistants]")} in ${code(`${S.status.storage.dir}/config.toml`)}.
        Then use Quit Sedjem in Settings, ${startAgain()}, and copy each assistant's setting again.`;
  const fix = { program: `Close that program, then try again. Or s${port}`, port: `S${port}` }[http.fix]
    || "Assistants can't connect over HTTP until this is solved.";
  return `<div class="set-sub ai-http-sub">
      <div class="rm-error" role="alert">${ICON.info}<div><b>Not listening${http.error ? `: ${esc(http.error)}` : ""}.</b><p>${fix}</p></div></div>
      ${http.fix === "program" ? aiNewTokenRow("If you don't know that program, make a new token: assistants may have sent it the old one.") : ""}
      <button type="button" class="btn btn-sm" id="aiHttpRetry">Try again</button></div>`;
}

function aiHttpSettings(snippets) {
  const token = AI.token !== null ? esc(AI.token) : '<span class="ai-mask" role="img" aria-label="hidden token">••••••••</span>';
  const blocks = snippets.map((s, i) => {
    const holds = s.text.includes("<token>"), command = s.kind === "command";
    const then = command ? "The command holds the token." : holds ? "The file then holds the token. After a new token, copy it again."
      : `${s.client} asks for the token once: paste it then. After a new token, press Cancel if it asks for a client ID. Then point `
        + "at the stars after \"sedjem-token\" in that file, press Edit, paste the new token, and restart the server.";
    return `<div class="ai-snippet">
      <div class="ai-snippet-head"><div class="set-text"><b>${esc(s.client)}</b>
        <span class="hint">${command ? "Run it in" : "Add it to"} ${esc(s.where)}. ${esc(then)}${aiRemoveFirst(s)}</span></div>
        <button type="button" class="btn btn-sm" data-ai-http-copy="${i}" aria-label="Copy the HTTP setting for ${esc(s.client)}">${ICON.copy} Copy</button></div>
      <pre class="ai-code" tabindex="0" aria-label="The HTTP setting for ${esc(s.client)}"><code>${esc(s.text).replace("&lt;token&gt;", token)}</code></pre></div>`;
  }).join("");
  return `<p class="hint ai-lead ai-http-lead">Use one setting for each assistant: an HTTP setting takes the place of the one above.
      Copy puts the token in, also while it is hidden here.</p>
    <div class="ai-snippets">${blocks}</div>
    <p class="ai-empty ai-http-note">Claude Desktop can't connect to an address on this computer. It keeps its setting above.</p>`;
}

function aiLogSection(log) {
  const items = log.map((e) => {
    const names = (e.titles || []).map((t) => t ?? "a deleted transcription");
    const shown = names.slice(0, 3), more = names.length - shown.length;
    const titles = names.length ? `<span class="ai-titles">${shown.map((t) => `<bdi>${esc(t)}</bdi>`).join(", ")}${more ? ` and ${more} more` : ""}</span>` : "";
    // a version an assistant saved stands out: that it was a save, the new version's number, and the transcript
    const saved = e.saved ? `<span class="pill ai-saved-mark">${AI_SAVE_ICON} Saved version ${esc(e.version)}</span> ` : "";
    return `<li${e.saved ? ' class="ai-saved"' : ""}><time datetime="${esc(e.time)}">${esc(when(e.time))}</time>
      <div class="ai-entry">${saved}<b>${esc(e.client || "An assistant")}</b> <span class="ai-what">${esc(e.text)}</span> ${titles}</div></li>`;
  }).join("");
  return `<section class="ai-sec" aria-labelledby="ai-log">
    <div class="ai-sec-head"><h4 id="ai-log" tabindex="-1">What assistants asked</h4>
      <button type="button" class="btn btn-sm btn-ghost btn-danger" id="aiClear" ${log.length ? "" : "disabled"}>Clear</button></div>
    ${items ? `<ol class="ai-log">${items}</ol>` : '<p class="ai-empty">Nothing yet. What assistants read and search shows here, the newest first.</p>'}</section>`;
}

// A button busy with its request: aria-disabled rather than disabled, which would take the focus away from it
async function aiBusy(b, request) {
  if (b.getAttribute("aria-disabled") === "true") return false;
  b.setAttribute("aria-disabled", "true");
  const ok = await request();
  if (!ok) b.removeAttribute("aria-disabled");
  return ok;
}

function bindAssistants() {
  $$("#settings [data-ai-show]").forEach((b, i) => (b.onclick = async () => {
    if (!(await aiBusy(b, () => aiSetHidden(b.dataset.aiShow, false)))) return;
    const left = $$("#settings [data-ai-show]");  // the focus goes on to the next one, or to the heading
    (left[Math.min(i, left.length - 1)] || $("#ai-hidden"))?.focus();
  }));
  $$("#settings [data-ai-copy]").forEach((b) => (b.onclick = () => {
    const s = AI.data.snippets[+b.dataset.aiCopy];
    aiCopy(s.text, `Copied for ${s.client}`);
  }));
  bindAiHttp();
  const clear = $("#aiClear");
  if (clear) clear.onclick = aiClearLog;
  $$("#settings [data-ai-folder-remove]").forEach((b) => (b.onclick = () => aiRemoveFolder(+b.dataset.aiFolderRemove)));
  const pick = $("#aiFolderPick"), form = $("#aiFolderAdd"), field = $("#aiFolderPath");
  if (pick) pick.onclick = aiPickFolder;
  if (form) form.onsubmit = (e) => { e.preventDefault(); aiAddFolder(field.value.trim()); };
  if (field) {
    field.oninput = () => (AI.draft = field.value);
    if (document.activeElement === field) field.setSelectionRange(field.value.length, field.value.length);
  }
}

// The folders as saved now, and a new list of them saved with the other settings (POST /api/settings checks each).
// Returns whether it was saved.
const aiFolderList = () => (Array.isArray(S.status?.settings?.mcp_folders) ? S.status.settings.mcp_folders : []);
async function aiSaveFolders(folders, said) {
  try { S.status = await api.post("/api/settings", { mcp_folders: folders }); }
  catch (e) { toast(e.message, "error"); return false; }
  toast(said);
  await loadAssistants();  // whether each one is a folder now; draws Settings again
  return true;
}

async function aiAddFolder(path) {
  if (!path) { toast("Type the folder's full path first", "error"); return; }
  if (aiFolderList().includes(path)) { toast("That folder is already listed"); return; }
  if (await aiSaveFolders([...aiFolderList(), path], "Folder added")) {
    AI.draft = "";
    redrawTab("assistants");
    $("#aiFolderPath")?.focus();
  }
}

async function aiPickFolder() {
  let path = null;
  try { path = await desktopApi().pick_folder(); } catch (e) { toast(e.message, "error"); return; }
  if (!path) return;
  if (aiFolderList().includes(path)) { toast("That folder is already listed"); return; }
  if (await aiSaveFolders([...aiFolderList(), path], "Folder added")) $("#aiFolderPick")?.focus();
}

async function aiRemoveFolder(i) {
  const list = aiFolderList();
  if (!(i >= 0 && i < list.length)) return;
  if (!(await aiSaveFolders(list.filter((_, k) => k !== i), "Folder removed"))) return;
  const left = $$("#settings [data-ai-folder-remove]");  // the focus goes on to the next one, or to the way to add one
  (left[Math.min(i, left.length - 1)] || $("#aiFolderPick") || $("#aiFolderPath"))?.focus();
}

// The switches, what is hidden and what assistants asked, as they are now; each time the tab opens
async function loadAssistants() {
  const load = ++AI.load;
  let data = AI.data, error = "";
  try { data = await api.get("/api/assistants"); } catch (e) { error = e.message; }
  if (load !== AI.load) return;  // asked again since: that answer is the newer one
  Object.assign(AI, { data, error });
  if (data && !aiListening(data.http)) aiForgetToken();  // its field has gone
  if ($("#settings").open && SET.tab === "assistants") renderSettings();
}

function bindAiHttp() {
  const click = (id, run) => { const b = $(id); if (b) b.onclick = () => run(b); };
  // in place of app.js's: whether Sedjem listens comes after the setting is saved, and is what the toast says
  const sw = $("#settings [data-setting=mcp_http]");
  if (sw) sw.onchange = () => aiHttpTurn(sw.checked);
  click("#aiHttpRetry", (b) => aiBusy(b, async () => {
    await aiHttpTurn(true);
    if (!AI.data.http.listening) return false;
    $("#ai-http-h")?.focus();  // the button has gone
    return true;
  }));
  click("#aiHttpUrlCopy", () => aiCopy(AI.data.http.url, "Address copied"));
  click("#aiHttpShow", (b) => {
    if (AI.token === null) aiBusy(b, aiShowToken);
    else { AI.token = null; redrawTab("assistants"); }
  });
  click("#aiHttpTokenCopy", (b) => aiCopyToken(b, (token) => token, "Token copied"));
  click("#aiHttpNew", (b) => {
    const then = aiListening(AI.data.http) ? "the" : "once Sedjem listens, the";  // (the settings aren't on the page before)
    if (confirm(`Make a new token? The token in use now stops working at once. Every assistant connected over HTTP has to get the new one: ${then} line above its setting says how.`)) aiBusy(b, aiNewToken);
  });
  $$("#settings [data-ai-http-copy]").forEach((b) => (b.onclick = () => {
    const s = AI.data.http.snippets[+b.dataset.aiHttpCopy], said = `Copied for ${s.client}`;
    if (s.text.includes("<token>")) aiCopyToken(b, (token) => s.text.replace("<token>", token), said);
    else aiCopy(s.text, said);
  }));
}

// Turns the connection over HTTP on or off; turned on while it is on, Sedjem tries the port again
async function aiHttpTurn(on) {
  let error = "";
  try { S.status = await api.post("/api/settings", { mcp_http: on }); } catch (e) { error = e.message; }
  await loadAssistants();  // what came of it; draws Settings again
  error ||= AI.error;
  const http = AI.data.http;
  if (error) toast(error, "error");
  else if (!http.on) toast("Stopped listening");
  else if (http.listening) toast(`Listening on ${http.url}`);
  else toast(`Not listening: ${http.error}`, "error");
}

// The token is asked for when it is needed. The page keeps it only while it shows it: Hide, the switch, another tab and
// closing Settings (app.js) drop it, and an answer that comes after that isn't shown.
const aiAskToken = async (fresh = false) => (await api.post("/api/assistants/http/token", { new: fresh })).token;
function aiForgetToken() {
  AI.token = null;
  AI.forgot++;
}

async function aiShowToken() {
  const forgot = AI.forgot;
  let token;
  try { token = await aiAskToken(); } catch (e) { toast(e.message, "error"); return false; }
  if (forgot === AI.forgot) AI.token = token;
  redrawTab("assistants");
  return true;
}

async function aiNewToken() {
  let token;
  try { token = await aiAskToken(true); } catch (e) { toast(e.message, "error"); return false; }
  if (AI.token !== null) AI.token = token;  // shown stays shown, hidden stays hidden
  redrawTab("assistants");
  toast(`New token made. ${aiListening(AI.data.http) ? "The" : "Once Sedjem listens, the"} line above each setting says how that assistant gets it.`);
  return true;
}

function aiCopyToken(b, text, said) {
  return aiBusy(b, async () => {
    let token;
    try { token = await aiAskToken(); } catch (e) { toast(e.message, "error"); return false; }
    await aiCopy(text(token), said, "the browser doesn't allow it so long after the press; press Copy again");
    return false;  // (nothing is drawn again: the button is free for the next press)
  });
}

// The clipboard where the browser allows it, else a text box out of sight and the copy command. The box goes
// inside the open dialog: everything outside a modal dialog is inert and can't be selected.
async function aiCopy(text, said, refused = "the browser doesn't allow it here; select the text and copy it") {
  try {
    try { await navigator.clipboard.writeText(text); }
    catch {
      const back = document.activeElement, box = document.createElement("textarea");
      box.value = text;
      box.className = "ai-copy-box";
      box.setAttribute("readonly", "");
      box.setAttribute("aria-hidden", "true");
      ($("#settings[open]") || document.body).append(box);
      box.select();
      const copied = document.execCommand("copy");
      box.remove();
      back?.focus();
      if (!copied) throw new Error(refused);
    }
    toast(said);
  } catch (e) { toast(`Could not copy: ${e.message}`, "error"); }
}

async function aiClearLog() {
  if (!confirm("Clear the list of what assistants asked?")) return;
  try {
    AI.data = await api.post("/api/assistants/log/clear");
    redrawTab("assistants");
    $("#ai-log")?.focus();
    toast("Cleared");
  } catch (e) { toast(e.message, "error"); }
}

// Hides a transcription ("job:<id>") or a course ("course:<course id>") from assistants, or shows it again.
// Settings and the job page follow at once. Returns whether it was saved.
async function aiSetHidden(key, hide) {
  try { AI.data = await api.post("/api/assistants/hide", { key, hidden: hide }); }
  catch (e) { toast(e.message, "error"); return false; }
  const keys = AI.data.hidden.map((h) => h.key);
  if (S.status?.settings) S.status.settings.mcp_hidden = keys;
  aiFollow(AI.data.settings, keys);
  if ($("#settings").open && SET.tab === "assistants") renderSettings();
  const course = key.startsWith("course:");
  toast(hide ? (course ? "Course hidden from assistants" : "Hidden from assistants")
    : (course ? "Course shown to assistants" : "Shown to assistants"));
  return true;
}

// ---------------------------------------------------------------------------------------------
// A transcription's page: the Assistants panel, and the button in a lecture's course bar (youtube.js)
// ---------------------------------------------------------------------------------------------
function aiButton(id, key, hide, label) {
  return `<button type="button" class="btn btn-sm" id="${id}" data-ai-key="${esc(key)}" data-ai-hide="${hide}">${hide ? AI_ICON.eyeOff : AI_ICON.eye} ${label}</button>`;
}

// S.ai: what GET /api/jobs/<id> said (app/server.py job_assistants); reason says why it is hidden
function aiPanel() {
  const a = S.ai;
  if (!a) return "";
  const own = a.hidden ? aiButton("aiToggle", a.key, false, "Show to assistants") : aiButton("aiToggle", a.key, true, "Hide from assistants");
  let text, actions;
  if (a.reason === "switch") {
    text = `Hidden from assistants: ${AI_SWITCH[a.switch]} are switched off in Settings.`;
    actions = `<button type="button" class="btn btn-sm" data-open-settings="assistants">Open Settings</button>${a.hidden ? own : ""}`;
  } else if (a.reason === "course") {
    text = a.hidden ? "Hidden from assistants, with its course and on its own." : "Hidden from assistants with its course.";
    actions = aiButton("aiCourseShow", a.course_key, false, "Show course to assistants") + (a.hidden ? own : "");
  } else {
    text = a.reason === "hidden" ? "Hidden from assistants." : "Visible to assistants connected to Sedjem.";
    actions = own;
  }
  return `<div class="panel ai-panel" id="aiPanel"><h3>Assistants</h3>
    <p class="ai-state${a.visible ? "" : " off"}">${a.visible ? AI_ICON.eye : AI_ICON.eyeOff}<span>${esc(text)}</span></p>
    <div class="ai-actions">${actions}</div></div>`;
}

function aiCourseButton(j) {
  const a = S.ai;
  if (!a || !a.course_key || !j.course) return "";
  return a.course_hidden ? aiButton("aiCourse", a.course_key, false, "Show course to assistants")
    : aiButton("aiCourse", a.course_key, true, "Hide course from assistants");
}

function bindAi() {
  $$("#view [data-ai-key]").forEach((b) => (b.onclick = () => aiBusy(b, () => aiSetHidden(b.dataset.aiKey, b.dataset.aiHide === "true"))));
}

// The page's state after a change made on it or in Settings, worked out as the server does it: the switch for
// its kind first, then its course, then its own mark.
function aiFollow(settings, keys) {
  const a = S.ai;
  if (!a || S.route.name !== "job" || !settings) return;
  const hidden = new Set(keys || []);
  a.switch_on = settings[a.switch] !== false;
  a.hidden = hidden.has(a.key);
  a.course_hidden = !!a.course_key && hidden.has(a.course_key);
  a.hidden_key = a.course_hidden ? a.course_key : a.hidden ? a.key : null;
  a.reason = !a.switch_on ? "switch" : a.course_hidden ? "course" : a.hidden ? "hidden" : null;
  a.visible = !a.reason;
  const focused = document.activeElement?.id || "";
  const panel = $("#aiPanel"), course = $("#aiCourse");
  if (panel) panel.outerHTML = aiPanel();
  if (course && S.job) course.outerHTML = aiCourseButton(S.job);
  bindAi();
  if (/^ai/.test(focused)) ($(`#${focused}`) || $("#aiToggle"))?.focus();  // the button that took its place
}
