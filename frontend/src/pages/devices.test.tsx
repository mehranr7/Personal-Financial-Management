import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import Devices from "./devices";

afterEach(()=>{cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks();});

it("pairs on the selected interface and clears the private QR on dismissal", async ()=>{
  const host="192.168.1.10";
  const device={id:"test",name:"Phone",mode:"FULL",seen:null};
  const fetcher=vi.fn().mockResolvedValueOnce(Response.json({hosts:[host],active:null,devices:[]}))
    .mockResolvedValueOnce(Response.json({hosts:[host],active:host,devices:[device],identity:device.id,matrix:[[true]]}));
  vi.stubGlobal("fetch",fetcher);
  HTMLDialogElement.prototype.showModal=function(){this.open=true;};
  HTMLDialogElement.prototype.close=function(){this.open=false;};
  const client=new QueryClient();
  render(<QueryClientProvider client={client}><Devices/></QueryClientProvider>);
  fireEvent.change(await screen.findByPlaceholderText("My phone"),{target:{value:"Phone"}});
  fireEvent.change(screen.getByLabelText("Access"),{target:{value:"FULL"}});
  fireEvent.click(screen.getByText("Add and pair"));
  expect(await screen.findByLabelText("Private pairing QR")).toBeVisible();
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toMatchObject({action:"add",mode:"FULL",host,label:"Phone"});
  expect(client.getQueryData(["desktop-devices"])).not.toHaveProperty("matrix");
  fireEvent.click(screen.getByText("Done"));
  expect(screen.queryByLabelText("Private pairing QR")).toBeNull();
});
