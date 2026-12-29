import { storageKey } from "./sync";

const encode = (s:string)=>new TextEncoder().encode(s);
async function digest(s:string) {
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256",encode(s)));
  return Array.from(hash,x=>x.toString(16).padStart(2,"0")).join("");
}

export interface Store {
  read<T>(path:string):Promise<T|undefined>;
  write(path:string,value:unknown):Promise<void>;
}

function openDB() {
  return new Promise<IDBDatabase>((resolve,reject)=>{
    const req=indexedDB.open("ledgerly-offline",1);
    req.onupgradeneeded=()=>req.result.createObjectStore("pages");
    req.onerror=()=>reject(req.error);
    req.onsuccess=()=>resolve(req.result);
  });
}

async function access(mode:IDBTransactionMode, action:(s:IDBObjectStore)=>IDBRequest) {
  const db=await openDB();
  try {
    return await new Promise((resolve,reject)=>{
      const tx=db.transaction("pages",mode);
      tx.onabort=()=>reject(tx.error);
      const req=action(tx.objectStore("pages"));
      tx.oncomplete=()=>resolve(req.result);
    });
  } finally {db.close();}
}

export async function forgetPages(code:string) {
  const id=await digest("ledgerly/pages/"+code);
  await access("readwrite",s=>s.delete(IDBKeyRange.bound(id+":",id+":~")));
}

export async function encryptedPages(code:string,password:string):Promise<Store> {
  const id=await digest("ledgerly/pages/"+code);
  const key=await storageKey(password,encode("offline-v1/"+code));
  const index=async(path:string)=>id+":"+await digest(code+"/"+path);
  return {
    async read<T>(path:string) {
      const name=await index(path);
      const entry=await access("readonly",s=>s.get(name)) as {iv:Uint8Array<ArrayBuffer>;data:ArrayBuffer}|undefined;
      if (!entry) return undefined;
      const bytes=await crypto.subtle.decrypt({name:"AES-GCM",iv:entry.iv,additionalData:encode(name)},key,entry.data);
      return JSON.parse(new TextDecoder().decode(bytes)) as T;
    },
    async write(path,value) {
      const name=await index(path);
      const iv=crypto.getRandomValues(new Uint8Array(12));
      const data=await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:encode(name)},key,encode(JSON.stringify(value)));
      await access("readwrite",s=>s.put({iv,data},name));
    }
  };
}
