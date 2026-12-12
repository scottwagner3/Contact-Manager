/* Headless interaction verification with the installed Playwright runner. */
import assert from "node:assert/strict";
import {spawn, spawnSync} from "node:child_process";
import {createRequire} from "node:module";
import {readFile} from "node:fs/promises";
import {createInterface} from "node:readline";
import {test} from "node:test";

const require = createRequire(import.meta.url);
const {chromium} = require("playwright");
const fixture = Buffer.from([
  "BEGIN:VCARD", "VERSION:4.0", "N:North;Avery;;;", "FN:Avery North",
  "item1.TEL;VALUE=uri;TYPE=work:tel:+13065550123", "item1.X-ABLABEL:Dispatch",
  "TEL;VALUE=uri:tel:+13065550151", "EMAIL:avery@EXAMPLE.INVALID", "ADR:;Unit 3;12 Example Way;Regina;SK;S4P 1A1;CA",
  "NOTE:synthetic lookup flag   ", "X-SYNTHETIC:<script>synthetic value</script>", "UID:synthetic-uid",
  "END:VCARD", "BEGIN:VCARD", "VERSION:4.0", "FN:Cedar Synthetic Ltd.", "KIND:org",
  "ORG:Cedar Synthetic Ltd.;Logistics", "EMAIL:dispatch@EXAMPLE.INVALID", "END:VCARD",
  "BEGIN:VCARD", "VERSION:4.0", "FN:Bramble Synthetic Ltd.", "KIND:org",
  "ORG:Bramble Synthetic Ltd.", "EMAIL:office@EXAMPLE.INVALID", "END:VCARD", "",
].join("\r\n"));

const serverCode = `
import signal
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from contact_manager.server import FRONTEND, LocalServer
from contact_manager.storage import Vault

def stop(signum, frame):
    raise KeyboardInterrupt

signal.signal(signal.SIGTERM, stop)
with TemporaryDirectory(prefix="contact-manager-browser-") as directory:
    vault = Vault.initialize(Path(directory) / "vault", confirm_key=lambda _: None)
    with LocalServer(0, FRONTEND, vault) as app:
        # Keep explicit approvals and skip/reject cases available in this workflow.
        app.workspace.save_settings({"revision": 0, "changes": {"standard": {"modes": {"R027": "P", "R123": "P"}}}})
        export = app.workspace.export
        def paced_export(payload, *, progress):
            if payload.get("filename") == "cancel-synthetic.vcf":
                progress("Preparing export for independent verification…")
                sleep(1.5)
            return export(payload, progress=progress)
        app.workspace.export = paced_export
        print(app.launch_url, flush=True)
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass
`;

test("review, reconcile, configure, recover and migrate synthetic contacts in Chromium", {timeout: 60000}, async () => {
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
    await page.keyboard.press("Tab");
    assert.equal(await page.getByRole("link", {name: "Skip to workspace"}).evaluate(link => document.activeElement === link), true);
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.activeElement?.id === "main");
    await page.getByRole("button", {name: "New import"}).click();
    await page.getByLabel("Source", {exact: true}).selectOption("icloud");
    await page.getByLabel("Workflow").selectOption("combined");
    await page.getByRole("button", {name: "Continue to file"}).click();
    await page.getByLabel("vCard file").setInputFiles({name: "wrong.txt", mimeType: "text/plain", buffer: fixture});
    await page.getByRole("alert").filter({hasText: ".vcf"}).waitFor();
    await page.getByLabel("vCard file").setInputFiles({name: "synthetic.vcf", mimeType: "text/vcard", buffer: fixture});
    await page.getByLabel("Session name").fill("Synthetic workspace");
    await page.getByRole("button", {name: "Review import"}).click();
    await page.getByRole("button", {name: "Import and verify"}).click();
    await page.getByText(/Import finished.*safe corrections saved/).waitFor();
    await page.getByRole("button", {name: "Review findings"}).click();
    await page.getByLabel("Category", {exact: true}).selectOption("Email");
    const reviewRow = page.getByRole("article", {name: "Avery North, R027"});
    await reviewRow.getByText("avery@EXAMPLE.INVALID", {exact: true}).waitFor();
    await reviewRow.getByText("avery@example.invalid", {exact: true}).waitFor();
    await reviewRow.getByRole("button", {name: "Approve", exact: true}).click();
    await page.getByText("Changes saved and findings rechecked.").waitFor();
    await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label") === "Cedar Synthetic Ltd., R027");
    await page.getByLabel("Status", {exact: true}).selectOption("accepted");
    await reviewRow.getByText("accepted", {exact: true}).waitFor();
    await page.getByLabel("Status", {exact: true}).selectOption("pending");
    await page.getByRole("article", {name: "Cedar Synthetic Ltd., R027"}).getByRole("button", {name: "Open contact editor"}).click();
    const editor = page.getByRole("complementary", {name: "Contact details"});
    await editor.getByLabel("Email", {exact: true}).fill("dispatch@example.invalid");
    await editor.getByRole("button", {name: "Stage changes"}).click();
    page.once("dialog", dialog => dialog.accept());
    await editor.getByRole("button", {name: "Save changes"}).click();
    await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label") === "Bramble Synthetic Ltd., R027");
    assert.equal(await page.getByLabel("Category", {exact: true}).inputValue(), "Email");
    await page.getByLabel("Category", {exact: true}).selectOption("");
    await page.getByLabel("Status", {exact: true}).selectOption("pending");
    const note = page.getByRole("article").filter({hasText: "R123"});
    await note.getByRole("button", {name: "Skip", exact: true}).click();
    await page.getByText("Review decision saved.", {exact: true}).waitFor();
    await page.getByLabel("Status", {exact: true}).selectOption("skipped");
    await note.getByText("skipped", {exact: true}).waitFor();
    await note.getByRole("button", {name: "Reject", exact: true}).click();
    await note.getByText("skipped", {exact: true}).waitFor({state: "hidden"});
    await page.getByLabel("Status", {exact: true}).selectOption("rejected");
    await note.getByText("rejected", {exact: true}).waitFor();
    await page.getByRole("button", {name: "Dashboard"}).click();
    await page.getByRole("button", {name: "Browse contacts"}).click();
    await page.getByLabel("Filter", {exact: true}).selectOption("business");
    await page.getByRole("button", {name: "Cedar Synthetic Ltd."}).waitFor();
    await page.getByRole("button", {name: "Avery North"}).waitFor({state: "hidden"});
    await page.getByLabel("Filter", {exact: true}).selectOption("all");
    await page.getByLabel("Issue category").selectOption("Email");
    await page.getByLabel("Review status").selectOption("accepted");
    await page.getByRole("button", {name: "Cedar Synthetic Ltd."}).waitFor({state: "hidden"});
    await page.getByLabel("Review status").selectOption("");
    await page.getByLabel("Issue category").selectOption("");
    await page.getByLabel("Search contacts").fill("lookup flag");
    await page.getByRole("button", {name: "Avery North"}).click();
    await editor.getByLabel("Display name").waitFor();
    assert.equal(await editor.getByLabel("Phone", {exact: true}).inputValue(), "tel:+1-306-555-0151");
    await editor.getByText("Original metadata").click();
    assert.match(await editor.getByText("<script>synthetic value</script>", {exact: true}).textContent(), /<script>/);
    await editor.getByLabel("Display name").fill("Avery Synthetic Draft");
    const phones = editor.locator("details").filter({has: page.locator("summary").filter({hasText: "Phone and email"})});
    await phones.getByLabel("Add field").selectOption("EMAIL");
    await editor.getByLabel("Email", {exact: true}).last().fill("incomplete");
    await editor.getByRole("button", {name: "Stage changes"}).click();
    await editor.getByText("Staged locally", {exact: true}).waitFor();
    await editor.getByText("Review these draft values").waitFor();
    await editor.getByLabel("Email", {exact: true}).last().fill("extra@example.invalid");
    await editor.getByRole("button", {name: "Stage changes"}).click();
    await editor.getByRole("button", {name: "Save changes"}).waitFor();
    page.once("dialog", dialog => dialog.accept());
    await editor.getByRole("button", {name: "Save changes"}).click();
    await page.getByText("Contact saved and findings rechecked.").waitFor();
    await page.getByRole("button", {name: "Dashboard"}).click();
    const downloadEvent = page.waitForEvent("download");
    await page.getByRole("button", {name: "Download original"}).click();
    const download = await downloadEvent;
    assert.deepEqual(await readFile(await download.path()), fixture);
    await page.getByRole("button", {name: "Close session", exact: true}).click();
    await page.getByRole("button", {name: "Open", exact: true}).click();
    await page.getByRole("button", {name: "Browse contacts"}).click();
    await page.getByRole("button", {name: "Avery Synthetic Draft", exact: true}).click();
    await editor.getByText("Saved working contact", {exact: true}).waitFor();
    assert.equal(await editor.getByLabel("Display name").inputValue(), "Avery Synthetic Draft");
    await page.getByRole("button", {name: "Dashboard"}).click();
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", {name: "Undo last action"}).click();
    await page.getByText("The last action was undone and findings were rechecked.").waitFor();
    await page.getByRole("button", {name: "Browse contacts"}).click();
    await page.getByRole("button", {name: "Avery North", exact: true}).click();
    assert.equal(await editor.getByLabel("Display name").inputValue(), "Avery North");
    await page.getByRole("button", {name: "Add contact", exact: true}).click();
    await page.getByLabel("New contact display name").fill("Synthetic Extra");
    await page.getByRole("button", {name: "Create contact", exact: true}).click();
    await page.getByText("Contact created. Add other fields in the contact editor.").waitFor();
    await editor.getByRole("heading", {name: "Synthetic Extra"}).waitFor();
    page.once("dialog", dialog => dialog.accept());
    await editor.getByRole("button", {name: "Duplicate contact"}).click();
    await page.getByText("Contact duplicated with a new internal ID.").waitFor();
    page.once("dialog", dialog => dialog.accept());
    await editor.getByRole("button", {name: "Delete contact"}).click();
    await page.getByText("Working contact deleted. You can undo this action.").waitFor();
    await page.getByLabel("Appearance").selectOption("dark");
    await page.waitForFunction(() => document.documentElement.dataset.theme === "dark");
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
    await page.setViewportSize({width: 390, height: 844});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.screenshot({path: process.env.CONTACT_MANAGER_SCREENSHOT || undefined});
    const mergedFixture = Buffer.from([
      "BEGIN:VCARD", "VERSION:3.0", "N:North;Avery;;;", "FN:Avery North",
      "EMAIL:avery@example.invalid", "BDAY:2000-02-28", "NOTE:Original private synthetic note",
      "END:VCARD", "BEGIN:VCARD", "VERSION:3.0", "N:North;Avery;;;", "FN:Avery North",
      "EMAIL:avery@example.invalid", "BDAY:--0229", "item1.X-SAMPLE:Protected synthetic source",
      "END:VCARD", "BEGIN:VCARD", "VERSION:3.0", "N:Vale;Taylor;;;", "FN:Taylor Vale",
      "EMAIL:taylor@example.invalid", "END:VCARD", "",
    ].join("\r\n"));
    await page.setViewportSize({width: 1360, height: 900});
    await page.getByRole("button", {name: "Dashboard"}).click();
    await page.getByRole("button", {name: "Close session", exact: true}).click();
    await page.getByRole("button", {name: "New import"}).click();
    await page.getByRole("button", {name: "Continue to file"}).click();
    await page.getByLabel("vCard file").setInputFiles({name: "merge-fixture.vcf", mimeType: "text/vcard", buffer: mergedFixture});
    await page.getByRole("button", {name: "Review import"}).click();
    await page.getByRole("button", {name: "Import and verify"}).click();
    await page.getByText("Import finished. The original backup was verified.").waitFor();
    await page.getByRole("button", {name: "Duplicates", exact: true}).click();
    await page.getByRole("button", {name: "Skip pair"}).click();
    await page.getByText("Pair skipped for this session.").waitFor();
    await page.getByLabel("Duplicate status").selectOption("skipped");
    await page.getByRole("button", {name: "Return to pending"}).click();
    await page.getByText("Pair returned to pending.").waitFor();
    await page.getByLabel("Duplicate status").selectOption("pending");
    await page.getByRole("button", {name: "Reject pair"}).click();
    await page.getByText("Pair rejected for this session.").waitFor();
    await page.getByLabel("Duplicate status").selectOption("rejected");
    await page.getByRole("button", {name: "Return to pending"}).click();
    await page.getByRole("button", {name: "Return to pending"}).waitFor({state: "hidden"});
    await page.getByLabel("Duplicate status").selectOption("pending");
    await page.getByRole("button", {name: "Preview merge"}).click();
    const approveMerge = page.getByRole("button", {name: "Approve merge"});
    await approveMerge.waitFor();
    assert.equal(await approveMerge.isDisabled(), true);
    const resolution = page.getByLabel("Resolution 1", {exact: true});
    const keep = await resolution.locator("option").filter({hasText: "--0229"}).getAttribute("value");
    await resolution.selectOption(keep);
    page.once("dialog", dialog => dialog.accept());
    await approveMerge.click();
    await page.getByText("Contacts merged. Duplicate candidates were recomputed.").waitFor();
    await page.getByRole("heading", {name: "No duplicate pairs"}).waitFor();

    await page.getByRole("button", {name: "Change history", exact: true}).click();
    await page.getByLabel("Action type").selectOption("merge");
    await page.getByLabel("Search history").fill("Protected synthetic source");
    await page.getByRole("button", {name: /View changeset/}).click();
    const changeset = page.getByRole("region", {name: "Changeset details"});
    await changeset.getByText("Before", {exact: true}).first().waitFor();
    await changeset.getByText("After", {exact: true}).first().waitFor();

    await page.getByRole("button", {name: "Export contacts", exact: true}).click();
    await page.getByLabel("Export scope").selectOption("selected");
    await page.getByLabel("Search export contacts").fill("Avery");
    await page.getByRole("checkbox", {name: "Avery North"}).check();
    await page.getByRole("button", {name: "Preview compatibility"}).click();
    await page.getByRole("checkbox", {name: "I reviewed the destination compatibility warnings"}).check();
    await page.getByLabel("Export filename").fill("cancel-synthetic.vcf");
    await page.getByRole("button", {name: "Verify and download"}).click();
    await page.getByText("Preparing export for independent verification…").waitFor();
    await page.getByRole("button", {name: "Cancel operation"}).click();
    await page.getByRole("alert").filter({hasText: "Operation cancelled. No output was delivered."}).waitFor();
    await page.getByLabel("Export filename").fill("verified-synthetic.vcf");
    const selectedDownload = page.waitForEvent("download");
    await page.getByRole("button", {name: "Verify and download"}).click();
    const one = await readFile(await (await selectedDownload).path(), "utf8");
    assert.equal((one.match(/BEGIN:VCARD/g) ?? []).length, 1);
    assert.match(one, /BDAY:--0229/);
    assert.match(one, /item1\.X-SAMPLE:Protected synthetic source/);
    assert.match(one, /NOTE:Original private synthetic note/);
    await page.getByText(/Verified and downloaded 1 contact/).waitFor();
    await page.getByLabel("Export scope").selectOption("all");
    await page.getByRole("button", {name: "Preview compatibility"}).click();
    await page.getByRole("checkbox", {name: "I reviewed the destination compatibility warnings"}).check();
    const fullDownload = page.waitForEvent("download");
    await page.getByRole("button", {name: "Verify and download"}).click();
    const all = await readFile(await (await fullDownload).path(), "utf8");
    assert.equal((all.match(/BEGIN:VCARD/g) ?? []).length, 2);
    await page.getByText(/Verified and downloaded 2 contacts/).waitFor();

    await page.getByRole("button", {name: "Change history", exact: true}).click();
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", {name: "Restore entire session"}).click();
    await page.getByText("The original session was restored.").waitFor();
    await page.getByRole("button", {name: "Dashboard"}).click();
    const preserved = page.waitForEvent("download");
    await page.getByRole("button", {name: "Download original"}).click();
    assert.deepEqual(await readFile(await (await preserved).path()), mergedFixture);

    await page.getByRole("button", {name: "Excel and CSV", exact: true}).click();
    await page.getByLabel("Workbook scope").selectOption("selected");
    await page.getByLabel("Search export contacts").fill("Taylor");
    const workbookButton = page.getByRole("button", {name: "Download working XLSX"});
    assert.equal(await workbookButton.isDisabled(), true);
    await page.getByRole("checkbox", {name: "Taylor Vale"}).check();
    const selectedWorkbook = page.waitForEvent("download");
    await workbookButton.click();
    assert.equal((await selectedWorkbook).suggestedFilename(), "working-contacts.xlsx");
    await page.getByLabel("Workbook scope").selectOption("all");
    const fullWorkbook = page.waitForEvent("download");
    await workbookButton.click();
    const contents = await readFile(await (await fullWorkbook).path());
    const edited = spawnSync(process.env.CONTACT_MANAGER_PYTHON || "python", ["-c", `
from io import BytesIO
import sys
from openpyxl import load_workbook
workbook = load_workbook(BytesIO(sys.stdin.buffer.read()))
sheet = workbook['Contacts']
note = next(cell.column for cell in sheet[1] if cell.value == 'Notes')
sheet.cell(2, note).value = None
sheet.delete_rows(4)
workbook.save(sys.stdout.buffer)
`], {input: contents});
    assert.equal(edited.status, 0, edited.stderr?.toString());
    await page.getByLabel("XLSX workbook").setInputFiles({name: "edited-synthetic.xlsx", mimeType: "application/octet-stream", buffer: edited.stdout});
    await page.getByRole("button", {name: "Preview workbook changes"}).click();
    await page.getByText("1 edited · 0 added · 1 deleted · 1 cleared cells").waitFor();
    await page.getByText("Delete Taylor Vale").waitFor();
    const workbookApply = page.getByRole("button", {name: "Apply approved workbook changes"});
    assert.equal(await workbookApply.isDisabled(), true);
    await page.getByRole("checkbox", {name: /I approve all listed changes/}).check();
    await workbookApply.click();
    await page.getByText("Spreadsheet changes saved and all contacts rescanned.").waitFor();
    await page.getByRole("button", {name: "Preview workbook changes"}).click();
    await page.getByRole("alert").filter({hasText: "stale"}).waitFor();
    await page.getByText("Raw original CSV", {exact: true}).click();
    const csvButton = page.getByRole("button", {name: "Download raw original CSV"});
    assert.equal(await csvButton.isDisabled(), true);
    await page.getByRole("checkbox", {name: "I will open the CSV as text"}).check();
    const csvDownload = page.waitForEvent("download");
    await csvButton.click();
    const csv = await readFile(await (await csvDownload).path(), "utf8");
    assert.match(csv, /Original private synthetic note/);
    assert.match(csv, /Taylor Vale/);
    await page.getByRole("button", {name: "Change history", exact: true}).click();
    await page.getByLabel("Action type").selectOption("spreadsheet");
    await page.getByText(/Spreadsheet import #/).waitFor();
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", {name: "Undo last action"}).click();
    await page.getByText("The last action was undone and findings were rechecked.").waitFor();
    await page.getByRole("button", {name: "Contacts", exact: true}).click();
    await page.getByRole("button", {name: "Taylor Vale", exact: true}).waitFor();

    await page.getByRole("button", {name: "Settings", exact: true}).click();
    await page.getByLabel("Interface text size").selectOption("large");
    await page.waitForFunction(() => document.documentElement.dataset.text === "large");
    await page.getByLabel("Interface contrast").selectOption("high");
    await page.waitForFunction(() => document.documentElement.dataset.contrast === "high");
    await page.getByLabel("Phone display format").selectOption("e164");
    await page.getByText("Advanced cleanup rules").click();
    await page.getByLabel("Find rules").fill("R054");
    assert.equal(await page.getByLabel("R054 mode").locator("option[value='A']").count(), 0);
    await page.getByLabel("Find rules").fill("R152");
    assert.equal(await page.getByLabel("R152 mode").locator("option[value='I']").count(), 0);
    await page.getByRole("button", {name: "Save Standard profile"}).click();
    await page.getByText("Standard profile saved.", {exact: true}).waitFor();
    await page.getByLabel("Settings scope").selectOption("session");
    assert.match(await page.getByLabel("Phone display format").locator("option:checked").textContent(), /Inherit International/);
    await page.getByLabel("Use the latest Standard snapshot and retain these overrides").check();
    await page.getByRole("button", {name: "Save session overrides"}).click();
    await page.getByText("Session settings saved and findings rescanned.").waitFor();
    assert.match(await page.getByLabel("Phone display format").locator("option:checked").textContent(), /Inherit Compact/);
    const preferencesDownload = page.waitForEvent("download");
    await page.getByRole("button", {name: "Download preferences"}).click();
    const preferences = JSON.parse(await readFile(await (await preferencesDownload).path(), "utf8"));
    assert.deepEqual(Object.keys(preferences.preferences).sort(), ["display", "regionConfirmed", "retentionDays", "standard"]);
    assert.equal(preferences.preferences.standard.phone_format, "e164");
    await page.reload();
    await page.waitForFunction(() => document.documentElement.dataset.text === "large" &&
      document.documentElement.dataset.theme === "dark" && document.documentElement.dataset.contrast === "high");
    const name = await page.locator(".top-session").textContent();
    await page.getByRole("button", {name: "Contacts", exact: true}).click();
    await page.getByRole("button", {name: "Taylor Vale", exact: true}).click();
    await editor.getByLabel("Display name").fill("Taylor Unsaved Synthetic Draft");
    await editor.getByRole("button", {name: "Stage changes"}).click();
    await editor.getByText("Staged locally", {exact: true}).waitFor();
    await page.getByRole("button", {name: "Dashboard"}).click();
    page.once("dialog", dialog => dialog.dismiss());
    await page.getByRole("button", {name: /Close session/}).click();
    assert.equal(await page.locator(".top-session").textContent(), name);
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", {name: /Close session/}).click();
    await page.getByRole("button", {name: "Resume last session"}).click();
    await page.getByText("Saved session reopened from its verified backup.").waitFor();
    await page.getByRole("button", {name: "Contacts", exact: true}).click();
    await page.getByRole("button", {name: "Taylor Vale", exact: true}).waitFor();

    await page.getByRole("button", {name: "Storage and recovery", exact: true}).click();
    const storage = page.getByRole("region", {name: "Saved session storage"});
    const workingRow = storage.getByRole("listitem").filter({hasText: name});
    await workingRow.waitFor();
    assert.equal(await workingRow.getByRole("button", {name: "Delete working session"}).isDisabled(), true);
    await page.getByRole("button", {name: "Dashboard"}).click();
    await page.getByRole("button", {name: "Close session", exact: true}).click();
    await page.getByRole("button", {name: "Storage and recovery", exact: true}).click();
    page.once("dialog", dialog => dialog.accept());
    await workingRow.getByRole("button", {name: "Delete working session"}).click();
    await page.getByText("Working session deleted. The original backup was retained.").waitFor();
    await page.getByLabel("Review detached originals after").selectOption("30");
    await page.getByText("Backup retention preference saved.").waitFor();
    const archive = page.getByRole("region", {name: "Original backup retention"}).getByRole("listitem")
      .filter({hasText: "merge-fixture.vcf"});
    const detachedDownload = page.waitForEvent("download");
    await archive.getByRole("button", {name: "Download detached original"}).click();
    assert.deepEqual(await readFile(await (await detachedDownload).path()), mergedFixture);
    page.once("dialog", dialog => dialog.accept());
    await archive.getByRole("button", {name: "Delete detached backup"}).click();
    await page.getByText("Detached original backup deleted.").waitFor();
    await storage.getByText("Synthetic workspace", {exact: true}).waitFor();

    const migrationFixture = Buffer.from([
      "BEGIN:VCARD", "VERSION:4.0", "N:Sample;Élise;;;", "FN:Élise Sample", "KIND:individual",
      "PRODID:-//Apple Inc.//macOS 15.0//EN", "TEL;TYPE=WORK;VALUE=uri:tel:+12025550101;ext=004",
      "EMAIL:elise@EXAMPLE.INVALID", "ADR;TYPE=HOME:;;1 Sample Way;Example;MA;00501;US",
      "PHOTO:data:image/jpeg;base64,/9j/2Q==", "X-SYNTHETIC:Keep this value", "END:VCARD", "",
    ].join("\r\n"));
    await page.getByRole("button", {name: "Dashboard"}).click();
    await page.getByRole("button", {name: "New import"}).click();
    await page.getByLabel("Source", {exact: true}).selectOption("google");
    await page.getByLabel("Intended destination").selectOption("icloud");
    await page.getByLabel("Workflow").selectOption("migration");
    await page.getByRole("button", {name: "Continue to file"}).click();
    await page.getByLabel("vCard file").setInputFiles({name: "migration-fixture.vcf", mimeType: "text/vcard", buffer: migrationFixture});
    await page.getByRole("button", {name: "Review import"}).click();
    await page.getByRole("button", {name: "Import and verify"}).click();
    await page.getByText("The suggested producer differs from the selected source.", {exact: false}).waitFor();
    assert.equal(await page.getByRole("button", {name: "Cleanup review", exact: true}).isDisabled(), true);
    await page.getByRole("button", {name: "Export contacts", exact: true}).click();
    const preview = page.getByRole("button", {name: "Preview compatibility"});
    await preview.click();
    await page.getByText("Blocked · KIND · 1").waitFor();
    assert.equal(await page.getByRole("button", {name: "Verify and download"}).count(), 0);
    await page.getByText("Advanced compatibility settings").click();
    const allowExclusions = page.getByRole("checkbox", {name: "Propose exclusions for unsupported fields or metadata"});
    await allowExclusions.check();
    await preview.click();
    await page.getByText("Exclusion · KIND · 1").waitFor();
    const reportDownload = page.waitForEvent("download");
    await page.getByRole("button", {name: "Download compatibility report"}).click();
    const report = JSON.parse(await readFile(await (await reportDownload).path(), "utf8"));
    assert.equal(report.rule, "R155");
    assert.ok(report.findings.some(finding => finding.field === "KIND" && finding.level === "exclude"));
    const verify = page.getByRole("button", {name: "Verify and download"});
    assert.equal(await verify.isDisabled(), true);
    const approvalWarning = page.getByRole("checkbox", {name: "I reviewed the destination compatibility warnings"});
    const approvalTransform = page.getByRole("checkbox", {name: "I approve the listed destination transformations"});
    const approvalExclude = page.getByRole("checkbox", {name: "I approve the listed exclusions from this file"});
    await approvalWarning.check();
    await approvalTransform.check();
    assert.equal(await verify.isDisabled(), true);
    await approvalExclude.check();
    const migrationVcf = page.waitForEvent("download");
    await verify.click();
    const converted = await readFile(await (await migrationVcf).path(), "utf8");
    assert.match(converted, /VERSION:3\.0/);
    assert.match(converted, /TEL;TYPE=WORK:\+12025550101 ext\. 004/);
    assert.match(converted, /PHOTO;ENCODING=b;TYPE=JPEG:\/9j\/2Q==/);
    assert.match(converted, /EMAIL:elise@EXAMPLE.INVALID/);
    assert.match(converted, /X-SYNTHETIC:Keep this value/);

    await page.getByLabel("Export destination").selectOption("outlook-new");
    assert.deepEqual(await page.getByLabel("Destination format").locator("option").evaluateAll(options => options.map(option => option.value)),
      ["csv-outlook"]);
    await allowExclusions.check();
    await preview.click();
    await approvalWarning.check();
    await approvalTransform.check();
    await approvalExclude.check();
    const migrationCsv = page.waitForEvent("download");
    await verify.click();
    const outlook = await migrationCsv;
    assert.match(outlook.suggestedFilename(), /\.csv$/);
    const outlookCsv = await readFile(await outlook.path(), "utf8");
    assert.match(outlookCsv, /"E-mail Address"/);
    assert.match(outlookCsv, /"00501"/);
    assert.match(outlookCsv, /"\+12025550101 ext\. 004"/);
    await page.getByRole("button", {name: "Dashboard", exact: true}).click();
    const originalMigration = page.waitForEvent("download");
    await page.getByRole("button", {name: "Download original"}).click();
    assert.deepEqual(await readFile(await (await originalMigration).path()), migrationFixture);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  } finally {
    lines.close();
    await browser?.close();
    server.kill();
  }
});
