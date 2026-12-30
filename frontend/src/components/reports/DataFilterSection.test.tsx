import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DataFilter } from "../../api/dataFilter";
import { keyFromLabel } from "../../utils/filterKey";
import DataFilterSection from "./DataFilterSection";
import SubjectFilterEditor from "./SubjectFilterEditor";

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  save: vi.fn(),
  del: vi.fn(),
  blocked: vi.fn(),
  columns: vi.fn(),
  values: vi.fn(),
  showToast: vi.fn(),
}));

vi.mock("../../api/dataFilter", async (original) => ({
  ...(await original<typeof import("../../api/dataFilter")>()),
  getDataFilter: mocks.get,
  saveDataFilter: mocks.save,
  deleteDataFilter: mocks.del,
  listBlockedPeople: mocks.blocked,
  listColumns: mocks.columns,
  columnValues: mocks.values,
}));
vi.mock("../../api/groups", () => ({ listGroups: vi.fn().mockResolvedValue([{ id: 7, name: "Diretoria" }]) }));
vi.mock("../../api/users", () => ({ listUsers: vi.fn().mockResolvedValue([]) }));
vi.mock("../../context/ToastContext", () => ({ useToast: () => ({ showToast: mocks.showToast }) }));

const ANA = { kind: "user" as const, id: 5, name: "Ana" };

function filtro(parts: Partial<DataFilter> = {}): DataFilter {
  return {
    dataset_id: 3, name: "Modelo", enabled: true, role_name: "Comercial",
    fields: [{ key: "nome", label: "Nome", table: "Empresa", column: "Nome", dax: "DAX" }],
    table_dax: [{ table: "Empresa", dax: "DAX DA TABELA" }],
    values: [{ group_id: 7, user_id: null, subject_name: "Diretoria", subject_email: null, field_key: "nome", value: "Beta", all_values: false }],
    requires_identity: true, reports_count: 2, has_role_mapping: false, configured_on_dataset_id: null, ...parts,
  };
}

beforeEach(() => {
  Object.values(mocks).forEach((fn) => fn.mockReset());
  mocks.get.mockResolvedValue(filtro());
  mocks.save.mockImplementation(async () => filtro());
  mocks.blocked.mockResolvedValue([]);
  mocks.columns.mockResolvedValue({ columns: [{ table: "Empresa", column: "Nome", saved: 2 }, { table: "Local", column: "UF", saved: null }], message: null });
  mocks.values.mockResolvedValue({ values: ["Alfa", "Beta"], truncated: false, message: null });
});

const COLUNAS = [
  { table: "Empresa", column: "Nome", saved: 2, slicer_pages: ["Resumo"] },
  { table: "Local", column: "UF", saved: null, slicer_pages: [] },
];

async function abrirCartao(nome: string) {
  fireEvent.click(await screen.findByRole("button", { name: new RegExp(`^${nome}é`) }));
  await screen.findByRole("checkbox", { name: "Selecionar tudo" });
}

describe("SubjectFilterEditor", () => {
  beforeEach(() => mocks.columns.mockResolvedValue({ columns: COLUNAS, message: null, slicers_read: true }));
  const tela = () => render(<SubjectFilterEditor datasetId={3} subject={ANA} onSaved={() => {}} />);

  it("marcar um valor já aplica, sem mexer nos dos outros", async () => {
    tela();
    await abrirCartao("Nome");

    fireEvent.click(screen.getByRole("checkbox", { name: "Alfa" }));

    await waitFor(() => expect(mocks.save).toHaveBeenCalledTimes(1));
    expect(mocks.save).toHaveBeenCalledWith(3, {
      role_name: "Comercial",
      fields: [{ key: "nome", label: "Nome", table: "Empresa", column: "Nome" }],
      values: [
        { group_id: 7, user_id: null, field_key: "nome", value: "Beta", all_values: false },
        { group_id: null, user_id: 5, field_key: "nome", value: "Alfa", all_values: false },
      ],
    });
  });

  it("o primeiro filtro do modelo pede um sim antes e depois mostra o código", async () => {
    mocks.get.mockResolvedValue(filtro({ enabled: false, role_name: null, fields: [], values: [], table_dax: [] }));
    tela();
    await abrirCartao("Nome");

    fireEvent.click(screen.getByRole("checkbox", { name: "Alfa" }));
    expect(screen.getByText(/ficam bloqueados até você criar a função/)).toBeTruthy();
    expect(mocks.save).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Aplicar" }));

    expect(await screen.findByRole("button", { name: /Copiar código da tabela/ })).toBeTruthy();
    expect(mocks.save.mock.calls[0][1]).toMatchObject({ role_name: "Filtro do portal", fields: [{ key: "nome", table: "Empresa", column: "Nome" }] });
  });

  it("desfazer não grava nada", async () => {
    mocks.get.mockResolvedValue(filtro({ enabled: false, fields: [], values: [] }));
    tela();
    await abrirCartao("Nome");

    fireEvent.click(screen.getByRole("checkbox", { name: "Alfa" }));
    fireEvent.click(screen.getByRole("button", { name: "Desfazer" }));

    expect((screen.getByRole("checkbox", { name: "Alfa" }) as HTMLInputElement).checked).toBe(false);
    expect(mocks.save).not.toHaveBeenCalled();
  });

  it("os filtros das páginas já aparecem e as outras colunas ficam a um clique", async () => {
    tela();
    await screen.findByRole("button", { name: /^Nomeé/ });
    expect(screen.queryByRole("button", { name: /^UFé/ })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /Outras colunas do modelo/ }));

    expect(screen.getByRole("button", { name: /^UFé \(Tudo\)/ })).toBeTruthy();
  });

  it("a borracha limpa o filtro da pessoa", async () => {
    mocks.get.mockResolvedValue(filtro({ values: [{ group_id: null, user_id: 5, subject_name: "Ana", subject_email: null, field_key: "nome", value: "Beta", all_values: false }] }));
    tela();

    fireEvent.click(await screen.findByRole("button", { name: "Limpar o filtro Nome" }));

    await waitFor(() => expect(mocks.save).toHaveBeenCalledTimes(1));
    expect(mocks.save.mock.calls[0][1].values).toEqual([]);
  });
});

describe("DataFilterSection", () => {
  async function abrir() {
    const { container } = render(<DataFilterSection datasetId={3} />);
    const details = container.querySelector("details") as HTMLDetailsElement;
    details.open = true;
    fireEvent(details, new Event("toggle"));
    await screen.findByText("Publique o relatório.");
    return within(details);
  }

  it("mostra os passos do Power BI e só quem não está na lista de cima", async () => {
    const painel = await abrir();

    expect(painel.getByRole("button", { name: "Copiar o código de Empresa" })).toBeTruthy();
    expect(painel.getByText("Grupo Diretoria")).toBeTruthy();
    expect(painel.getByText("Nome: Beta")).toBeTruthy();
  });

  it("desativar pede confirmação", async () => {
    mocks.del.mockResolvedValue(undefined);
    const painel = await abrir();

    fireEvent.click(painel.getByRole("button", { name: "Desativar o filtro" }));
    expect(mocks.del).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Desativar" }));

    await waitFor(() => expect(mocks.del).toHaveBeenCalledWith(3));
  });
});

describe("keyFromLabel", () => {
  it("tira acento e junta com _", () => {
    expect(keyFromLabel("Região de Venda")).toBe("regiao_de_venda");
  });
});
