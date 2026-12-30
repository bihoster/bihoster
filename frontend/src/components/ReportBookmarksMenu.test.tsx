import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createRef, type RefObject } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as bookmarksApi from "../api/reportBookmarks";
import type { ReportBookmark } from "../api/reportBookmarks";
import type { ReportEmbedHandle } from "./ReportEmbed";
import ReportBookmarksMenu from "./ReportBookmarksMenu";

const showToast = vi.hoisted(() => vi.fn());
vi.mock("../context/ToastContext", () => ({ useToast: () => ({ showToast }) }));
vi.mock("../api/reportBookmarks", () => ({
  listBookmarks: vi.fn(),
  createBookmark: vi.fn(),
  updateBookmark: vi.fn(),
  deleteBookmark: vi.fn(),
}));

const listBookmarks = vi.mocked(bookmarksApi.listBookmarks);
const createBookmark = vi.mocked(bookmarksApi.createBookmark);
const updateBookmark = vi.mocked(bookmarksApi.updateBookmark);
const deleteBookmark = vi.mocked(bookmarksApi.deleteBookmark);

const item = (id: number, name: string, is_default = false): ReportBookmark => ({
  id,
  name,
  state: `estado-${id}`,
  is_default,
  created_at: "2026-12-30T12:00:00Z",
});

const embed = { applyBookmarkState: vi.fn(), captureBookmarkState: vi.fn() };
const embedRef = createRef() as RefObject<ReportEmbedHandle | null>;
embedRef.current = embed as unknown as ReportEmbedHandle;

const menu = (ready: boolean) => <ReportBookmarksMenu embedRef={embedRef} workspaceId={3} reportId={34} ready={ready} />;

async function abrir(ready = false) {
  const view = render(menu(ready));
  await waitFor(() => expect(listBookmarks).toHaveBeenCalled());
  fireEvent.click(screen.getByRole("button", { name: "Indicadores" }));
  return view;
}

beforeEach(() => {
  vi.clearAllMocks();
  listBookmarks.mockResolvedValue([item(1, "Minha região"), item(2, "Diretoria", true)]);
  embed.applyBookmarkState.mockResolvedValue(undefined);
  embed.captureBookmarkState.mockResolvedValue("estado-novo");
  createBookmark.mockResolvedValue(item(3, "Novo"));
  updateBookmark.mockResolvedValue(item(1, "Minha região"));
  deleteBookmark.mockResolvedValue(undefined);
});

describe("ReportBookmarksMenu - padrao", () => {
  it("aplica o padrao uma unica vez, so depois de o relatorio ficar pronto", async () => {
    const view = render(menu(false));
    await waitFor(() => expect(listBookmarks).toHaveBeenCalledWith(3, 34));
    expect(embed.applyBookmarkState).not.toHaveBeenCalled();

    view.rerender(menu(true));
    await waitFor(() => expect(embed.applyBookmarkState).toHaveBeenCalledWith("estado-2"));
    view.rerender(menu(false));
    view.rerender(menu(true));

    expect(embed.applyBookmarkState).toHaveBeenCalledTimes(1);
  });

  it("avisa quando o padrao nao pode ser aplicado", async () => {
    embed.applyBookmarkState.mockRejectedValue(new Error("x"));
    render(menu(true));

    await waitFor(() => expect(showToast).toHaveBeenCalledWith(expect.stringContaining("Não foi possível aplicar"), "error"));
  });

  it("se a primeira leitura falha, abrir a lista depois nao aplica o padrao", async () => {
    listBookmarks.mockRejectedValueOnce(new Error("x"));
    const view = render(menu(false));
    await waitFor(() => expect(listBookmarks).toHaveBeenCalledTimes(1));
    view.rerender(menu(true));

    fireEvent.click(screen.getByRole("button", { name: "Indicadores" }));

    expect(await screen.findByTitle('Aplicar "Diretoria"')).toBeTruthy();
    expect(listBookmarks).toHaveBeenCalledTimes(2);
    expect(embed.applyBookmarkState).not.toHaveBeenCalled();
  });

  it("quem ja escolheu um indicador nao tem a escolha trocada pelo padrao", async () => {
    const view = await abrir(false);
    fireEvent.click(await screen.findByTitle('Aplicar "Minha região"'));
    view.rerender(menu(true));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(embed.applyBookmarkState.mock.calls).toEqual([["estado-1"]]);
  });
});

describe("ReportBookmarksMenu - lista", () => {
  it("salva a visao atual com nome e padrao e le a lista de novo", async () => {
    await abrir();
    fireEvent.change(screen.getByLabelText("Salvar a visão atual"), { target: { value: "  Novo  " } });
    fireEvent.click(screen.getByLabelText("Usar como padrão"));
    fireEvent.click(screen.getByRole("button", { name: "Salvar" }));

    await waitFor(() => expect(listBookmarks).toHaveBeenCalledTimes(2));
    expect(createBookmark).toHaveBeenCalledWith(3, 34, { name: "Novo", state: "estado-novo", is_default: true });
  });

  it("nao grava quando nao da para capturar a visao", async () => {
    embed.captureBookmarkState.mockResolvedValue(null);
    await abrir();
    fireEvent.change(screen.getByLabelText("Salvar a visão atual"), { target: { value: "Novo" } });
    fireEvent.click(screen.getByRole("button", { name: "Salvar" }));

    expect((await screen.findByRole("alert")).textContent).toContain("capturar a visão atual");
    expect(createBookmark).not.toHaveBeenCalled();
  });

  it("mostra a mensagem do servidor, como o limite de 20", async () => {
    createBookmark.mockRejectedValue({ response: { data: { detail: "Limite de 20 indicadores" } } });
    await abrir();
    fireEvent.change(screen.getByLabelText("Salvar a visão atual"), { target: { value: "Novo" } });
    fireEvent.click(screen.getByRole("button", { name: "Salvar" }));

    expect((await screen.findByRole("alert")).textContent).toBe("Limite de 20 indicadores");
  });

  it("atualiza a visao, troca o padrao e tira o padrao", async () => {
    await abrir();

    fireEvent.click(await screen.findByRole("button", { name: 'Atualizar "Minha região" com a visão atual' }));
    await waitFor(() => expect(updateBookmark).toHaveBeenCalledWith(3, 34, 1, { state: "estado-novo" }));
    await waitFor(() => expect(listBookmarks).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole("button", { name: 'Usar "Minha região" como padrão' }));
    await waitFor(() => expect(updateBookmark).toHaveBeenCalledWith(3, 34, 1, { is_default: true }));
    await waitFor(() => expect(listBookmarks).toHaveBeenCalledTimes(3));
    fireEvent.click(screen.getByRole("button", { name: 'Deixar de usar "Diretoria" como padrão' }));
    await waitFor(() => expect(updateBookmark).toHaveBeenCalledWith(3, 34, 2, { is_default: false }));
  });

  it("renomeia e so exclui depois de confirmar", async () => {
    await abrir();

    fireEvent.click(await screen.findByRole("button", { name: 'Renomear "Minha região"' }));
    fireEvent.change(screen.getByLabelText("Novo nome do indicador"), { target: { value: "Sul" } });
    fireEvent.submit(screen.getByLabelText("Novo nome do indicador").closest("form")!);
    await waitFor(() => expect(updateBookmark).toHaveBeenCalledWith(3, 34, 1, { name: "Sul" }));
    await waitFor(() => expect(screen.queryByLabelText("Novo nome do indicador")).toBeNull());

    fireEvent.click(screen.getByRole("button", { name: 'Excluir "Diretoria"' }));
    expect(deleteBookmark).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Excluir" }));
    await waitFor(() => expect(deleteBookmark).toHaveBeenCalledWith(3, 34, 2));
  });

  it("fecha com Esc e avisa a tela", async () => {
    const onOpenChange = vi.fn();
    render(<ReportBookmarksMenu embedRef={embedRef} workspaceId={3} reportId={34} ready={false} onOpenChange={onOpenChange} />);
    fireEvent.click(screen.getByRole("button", { name: "Indicadores" }));
    expect(onOpenChange).toHaveBeenLastCalledWith(true);

    fireEvent.keyDown(document, { key: "Escape" });

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
  });
});
