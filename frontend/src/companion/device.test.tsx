import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { DeviceHome, invitation } from "./DeviceHome";
import { MobileShell } from "./MobileShell";
import { MemoryRouter } from "react-router-dom";

const qr = {app:"ledgerly", v:1, host:"192.168.1.10", name:"Laptop", code:"a".repeat(32)};
afterEach(() => {
  cleanup(); localStorage.clear(); delete window.__TAURI__; vi.restoreAllMocks();
});

it("does not accept unrelated QR codes or short secrets", () => {
  expect(() => invitation("https://example.org")).toThrow();
  expect(() => invitation(JSON.stringify({...qr,code:"12345"}))).toThrow();
  expect(invitation(JSON.stringify(qr)).host).toBe(qr.host);
});

it("requires device unlock and opens a pairing with the scanned address", async () => {
  const invoke = vi.fn().mockResolvedValueOnce("example-device-key").mockResolvedValueOnce(JSON.stringify(qr));
  window.__TAURI__ = {core:{invoke}};
  render(<DeviceHome session={({initial})=><p>{initial?.host}</p>}/>);
  expect(screen.queryByText("Scan desktop QR")).toBeNull();
  fireEvent.click(screen.getByText("Unlock Ledgerly"));
  fireEvent.click(await screen.findByText("Scan desktop QR"));
  expect(await screen.findByText(qr.host)).toBeVisible();
  expect(invoke.mock.calls.map(x=>x[1].action)).toEqual(["unlock","scan"]);
});

it("keeps all 14 destinations available in the touch navigation", () => {
  vi.spyOn(window, "scrollTo").mockImplementation(()=>{});
  render(<MemoryRouter><MobileShell/></MemoryRouter>);
  expect(new Set([...document.querySelectorAll("a")].map(a=>a.getAttribute("href"))).size).toBe(14);
});
