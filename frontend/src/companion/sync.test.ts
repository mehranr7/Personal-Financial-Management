/// <reference types="node" />
// @vitest-environment node
import { expect, it } from "vitest";
import { createCipheriv, createHmac, randomBytes } from "node:crypto";
import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { desktopRequest, refresh, seal, unlock } from "./sync";

const secret = randomBytes(16);
const pair = {host: "127.0.0.1", code: secret.toString("hex")};
const key = (label: string) => createHmac("sha256", secret).update("ledgerly/v1/" + label).digest();
const row = {month: "2030-01", income: null, fixed: "20", variable: null, amount: "5", expenses: null, surplus: null};

async function send(host: string, request: string) {
  expect(host).toBe(pair.host);
  const nonce = Buffer.from(request.slice(0, 32), "hex");
  expect(request.slice(32, 96)).toBe(createHmac("sha256", key("request")).update(nonce).digest("hex"));
  const iv = randomBytes(12);
  const aes = createCipheriv("aes-256-gcm", key("forecast"), iv);
  aes.setAAD(nonce);
  const data = JSON.stringify({version: 1, currency: "EUR", revision: 15, months: [row]});
  return Buffer.concat([iv, aes.update(data), aes.final(), aes.getAuthTag()]).toString("base64");
}

it("authenticates updates, refuses stale data and rejects a replayed response", async () => {
  let reply = "";
  const result = await refresh(pair, async (host, request) => reply = await send(host, request));
  expect(result.forecast.months[0]).toEqual(row);
  await expect(refresh(pair, send, 15)).rejects.toThrow("Outdated");
  await expect(refresh(pair, async () => reply)).rejects.toThrow();
  await expect(refresh({...pair, code: "short"}, send)).rejects.toThrow();
});

it("opens cached data offline only with the device passphrase", async () => {
  const saved = await refresh(pair, send);
  const password = randomBytes(16).toString("hex");
  const text = await seal(saved, password);
  expect(text).not.toContain(pair.code);
  await expect(unlock(text, password)).resolves.toEqual(saved);
  await expect(unlock(text, password + "x")).rejects.toThrow();
  await expect(unlock(text.slice(4), password)).rejects.toThrow();
}, 20000);

const python = resolve("../backend/.venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
it.skipIf(!existsSync(python))("requires FULL, rejects replay and carries JSON, uploads and 204 responses", async () => {
  const bridge = async (_host: string, request: string) => execFileSync(python, ["-c", `
import json, sys, base64
from app.companion import respond
from app import companion_full
data=json.load(sys.stdin)
r=data["request"].encode()
assert r[96:100] == b"ffff" and int(r[100:108], 16) == len(r[108:])
def stub(call):
    if call["method"] == "DELETE":
        return {"status":204,"body":None}
    if call["path"] == "/imports/preview":
        payload=base64.b64decode(call["body"])
        assert call["boundary"].encode() in payload and b"test.csv" in payload
        return {"status":200,"body":{"uploaded":True}}
    return {"status":201,"body":json.loads(call["body"])}
companion_full.forward=stub
def call(full, seen):
    return respond(r[:96], bytes.fromhex(data["code"]), body=r[108:], rpc=True, full=full, seen=seen)
assert call(False,set()) is None
seen=set()
sys.stdout.buffer.write(call(True,seen))
assert call(True,seen) is None
`], {cwd: "../backend", input: JSON.stringify({code: pair.code, request}), encoding: "utf8"});
  const result = await desktopRequest(pair, bridge, "/budgets", {method:"POST", body:'{"name":"Lunch"}'});
  expect(result.status).toBe(201);
  expect(await result.json()).toEqual({name:"Lunch"});
  const form = new FormData();
  form.append("files", new File(["example"], "test.csv"));
  const upload = await desktopRequest(pair, bridge, "/imports/preview", {method:"POST", body:form});
  expect(await upload.json()).toEqual({uploaded:true});
  expect((await desktopRequest(pair, bridge, "/budgets/example", {method:"DELETE"})).status).toBe(204);
}, 30000);
it.skipIf(!existsSync(python))("exchanges a forecast and an offline change with Python", async () => {
  const pending = [{id: "a".repeat(32), base: "b".repeat(32), choice: "c".repeat(32)}];
  const saved = await refresh(pair, async (_, request) => execFileSync(python, ["-c", `
import json, sys
from app.companion import respond
data = json.load(sys.stdin)
source = {"currency": "EUR", "months": [dict(data["row"], due=[{"name": "excluded"}])]}
def review(edits):
    assert edits == data["pending"]
    return {"rows": [], "conflicts": [edits[0]["id"]], "choices": {}}
req = data["request"]
assert int(req[96:100], 16) == len(req[100:])
sys.stdout.buffer.write(respond(req[:96].encode(), bytes.fromhex(data["code"]), lambda: source,
                              body=req[100:].encode(), review=review))
`], {cwd: "../backend", input: JSON.stringify({row, code: pair.code, request, pending}), encoding: "utf8"}), 0, pending);
  expect(saved.forecast.months).toEqual([row]);
  expect(saved.pending).toEqual([]);
  expect(saved.review?.conflicts).toEqual([pending[0].id]);
}, 15000);
