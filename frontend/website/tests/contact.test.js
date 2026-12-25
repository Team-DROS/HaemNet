// Runs the real contact.js against a small stand-in page: node --test frontend/website/tests/contact.test.js
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const SCRIPT = fs.readFileSync(path.join(__dirname, "../src/assets/contact.js"), "utf8");
const settle = () => new Promise((resolve) => setTimeout(resolve, 5));

function openPage({ details = [], message = "", reply }) {
  const page = { sent: [], resets: 0, status: { textContent: "" }, button: { disabled: false }, location: { href: "" } };
  const form = {
    name: { value: "Asha" },
    email: { value: "asha@example.com" },
    message: { value: message },
    querySelectorAll: () => details.map(([detail, value]) => ({ dataset: { detail }, value })),
    querySelector: () => page.button,
    addEventListener: (_, handler) => { page.submit = () => handler({ preventDefault() {} }); },
  };
  const window = {
    HAEMNET: { apiUrl: "https://api.example/", turnstileSiteKey: "key" },
    location: page.location,
    turnstile: {
      render: (_, options) => { page.verify = options.callback; return "widget"; },
      reset: () => { page.resets += 1; },
    },
  };
  const document = {
    getElementById: (id) => ({ "contact-form": form, "contact-status": page.status })[id],
    createElement: () => ({}),
    head: { appendChild: (script) => script.onload() },
  };
  const fetch = (url, options) => { page.sent.push({ url, body: JSON.parse(options.body) }); return reply(); };
  vm.runInNewContext(SCRIPT, { window, document, fetch });
  return page;
}

const accepted = () => Promise.resolve({ ok: true, json: () => Promise.resolve({}) });

test("hospital details are sent at the top of the message", async () => {
  const page = openPage({ details: [["Hospital", " City Care "], ["City", "Chennai"], ["Phone", ""]], message: "Hello", reply: accepted });
  page.verify("token");
  page.submit();
  await settle();
  assert.equal(page.sent[0].url, "https://api.example/api/contact");
  assert.equal(page.sent[0].body.message, "Hospital: City Care\nCity: Chennai\nHello");
  assert.equal(page.location.href, "/thank-you");
});

test("the plain contact form still sends only its message", async () => {
  const page = openPage({ message: "Just a question", reply: accepted });
  page.verify("token");
  page.submit();
  await settle();
  assert.equal(page.sent[0].body.message, "Just a question");
});

test("nothing is sent before the spam check passes", () => {
  const page = openPage({ reply: accepted });
  page.submit();
  assert.equal(page.sent.length, 0);
});

test("after a network failure the visitor can verify and send again", async () => {
  const page = openPage({ message: "Hello", reply: () => Promise.reject(new Error("offline")) });
  page.verify("first");
  page.submit();
  await settle();
  assert.equal(page.resets, 1);
  assert.equal(page.button.disabled, false);
  page.verify("second");
  page.submit();
  assert.equal(page.sent[1].body.turnstile_token, "second");
});
