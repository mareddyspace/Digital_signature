import { describe, expect, it } from "vitest";
import { luminance, simulate } from "./emailClients";

const SIG = `<style>.x{color:red}</style><table class="sig" style="max-width:560px;background:#ffffff"><tr>
<td style="border-radius:8px;background-color:#eef2f7;color:#1f2933;box-shadow:0 1px 2px #000">Priya Sharma</td>
<td style="color:#2878d0"><img src="https://x.example/logo.svg" width="120" height="40" alt="VKnowTech">
<img src="https://x.example/photo.png" width="72" height="72" alt=""></td></tr></table>`;

describe("email app previews", () => {
  it("as designed changes nothing", () => {
    const r = simulate(SIG, "designed", { dark: true, picturesOff: true });
    expect(r.html).toBe(SIG);
    expect(r.notes).toEqual([]);
  });

  it("Outlook for Windows drops what Word can't render and lists it", () => {
    const r = simulate(SIG, "outlook_win");
    expect(r.html).not.toMatch(/border-radius|max-width|box-shadow/);
    expect(r.html).not.toContain("logo.svg");
    expect(r.html).toContain("VKnowTech"); // alt text in place of the SVG
    expect(r.html).toContain("photo.png");
    expect(r.notes.join(" ")).toMatch(/Rounded corners show square \(1\)/);
    expect(r.notes.join(" ")).toMatch(/SVG pictures are not shown \(1\)/);
  });

  it("Gmail removes style blocks and classes but keeps rounded corners", () => {
    const r = simulate(SIG, "gmail_web");
    expect(r.html).not.toContain("<style");
    expect(r.html).not.toContain('class="sig"');
    expect(r.html).toContain("border-radius:8px");
    expect(r.notes[0]).toMatch(/<style> blocks are removed \(1\)/);
  });

  it("warns when Gmail would clip or refuse the signature", () => {
    const big = SIG + "<p>" + "x".repeat(110 * 1024) + "</p>";
    const notes = simulate(big, "gmail_web").notes.join(" ");
    expect(notes).toMatch(/clips messages over 102 KB/);
    expect(notes).toMatch(/too long to save as a Gmail signature/);
  });

  it("pictures off shows alt text and flags pictures without it", () => {
    const r = simulate(SIG, "outlook_web", { picturesOff: true });
    expect(r.html).not.toMatch(/<img/);
    // The SVG logo is already alt text in Outlook, so one real picture is left to block.
    expect(r.notes.join(" ")).toMatch(/1 picture shows as a box/);
    expect(r.notes.join(" ")).toMatch(/1 picture has no alt text/);
  });

  it("Outlook dark mode darkens light backgrounds and lightens dark text, keeping brand colours", () => {
    const r = simulate(SIG, "outlook_win", { dark: true });
    const bg = /background-color:(#[0-9a-f]{6})/.exec(r.html)![1];
    const text = /;color:(#[0-9a-f]{6});?/.exec(r.html)![1];
    expect(luminance(bg)!).toBeLessThan(0.1);
    expect(luminance(text)!).toBeGreaterThan(0.5);
    expect(r.html).toContain("color:#2878d0"); // mid-tone brand blue stays
    expect(r.page.background).toBe("#1f1f1f");
  });

  it("Gmail app inverts everything in dark mode; Gmail web stays light", () => {
    expect(simulate(SIG, "gmail_app", { dark: true }).invertAll).toBe(true);
    const web = simulate(SIG, "gmail_web", { dark: true });
    expect(web.invertAll).toBe(false);
    expect(web.page.background).toBe("#ffffff");
  });

  it("says so when nothing differs", () => {
    expect(simulate('<table><tr><td style="color:#2878d0">Hi</td></tr></table>', "outlook_win").notes[0]).toMatch(/No differences/);
  });
});
