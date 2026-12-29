import { readForecast, type ForecastSnapshot } from "./forecast";

export type Pair = { host: string; code: string };
export type Edit = { id: string; base: string; choice: string };
export type Review = {
  choices: Record<string, string>; conflicts: string[];
  rows: {id: string; base: string; date: string; amount: string; name: string;
         current: string | null; editable: boolean}[];
};
export type Saved = Pair & { name?: string; full?: boolean; revision: number; forecast: ForecastSnapshot; review?: Review; pending?: Edit[] };
type Transport = (host: string, request: string) => Promise<string>;
const enc = new TextEncoder();
const random = (length: number) => crypto.getRandomValues(new Uint8Array(length));
const hex = (bytes: Uint8Array) => Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
const unpack = (s: string) => Uint8Array.from(atob(s), c => c.charCodeAt(0));
function pack(bytes: Uint8Array) {
  let text = "";
  for (let i = 0; i < bytes.length; i += 8192) text += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(text);
}

async function sign(secret: ArrayBuffer, data: BufferSource) {
  const key = await crypto.subtle.importKey("raw", secret, {name: "HMAC", hash: "SHA-256"}, false, ["sign"]);
  return crypto.subtle.sign("HMAC", key, data);
}

function keys(pair: Pair) {
  const code = pair.code.replace(/[-\s]/g, "");
  if (!/^[\da-f]{32}$/i.test(code)) throw Error("Enter all 32 characters of the pairing code.");
  const secret = Uint8Array.from(code.match(/../g)!, b => parseInt(b, 16)).buffer;
  const derive = (label: string) => sign(secret, enc.encode("ledgerly/v1/" + label));
  return {code, derive};
}

export async function desktopRequest(pair: Pair, transport: Transport, path: string, options: RequestInit) {
  const {derive} = keys(pair);
  const nonce = random(16), iv = random(12);
  let body = options.body;
  let boundary: string | undefined;
  if (body instanceof FormData) {
    const form = new Response(body);
    boundary = form.headers.get("content-type")?.split("boundary=")[1];
    body = pack(new Uint8Array(await form.arrayBuffer()));
  }
  const payload = enc.encode(JSON.stringify({method: options.method ?? "GET", path, body, boundary}));
  const key = await crypto.subtle.importKey("raw", await derive("input"), "AES-GCM", false, ["encrypt"]);
  const encrypted = await crypto.subtle.encrypt({name: "AES-GCM", iv, additionalData: nonce}, key, payload);
  const bytes = new Uint8Array(encrypted.byteLength + iv.length);
  bytes.set(iv); bytes.set(new Uint8Array(encrypted), iv.length);
  const packet = pack(bytes);
  if (packet.length > 16777216) throw Error("Select at most 8 MiB of statements.");
  const signed = new Uint8Array(16 + packet.length);
  signed.set(nonce); signed.set(enc.encode(packet), 16);
  const mac = await sign(await derive("rpc"), signed);
  const request = hex(nonce) + hex(new Uint8Array(mac)) + "ffff" + packet.length.toString(16).padStart(8, "0") + packet;
  const result = unpack(await transport(pair.host, request));
  const output = await crypto.subtle.importKey("raw", await derive("output"), "AES-GCM", false, ["decrypt"]);
  const plain = await crypto.subtle.decrypt({name: "AES-GCM", iv: result.slice(0, 12), additionalData: nonce},
    output, result.slice(12));
  const response = JSON.parse(new TextDecoder().decode(plain));
  return new Response(response.status === 204 ? null : JSON.stringify(response.body), {status: response.status});
}

export async function refresh(pair: Pair, transport: Transport, previous = 0, pending: Edit[] = []): Promise<Saved> {
  const {code, derive} = keys(pair);
  const nonce = random(16);
  let body = "";
  if (pending.length) {
    const iv = random(12);
    const write = await crypto.subtle.importKey("raw", await derive("edits"), "AES-GCM", false, ["encrypt"]);
    const encrypted = await crypto.subtle.encrypt({name: "AES-GCM", iv, additionalData: nonce},
      write, enc.encode(JSON.stringify(pending)));
    body = hex(iv) + hex(new Uint8Array(encrypted));
  }
  const mac = await sign(await derive("request"), new Uint8Array([...nonce, ...enc.encode(body)]));
  const reply = await transport(pair.host, hex(nonce) + hex(new Uint8Array(mac)) +
    body.length.toString(16).padStart(4, "0") + body);
  if (reply.length > 524288) throw Error("Oversized response");
  const bytes = unpack(reply);
  const key = await crypto.subtle.importKey("raw", await derive("forecast"), "AES-GCM", false, ["decrypt"]);
  const clear = await crypto.subtle.decrypt(
    {name: "AES-GCM", iv: bytes.slice(0, 12), additionalData: nonce}, key, bytes.slice(12));
  const data = JSON.parse(new TextDecoder().decode(clear));
  if (!Number.isSafeInteger(data.revision) || data.revision <= previous) throw Error("Outdated forecast");
  const review: Review | undefined = data.review;
  if (pending.length && !review) throw Error("Desktop did not confirm edits");
  return {host: pair.host, code, revision: data.revision, forecast: readForecast(data),
    full: data.full === true, review, pending: pending.filter(e => review?.conflicts.includes(e.id))};
}

async function storageKey(password: string, salt: BufferSource) {
  const base = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({name: "PBKDF2", hash: "SHA-256", salt, iterations: 600000},
    base, {name: "AES-GCM", length: 256}, false, ["encrypt", "decrypt"]);
}

export async function seal(data: Saved, password: string) {
  if (password.length < 12) throw Error("Use at least 12 characters.");
  const salt = random(16), iv = random(12);
  const encrypted = await crypto.subtle.encrypt({name: "AES-GCM", iv}, await storageKey(password, salt),
    enc.encode(JSON.stringify(data)));
  return pack(new Uint8Array([...salt, ...iv, ...new Uint8Array(encrypted)]));
}

export async function unlock(text: string, password: string): Promise<Saved> {
  const bytes = unpack(text);
  const clear = await crypto.subtle.decrypt({name: "AES-GCM", iv: bytes.slice(16, 28)},
    await storageKey(password, bytes.slice(0, 16)), bytes.slice(28));
  const saved = JSON.parse(new TextDecoder().decode(clear));
  return {...saved, forecast: readForecast(saved.forecast)};
}
