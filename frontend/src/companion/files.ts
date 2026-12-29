let selecting = false;
export function pickingFile() { return selecting; }

async function dialog(command: string, args: Record<string, string>) {
  selecting = true;
  try {
    return await window.__TAURI__!.core.invoke(command, args);
  } finally {
    selecting = false;
  }
}

export async function chooseStatements() {
  const reply = await dialog("pick_statements", {});
  if (!reply) return [];
  return reply.split("\n").map((encoded, i) => {
    const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
    const zip = bytes[0] === 80 && bytes[1] === 75;
    return new File([bytes], "statement-" + (i + 1) + (zip ? ".zip" : ".csv"),
      {type: zip ? "application/zip" : "text/csv"});
  });
}

export function saveReport(data: unknown) {
  return dialog("save_report", {report: JSON.stringify(data, null, 2)});
}
