/* Headless interaction verification with the installed Playwright runner. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createRequire} from "node:module";
import {readFile} from "node:fs/promises";
import {createInterface} from "node:readline";
import {test} from "node:test";

const require = createRequire(import.meta.url);
const {chromium} = require("playwright");
const fixture = Buffer.from([
  "BEGIN:VCARD", "VERSION:4.0", "N:North;Avery;;;", "FN:Avery North",
  "item1.TEL;VALUE=uri;TYPE=work:tel:+13065550123", "item1.X-ABLABEL:Dispatch",
  "EMAIL:avery@example.invalid", "ADR:;Unit 3;12 Example Way;Regina;SK;S4P 1A1;CA",
  "NOTE:synthetic lookup flag", "X-SYNTHETIC:<script>synthetic value</script>", "UID:synthetic-uid",
  "END:VCARD", "BEGIN:VCARD", "VERSION:4.0", "FN:Cedar Synthetic Ltd.", "KIND:org",
  "ORG:Cedar Synthetic Ltd.;Logistics", "END:VCARD", "",
].join("\r\n"));

const serverCode = `
import signal
from pathlib import Path
from tempfile import TemporaryDirectory
from contact_manager.server import FRONTEND, LocalServer
from contact_manager.storage import Vault

def stop(signum, frame):
    raise KeyboardInterrupt

signal.signal(signal.SIGTERM, stop)
with TemporaryDirectory(prefix="contact-manager-browser-") as directory:
    vault = Vault.initialize(Path(directory) / "vault", confirm_key=lambda _: None)
    with LocalServer(0, FRONTEND, vault) as app:
        print(app.launch_url, flush=True)
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass
`;

test("import, browse, stage and recover a synthetic original in Chromium", {timeout: 45000}, async () => {
  const server = spawn(process.env.CONTACT_MANAGER_PYTHON || "python", ["-c", serverCode], {stdio: ["ignore", "pipe", "inherit"]});
  const lines = createInterface({input: server.stdout});
  let browser;
  try {
    const [url] = await new Promise((resolve, reject) => {
      lines.once("line", line => resolve([line]));
      server.once("error", reject);
      server.once("exit", code => reject(new Error("Test server exited before launch (" + code + ").")));
    });
    browser = await chromium.launch({
      executablePath: process.env.CONTACT_MANAGER_BROWSER || undefined,
      headless: true,
    });
    const page = await browser.newPage({viewport: {width: 1360, height: 900}});
    page.setDefaultTimeout(8000);
    const errors = [];
    const external = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("request", request => {
      if (new URL(request.url()).origin !== new URL(url).origin && !request.url().startsWith("blob:")) {
        external.push(request.url());
      }
    });
    await page.goto(new URL(url).origin);
    await page.getByRole("alert").filter({hasText: "private link"}).waitFor();
    await page.goto(url);
    await page.getByRole("heading", {name: "Dashboard"}).waitFor();
    assert.equal(new URL(page.url()).hash, "");
    await page.getByRole("button", {name: "New import"}).click();
    await page.getByLabel("Source", {exact: true}).selectOption("icloud");
    await page.getByRole("button", {name: "Continue to file"}).click();
    await page.getByLabel("vCard file").setInputFiles({name: "wrong.txt", mimeType: "text/plain", buffer: fixture});
    await page.getByRole("alert").filter({hasText: ".vcf"}).waitFor();
    await page.getByLabel("vCard file").setInputFiles({name: "synthetic.vcf", mimeType: "text/vcard", buffer: fixture});
    await page.getByLabel("Session name").fill("Synthetic workspace");
    await page.getByRole("button", {name: "Review import"}).click();
    await page.getByRole("button", {name: "Import and verify"}).click();
    await page.getByText("Import finished. The original backup was verified.").waitFor();
    await page.getByRole("button", {name: "Browse contacts"}).click();
    await page.getByLabel("Filter", {exact: true}).selectOption("business");
    await page.getByRole("button", {name: "Cedar Synthetic Ltd."}).waitFor();
    await page.getByRole("button", {name: "Avery North"}).waitFor({state: "hidden"});
    await page.getByLabel("Filter", {exact: true}).selectOption("all");
    await page.getByLabel("Search contacts").fill("lookup flag");
    await page.getByRole("button", {name: "Avery North"}).click();
    const editor = page.getByRole("complementary", {name: "Contact details"});
    await editor.getByLabel("Display name").waitFor();
    assert.equal(await editor.getByLabel("Phone", {exact: true}).inputValue(), "tel:+13065550123");
    await editor.getByText("Original metadata").click();
    assert.match(await editor.getByText("<script>synthetic value</script>", {exact: true}).textContent(), /<script>/);
    await editor.getByLabel("Display name").fill("Avery Synthetic Draft");
    const phones = editor.locator("details").filter({has: page.locator("summary").filter({hasText: "Phone and email"})});
    await phones.getByLabel("Add field").selectOption("EMAIL");
    await editor.getByLabel("Email", {exact: true}).last().fill("incomplete");
    await editor.getByRole("button", {name: "Stage changes"}).click();
    await editor.getByText("Staged locally", {exact: true}).waitFor();
    await editor.getByText("Review these draft values").waitFor();
    await page.getByRole("button", {name: "Dashboard"}).click();
    const downloadEvent = page.waitForEvent("download");
    await page.getByRole("button", {name: "Download original"}).click();
    const download = await downloadEvent;
    assert.deepEqual(await readFile(await download.path()), fixture);
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", {name: "Close session…"}).click();
    await page.getByRole("button", {name: "Open", exact: true}).click();
    await page.getByRole("button", {name: "Browse contacts"}).click();
    await page.getByRole("button", {name: "Avery North"}).click();
    await editor.getByText("Saved original", {exact: true}).waitFor();
    assert.equal(await editor.getByLabel("Display name").inputValue(), "Avery North");
    await page.getByLabel("Appearance").selectOption("dark");
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
    await page.setViewportSize({width: 390, height: 844});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.screenshot({path: process.env.CONTACT_MANAGER_SCREENSHOT || undefined});
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  } finally {
    lines.close();
    await browser?.close();
    server.kill();
  }
});
