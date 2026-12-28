import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Register from "./Register";

const mocks = vi.hoisted(() => ({ settings: null as unknown, register: vi.fn() }));

vi.mock("../context/BrandingContext", () => ({ useBranding: () => ({ settings: mocks.settings }) }));
vi.mock("../api/auth", () => ({ register: mocks.register }));

function abrir(settings: Record<string, unknown> | null) {
  mocks.settings = settings === null ? null : { logo_url: null, allow_registration: true, ...settings };
  return render(
    <MemoryRouter>
      <Register />
    </MemoryRouter>,
  );
}

function preencher() {
  fireEvent.change(screen.getByPlaceholderText("Seu nome"), { target: { value: "Ana" } });
  fireEvent.change(screen.getByPlaceholderText("voce@empresa.com"), { target: { value: "ana@teste.com" } });
  fireEvent.change(screen.getByPlaceholderText("Mínimo 8 caracteres"), { target: { value: "senha-forte-1" } });
}

beforeEach(() => {
  mocks.register.mockReset();
  mocks.register.mockResolvedValue({});
});

describe("Register - código de instalação", () => {
  it("não mostra o campo quando a instalação não pede o código", () => {
    abrir({ setup_token_required: false });
    expect(screen.queryByText("Código de instalação")).toBeNull();
  });

  it("não mostra o campo com a marca ainda sem carregar nem com backend antigo", () => {
    abrir(null);
    expect(screen.queryByText("Código de instalação")).toBeNull();
  });

  it("sem o código no pedido, cadastra só com nome, e-mail e senha", async () => {
    abrir({});
    preencher();
    fireEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    await waitFor(() => expect(mocks.register).toHaveBeenCalledWith("Ana", "ana@teste.com", "senha-forte-1", undefined));
  });

  it("mostra o campo, obrigatório, e envia o código digitado", async () => {
    abrir({ setup_token_required: true });
    const campo = screen.getByPlaceholderText("O código definido em SETUP_TOKEN no .env") as HTMLInputElement;
    expect(campo.required).toBe(true);
    preencher();
    fireEvent.change(campo, { target: { value: " codigo-secreto " } });
    fireEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    await waitFor(() =>
      expect(mocks.register).toHaveBeenCalledWith("Ana", "ana@teste.com", "senha-forte-1", "codigo-secreto"),
    );
  });

  it("mostra o motivo quando o código é recusado", async () => {
    mocks.register.mockRejectedValue({ response: { data: { detail: "Código de instalação inválido." } } });
    abrir({ setup_token_required: true });
    preencher();
    fireEvent.change(screen.getByPlaceholderText("O código definido em SETUP_TOKEN no .env"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    expect(await screen.findByText("Código de instalação inválido.")).toBeTruthy();
  });
});
