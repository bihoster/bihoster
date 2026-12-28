import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ServiceCatalog from "./ServiceCatalog";

const mocks = vi.hoisted(() => ({ listCatalog: vi.fn(), installService: vi.fn(), showToast: vi.fn() }));
vi.mock("../../api/services", () => ({ listCatalog: mocks.listCatalog, installService: mocks.installService }));
vi.mock("../../context/ToastContext", () => ({ useToast: () => ({ showToast: mocks.showToast }) }));

const item = {
  slug: "taskhoster", name: "taskhoster", description: "Quadros", icon: "view_kanban",
  registered: false, configured: true, can_install: true, installing: false, command: "docker compose -p taskhoster up -d",
};

beforeEach(() => Object.values(mocks).forEach((fn) => fn.mockReset()));

describe("ServiceCatalog", () => {
  it("instala só depois de confirmar", async () => {
    mocks.listCatalog.mockResolvedValue([item]);
    mocks.installService.mockResolvedValue(item);
    render(<ServiceCatalog onInstalled={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Instalar" }));
    expect(mocks.installService).not.toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole("button", { name: "Instalar" })[1]);
    await waitFor(() => expect(mocks.installService).toHaveBeenCalledWith("taskhoster"));
  });

  it("sem acesso ao Docker mostra o comando", async () => {
    mocks.listCatalog.mockResolvedValue([{ ...item, can_install: false }]);
    render(<ServiceCatalog onInstalled={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Ver comando" }));
    expect(screen.getByText(/docker compose -p taskhoster up -d/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Instalar" })).toBeNull();
  });
});

it("mostra a versão nova e atualiza depois de confirmar", async () => {
  mocks.listCatalog.mockResolvedValue([{ ...item, registered: true, version: "0.4.0", installed_version: "0.3.5", update_available: true }]);
  mocks.installService.mockResolvedValue(item);
  render(<ServiceCatalog onInstalled={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Atualizar" }));
  expect(screen.getByText(/Versão 0.4.0 disponível/)).toBeTruthy();
  fireEvent.click(screen.getAllByRole("button", { name: "Atualizar" })[1]);
  await waitFor(() => expect(mocks.installService).toHaveBeenCalledWith("taskhoster"));
});
