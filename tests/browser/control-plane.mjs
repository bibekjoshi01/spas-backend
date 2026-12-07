/**
 * Real browser QA against an isolated local server. Node 22+ and Chrome CDP.
 * See docs/qa-production-readiness.md. Never targets a production hostname.
 */
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const base = process.env.QA_BASE_URL || "http://localhost:8765";
const debug = process.env.QA_CHROME_URL || "http://127.0.0.1:9334";
const output = process.env.QA_OUTPUT_DIR || "/tmp/spas-control-plane-qa";
for (const address of [base, debug]) {
  const url = new URL(address);
  assert(["localhost", "127.0.0.1", "[::1]"].includes(url.hostname), "QA must use a disposable localhost server");
}
await mkdir(output, { recursive: true });
const target = await (await fetch(debug + "/json/new?" + encodeURIComponent("about:blank"), { method: "PUT" })).json();
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});
let sequence = 0;
const pending = new Map();
const exceptions = [];
const checks = [];
socket.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (message.id) {
    const waiter = pending.get(message.id);
    if (!waiter) return;
    pending.delete(message.id);
    if (message.error) waiter.reject(new Error(JSON.stringify(message.error)));
    else waiter.resolve(message.result);
  } else if (message.method === "Runtime.exceptionThrown") {
    exceptions.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
  } else if (message.method === "Page.javascriptDialogOpening") {
    exceptions.push("Unexpected native dialog: " + message.params.type);
    command("Page.handleJavaScriptDialog", { accept: true }).catch(() => {});
  }
});
const command = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++sequence;
  const timer = setTimeout(() => { pending.delete(id); reject(new Error("CDP command timed out: " + method)); }, 30000);
  pending.set(id, {
    resolve(value) { clearTimeout(timer); resolve(value); },
    reject(error) { clearTimeout(timer); reject(error); },
  });
  socket.send(JSON.stringify({ id, method, params }));
});
async function evaluate(expression) {
  const result = await command("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  return result.result?.value;
}
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function wait(expression, timeout = 30000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    try { if (await evaluate(expression)) return; } catch { /* Navigation replaces the context. */ }
    await pause(100);
  }
  throw new Error("Timed out: " + expression);
}
async function navigate(route) {
  await command("Page.navigate", { url: base + route });
  await wait("location.pathname === " + JSON.stringify(route.split("?")[0]) + " && document.readyState === 'complete'");
}
async function click(selector) {
  const q = JSON.stringify(selector);
  await wait("!!document.querySelector(" + q + ")");
  await evaluate("document.querySelector(" + q + ").scrollIntoView({block:'center'})");
  await pause(60);
  const rect = await evaluate("(function(){const r=document.querySelector(" + q + ").getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()");
  await command("Input.dispatchMouseEvent", { type: "mousePressed", x: rect.x, y: rect.y, button: "left", clickCount: 1 });
  await command("Input.dispatchMouseEvent", { type: "mouseReleased", x: rect.x, y: rect.y, button: "left", clickCount: 1 });
}
async function fill(name, value) {
  await evaluate("(function(){const e=document.querySelector('[name=" + name + "]');e.value=" + JSON.stringify(value) + ";e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))})()");
}
async function check(expression, message) {
  assert(await evaluate(expression), message);
  checks.push(message);
  console.log("PASS " + message);
}
async function screenshot(name) {
  const image = await command("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  await writeFile(path.join(output, name + ".png"), Buffer.from(image.data, "base64"));
}
async function key(keyName, code, modifiers = 0) {
  await command("Input.dispatchKeyEvent", { type: "keyDown", key: keyName, code, modifiers });
  await command("Input.dispatchKeyEvent", { type: "keyUp", key: keyName, code, modifiers });
}
async function modal(url) {
  await click('[data-modal-url="' + url + '"]');
  await wait("!!document.querySelector('#modal-body form')");
}
async function saved() {
  await wait("!document.querySelector('#modal-body form')");
  await pause(1000);
  await wait("document.readyState === 'complete'");
}
async function api(route, method = "GET", data) {
  return evaluate("(async function(){const r=await fetch(" + JSON.stringify(route) + ",{method:" + JSON.stringify(method) + ",headers:{'Content-Type':'application/json','X-CSRFToken':document.querySelector('meta[name=csrf-token]')?.content||''},body:" + (data === undefined ? "undefined" : "JSON.stringify(" + JSON.stringify(data) + ")") + "});return {status:r.status,data:await r.json()}})()");
}
try {
  await command("Page.enable");
  await command("Runtime.enable");
  await command("Network.enable");
  await command("Network.clearBrowserCookies");
  await command("Network.setCacheDisabled", { cacheDisabled: true });
  await command("Storage.clearDataForOrigin", { origin: base, storageTypes: "all" });
  await command("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await navigate("/accounts/login/");
  await check("getComputedStyle(document.body).backgroundColor === 'rgb(2, 6, 23)'", "Local stylesheet renders the login page");
  await fill("username", process.env.QA_USERNAME || "qa-operator");
  await fill("password", "incorrect");
  await click('#platform-login-form [type="submit"]');
  await wait("document.querySelector('[data-form-error]').textContent.includes('Invalid credentials')");
  await check("!document.querySelector('[type=submit]').disabled", "Invalid login preserves a usable form");
  await fill("password", process.env.QA_PASSWORD || "BrowserQA!8274");
  await click('#platform-login-form [type="submit"]');
  await wait("location.pathname === '/dashboard' && !!document.querySelector('[data-logout-url]')");
  await screenshot("dashboard-desktop");
  await check("!!document.querySelector('meta[name=csrf-token]').content", "Authenticated pages supply the CSRF token");
  await click('[data-sidebar-toggle]');
  await check("document.body.classList.contains('sidebar-collapsed')", "Desktop navigation collapses");
  await click('[data-sidebar-toggle]');
  await navigate("/dashboard/clients");
  await check("document.querySelectorAll('#tenants-table > tr').length === 10", "Client directory paginates");
  await click('a[href="?page=2"]');
  await wait("location.search.includes('page=2')");
  await check("document.querySelectorAll('#tenants-table > tr').length >= 2", "Client directory second page loads");
  await navigate("/dashboard/clients");
  await fill("q", "no-matching-college");
  await click('form[method=get] [type=submit]');
  await wait("document.body.textContent.includes('No clients found')");
  await check("document.body.textContent.includes('Try clearing filters')", "Empty client searches explain recovery");
  await navigate("/dashboard/clients");
  await modal("/dashboard/clients/create");
  await check("document.activeElement.name === 'name' && document.querySelector('main').inert", "Modal receives focus and isolates the page");
  await evaluate("document.querySelector('#modal-body [type=submit]').focus()");
  await key("Tab", "Tab");
  await check("document.activeElement.name === 'name'", "Keyboard focus stays inside the modal");
  await key("Escape", "Escape");
  await check("!document.querySelector('[role=dialog]') && !document.querySelector('main').inert", "Escape closes an idle modal and restores the page");
  const run = Date.now().toString(36);
  const college = "QA Browser College " + run;
  const subdomain = "qa-browser-" + run;
  await modal("/dashboard/clients/create");
  await fill("name", college);
  await fill("subdomain", "public");
  await fill("university_name", "QA University");
  await fill("admin_username", "principal");
  await fill("admin_email", "principal@example.edu");
  await fill("admin_password", "BrowserPrincipal!8274");
  await evaluate("(function(){const original=window.fetch;window.fetch=function(){window.fetch=original;return Promise.resolve(new Response('<!doctype html><h1>Server Error (500)</h1>',{status:500,headers:{'content-type':'text/html'}}))}})()");
  await click('#modal-body [type=submit]');
  await wait("document.querySelector('[data-form-error]').textContent.includes('directory before retrying') && !document.querySelector('#modal-body [type=submit]').disabled");
  await check("!document.querySelector('[data-form-error]').textContent.includes('<!doctype') && document.querySelector('[name=admin_email]').value === 'principal@example.edu'", "HTML server errors are readable and preserve the form");
  await evaluate("(function(){const original=window.fetch;window.fetch=function(){window.fetch=original;return Promise.reject(new TypeError('Failed to fetch'))}})()");
  await click('#modal-body [type=submit]');
  await wait("document.querySelector('[data-form-error]').textContent.includes('connection ended') && !document.querySelector('#modal-body [type=submit]').disabled");
  await check("document.querySelector('[name=admin_email]').value === 'principal@example.edu'", "Dropped connections preserve input and explain safe recovery");
  await click('#modal-body [type=submit]');
  await wait("!!document.querySelector('[name=subdomain][aria-invalid=true]')");
  await check("document.activeElement.name === 'subdomain'", "Validation identifies and focuses the invalid field");
  await fill("subdomain", subdomain);
  await evaluate("(function(){window.__qaCreateCalls=0;const original=window.fetch;window.fetch=function(){window.__qaCreateCalls++;return original.apply(this,arguments)}})()");
  await click('#modal-body [type=submit]');
  await check("document.querySelector('#modal-body form').getAttribute('aria-busy') === 'true' && !!document.querySelector('[role=status] .cp-spinner')", "Client setup displays a persistent spinner");
  await key("Escape", "Escape");
  await check("!!document.querySelector('#modal-body form')", "Pending provisioning cannot be dismissed accidentally");
  await evaluate("document.querySelector('#modal-body form').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}))");
  await check("window.__qaCreateCalls === 1", "Repeated submission creates only one server request");
  await saved();
  await wait("document.body.textContent.includes(" + JSON.stringify(college) + ")");
  const clientId = await evaluate("Array.from(document.querySelectorAll('#tenants-table tr')).find(r=>r.textContent.includes(" + JSON.stringify(college) + ")).id.replace('tenant-','')");
  const detail = "/dashboard/clients/" + clientId;
  await navigate(detail);
  await check("document.body.textContent.includes(" + JSON.stringify(subdomain + ".localhost") + ")", "Created client exposes its primary domain");
  await modal(detail + "/edit");
  await fill("name", college + " Updated");
  await fill("subdomain", subdomain + "-new");
  await click('#modal-body [type=submit]');
  await saved();
  await check("document.body.textContent.includes(" + JSON.stringify(subdomain + "-new.localhost") + ")", "Client rename updates its domain");
  await modal(detail + "/confirm/deactivate");
  await click('#modal-body [type=submit]');
  await saved();
  await check("!!document.querySelector('[data-modal-url$=\"/confirm/activate\"]')", "Client suspension updates the available action");
  await modal(detail + "/confirm/activate");
  await click('#modal-body [type=submit]');
  await saved();
  await check("!!document.querySelector('[data-modal-url$=\"/confirm/deactivate\"]')", "Suspended clients can be reactivated");
  const users = detail + "/users";
  await navigate(users);
  await check("document.body.textContent.includes('principal')", "Initial administrator appears in the client directory");
  await modal(users + "/create");
  await fill("username", "qa-teacher");
  await fill("email", "teacher@example.edu");
  await fill("first_name", "QA Teacher");
  await fill("password", "BrowserTeacher!8274");
  await click('#modal-body [type=submit]');
  await saved();
  await check("document.body.textContent.includes('qa-teacher')", "New users are created through the UI");
  const userId = await evaluate("Array.from(document.querySelectorAll('#users-table-body tr')).find(r=>r.textContent.includes('qa-teacher')).id.replace('user-','')");
  await click("#user-" + userId + " summary");
  await check("(function(){const r=document.querySelector('#user-" + userId + " [data-action-menu-panel]').getBoundingClientRect();return r.left>=0 && r.right<=innerWidth && r.bottom<=innerHeight})()", "Action menus fit within the viewport");
  await modal(users + "/" + userId + "/edit");
  await fill("first_name", "Edited Teacher");
  await click('#modal-body [type=submit]');
  await saved();
  await check("document.body.textContent.includes('Edited Teacher')", "User edits preserve the selected client context");
  await click("#user-" + userId + " summary");
  await modal(users + "/" + userId + "/confirm/deactivate");
  await click('#modal-body [type=submit]');
  await saved();
  await check("document.querySelector('#user-" + userId + "').textContent.includes('Disabled')", "Users can be disabled without deletion");
  await click("#user-" + userId + " summary");
  await modal(users + "/" + userId + "/confirm/activate");
  await click('#modal-body [type=submit]');
  await saved();
  await check("document.querySelector('#user-" + userId + "').textContent.includes('Active')", "Disabled users can be restored");
  await modal(users + "/create");
  await fill("username", "qa-teacher");
  await fill("email", "duplicate@example.edu");
  await fill("password", "BrowserTeacher!8274");
  await click('#modal-body [type=submit]');
  await wait("!!document.querySelector('[name=username][aria-invalid=true]')");
  await check("document.querySelector('[name=email]').value === 'duplicate@example.edu'", "Duplicate-user validation preserves entered values");
  await key("Escape", "Escape");
  for (let number = 0; number < 10; number++) {
    const result = await api("/api/control-plane-mod/clients/" + clientId + "/users", "POST", { username: "extra" + number, email: "extra" + number + "@example.edu", password: "ExtraStaffQA!8274" });
    assert.equal(result.status, 201, JSON.stringify(result));
  }
  await navigate(users);
  await check("document.querySelectorAll('#users-table-body > tr').length === 10 && document.body.textContent.includes('of 12 users')", "User directory paginates large clients");
  await fill("q", "teacher@example.edu");
  await click('form[method=get] [type=submit]');
  await wait("document.querySelectorAll('#users-table-body > tr').length === 1 && location.search.includes('q=')");
  await check("document.body.textContent.includes('qa-teacher')", "User search matches email addresses");
  await navigate(users);
  for (const [width, height] of [[375, 812], [768, 1024], [1440, 1000]]) {
    await command("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
    await pause(150);
    await check("document.documentElement.scrollWidth <= innerWidth + 1", "No page overflow at " + width + "px");
    await modal(users + "/create");
    await check("Array.from(document.querySelectorAll('#modal-body [aria-describedby]')).every(e=>e.getAttribute('aria-describedby').split(/\\s+/).every(id=>!!document.getElementById(id)))", "Field help is connected at " + width + "px");
    await check("(function(){const r=document.querySelector('#modal-body form').parentElement.getBoundingClientRect();return r.top>=0 && r.bottom<=innerHeight+1})()", "User modal fits " + width + "px viewport");
    await screenshot("user-modal-" + width);
    await key("Escape", "Escape");
    if (width < 1280) {
      await click("[data-sidebar-toggle]");
      await pause(350);
      await check("document.body.classList.contains('sidebar-open') && !document.querySelector('#sidebar').inert", "Mobile navigation opens at " + width + "px");
      await click("[data-sidebar-close]");
      await check("!document.body.classList.contains('sidebar-open') && !document.querySelector('main').inert", "Mobile navigation closes at " + width + "px");
    }
  }
  await screenshot("users-desktop");
  await click("[data-logout-url]");
  await wait("location.pathname === '/accounts/login/'");
  await check("!!document.querySelector('#platform-login-form')", "Sign-out returns to login");
  await command("Page.navigate", { url: base + "/dashboard" });
  await wait("location.pathname === '/accounts/login/' && !!document.querySelector('#platform-login-form')");
  await check("location.search.includes('next=')", "Signed-out sessions cannot reopen the dashboard");
  assert.deepEqual(exceptions, [], "Browser console must have no uncaught JavaScript errors");
  checks.push("No uncaught JavaScript exceptions");
  await writeFile(path.join(output, "results.json"), JSON.stringify({ passed: checks.length, checks, clientId }, null, 2));
  console.log("PASS " + checks.length + " real-browser checks; artifacts: " + output);
} catch (error) {
  await screenshot("failure").catch(() => {});
  await writeFile(path.join(output, "failure.json"), JSON.stringify({ error: error.stack, exceptions, checks }, null, 2));
  throw error;
} finally {
  socket.close();
}
