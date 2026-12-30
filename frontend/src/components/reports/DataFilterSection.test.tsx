import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DataFilter } from "../../api/dataFilter";
import DataFilterSection, { keyFromLabel } from "./DataFilterSection";

const mocks = vi.hoisted(() => ({
  showToast: vi.fn(),
  getDataFilter: vi.fn(),
  saveDataFilter: vi.fn(),
  deleteDataFilter: vi.fn(),
  listBlockedPeople: vi.fn(),
  listGroups: vi.fn(),
  listUsers: vi.fn(),
  copyText: vi.fn(),
}));

vi.mock("../../context/ToastContext", () => ({ useToast: () => ({ showToast: mocks.showToast }) }));
vi.mock("../../api/dataFilter", () => ({
  getDataFilter: mocks.getDataFilter,
  saveDataFilter: mocks.saveDataFilter,
  deleteDataFilter: mocks.deleteDataFilter,
  listBlockedPeople: mocks.listBlockedPeople,
}));
vi.mock("../../api/groups", () => ({ listGroups: mocks.listGroups }));
vi.mock("../../api/users", () => ({ listUsers: mocks.listUsers }));
vi.mock("../../utils/clipboard", () => ({ copyText: mocks.copyText }));

function filter(parts: Partial<DataFilter> = {}): DataFilter {
  return {
    dataset_id: 3, name: "Modelo 1", enabled: false, role_name: null, fields: [], values: [], requires_identity: true,
    reports_count: 2, has_role_mapping: false, configured_on_dataset_id: null, ...parts,
  };
}

const ligado = () =>
  filter({
    enabled: true,
    role_name: "Filtro do portal",
    fields: [{ key: "empresa", label: "Empresa", dax: "VAR d = CUSTOMDATA()" }],
    values: [{ group_id: 7, user_id: null, subject_name: "Comercial", subject_email: null, field_key: "empresa", value: "Alfa", all_values: false }],
  });

beforeEach(() => {
  Object.values(mocks).forEach((fn) => fn.mockReset());
  mocks.getDataFilter.mockResolvedValue(filter());
  mocks.saveDataFilter.mockResolvedValue(ligado());
  mocks.deleteDataFilter.mockResolvedValue(undefined);
  mocks.listBlockedPeople.mockResolvedValue([]);
  mocks.listGroups.mockResolvedValue([{ id: 7, name: "Comercial", is_default: false, is_admin_group: false }]);
  mocks.listUsers.mockResolvedValue([{ id: 5, name: "Ana", email: "ana@example.com", groups: [], last_login: null, is_blocked: false }]);
  mocks.copyText.mockResolvedValue(undefined);
});

async function abrir(props: { onDirtyChange?: (dirty: boolean) => void } = {}) {
  render(<DataFilterSection datasetId={3} {...props} />);
  const details = screen.getByText("Filtro de dados").closest("details") as HTMLDetailsElement;
  details.open = true;
  fireEvent(details, new Event("toggle"));
  await screen.findByText(/Confira com um usuário de teste antes de usar com dados reais\./);
}

const digitar = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const clicar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

describe("DataFilterSection", () => {
  it("fechada nao consulta nada", () => {
    render(<DataFilterSection datasetId={3} />);

    expect(mocks.getDataFilter).not.toHaveBeenCalled();
  });

  it("sugere a chave sem acento e comecando por letra", () => {
    expect(keyFromLabel("Região de Saúde")).toBe("regiao_de_saude");
    expect(keyFromLabel("2 Empresa ")).toBe("empresa");
  });

  it("ativa, avisa o alcance e grava funcao, campo e valor", async () => {
    await abrir();

    expect(screen.getByRole("note").textContent).toMatch(/todos os 2 relatórios/);
    clicar("Ativar filtro de dados");
    digitar("Nome da função no modelo", " Filtro do portal ");
    digitar("Nome do campo", "Empresa");
    clicar("Adicionar campo");
    digitar("Grupo ou pessoa", "g:7");
    digitar("Valor", " Alfa ");
    clicar("Adicionar valor");
    clicar("Salvar filtro");

    await waitFor(() =>
      expect(mocks.saveDataFilter).toHaveBeenCalledWith(3, {
        role_name: "Filtro do portal",
        fields: [{ key: "empresa", label: "Empresa" }],
        values: [{ group_id: 7, user_id: null, field_key: "empresa", value: "Alfa", all_values: false }],
      }),
    );
    expect(await screen.findByLabelText("DAX do campo Empresa")).toBeTruthy();
    expect(mocks.showToast).toHaveBeenCalledWith("Filtro de dados salvo.");
  });

  it("recusa |, * e valor vazio, e todos os valores substitui os soltos", async () => {
    mocks.getDataFilter.mockResolvedValue(ligado());
    await abrir();
    digitar("Grupo ou pessoa", "g:7");

    for (const ruim of ["", "a|b", "*"]) {
      digitar("Valor", ruim);
      clicar("Adicionar valor");
      expect(screen.getByRole("alert").textContent).toMatch(/valor/i);
    }
    fireEvent.click(screen.getByLabelText("Todos os valores"));
    clicar("Adicionar valor");
    clicar("Salvar filtro");

    await waitFor(() => expect(mocks.saveDataFilter).toHaveBeenCalled());
    expect(mocks.saveDataFilter.mock.calls[0][1].values).toEqual([{ group_id: 7, user_id: null, field_key: "empresa", value: null, all_values: true }]);
  });

  it("copia o DAX e mostra quem ficaria sem abrir", async () => {
    mocks.getDataFilter.mockResolvedValue(ligado());
    mocks.listBlockedPeople.mockResolvedValue([{ user_id: 5, name: "Ana", email: "ana@example.com", reason: "Sem valor para Empresa." }]);
    await abrir();

    expect(await screen.findByText("Sem valor para Empresa.")).toBeTruthy();
    clicar("Copiar o DAX de Empresa");
    await waitFor(() => expect(mocks.copyText).toHaveBeenCalledWith("VAR d = CUSTOMDATA()"));
  });

  it("falha ao conferir os bloqueados nao diz que todos abrem", async () => {
    mocks.getDataFilter.mockResolvedValue(ligado());
    mocks.listBlockedPeople.mockRejectedValue(new Error("x"));
    await abrir();

    expect((await screen.findByRole("alert")).textContent).toMatch(/Não foi possível conferir/);
    expect(screen.queryByText(/conseguem abrir/)).toBeNull();
  });

  it("desativar pede confirmacao", async () => {
    mocks.getDataFilter.mockResolvedValueOnce(ligado()).mockResolvedValue(filter());
    await abrir();

    clicar("Desativar filtro");
    expect(mocks.deleteDataFilter).not.toHaveBeenCalled();
    clicar("Confirmar desativação");

    expect(await screen.findByRole("button", { name: "Ativar filtro de dados" })).toBeTruthy();
    expect(mocks.deleteDataFilter).toHaveBeenCalledWith(3);
  });

  it("com funcoes mapeadas ou filtro em outro cadastro nao deixa ativar", async () => {
    mocks.getDataFilter.mockResolvedValue(filter({ has_role_mapping: true }));
    await abrir();

    expect(screen.getByText(/os dois não podem ser usados juntos/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Ativar filtro de dados" })).toBeNull();
  });

  it("erro ao ler mostra o aviso e nenhum formulario", async () => {
    mocks.getDataFilter.mockRejectedValue({ response: { data: { detail: "Sem permissao" } } });
    render(<DataFilterSection datasetId={3} />);
    const details = screen.getByText("Filtro de dados").closest("details") as HTMLDetailsElement;
    details.open = true;
    fireEvent(details, new Event("toggle"));

    expect((await screen.findByRole("alert")).textContent).toBe("Sem permissao");
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("DataFilterSection: erros de uso que liberam demais", () => {
  it("diz que os valores se somam e como juntar dois campos na mesma tabela", async () => {
    const dois = ligado();
    dois.fields.push({ key: "unidade", label: "Unidade", dax: "VAR d = CUSTOMDATA()" });
    mocks.getDataFilter.mockResolvedValue(dois);
    await abrir();

    expect(screen.getByText(/se somam; um valor de pessoa não restringe o que o grupo já libera/)).toBeTruthy();
    expect(screen.getByText(/combinados com && \(E\), nunca com \|\| entre campos/)).toBeTruthy();
    expect(screen.getByLabelText("Exemplo de dois campos na mesma tabela").textContent).toMatch(/\)\)\s+&& \(CONTAINSSTRINGEXACT\(d, "\|unidade:\*\|"\)/);
  });

  it("todos os valores para o grupo padrao pede confirmacao", async () => {
    mocks.getDataFilter.mockResolvedValue(ligado());
    mocks.listGroups.mockResolvedValue([{ id: 1, name: "Todos os usuários", is_default: true, is_admin_group: false }]);
    await abrir();
    digitar("Grupo ou pessoa", "g:1");
    fireEvent.click(screen.getByLabelText("Todos os valores"));
    clicar("Adicionar valor");

    expect(screen.queryByText("Grupo Todos os usuários")).toBeNull();
    clicar("Não liberar");
    expect(screen.queryByRole("alertdialog")).toBeNull();
    clicar("Adicionar valor");
    clicar("Liberar para todos");

    expect(screen.getByText("Grupo Todos os usuários")).toBeTruthy();
  });

  it("remover um valor avisa que nao foi salvo e conta como pendencia", async () => {
    mocks.getDataFilter.mockResolvedValue(ligado());
    const onDirtyChange = vi.fn();
    await abrir({ onDirtyChange });
    expect(screen.queryByText(/Há mudanças não salvas/)).toBeNull();

    clicar("Remover Alfa de Comercial em Empresa");

    expect(screen.getByText(/Há mudanças não salvas/)).toBeTruthy();
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);
  });

  it("valor ou campo preenchido e nao adicionado impede salvar", async () => {
    mocks.getDataFilter.mockResolvedValue(ligado());
    await abrir();

    digitar("Valor", "Beta");
    clicar("Salvar filtro");
    expect(screen.getByRole("alert").textContent).toMatch(/valor preenchido e não adicionado/);

    digitar("Valor", "");
    digitar("Nome do campo", "Unidade");
    clicar("Salvar filtro");
    expect(screen.getByRole("alert").textContent).toMatch(/campo preenchido e não adicionado/);
    expect(mocks.saveDataFilter).not.toHaveBeenCalled();
  });

  it("remover um campo salvo lembra de tirar o DAX do modelo, mesmo depois de salvar", async () => {
    mocks.getDataFilter.mockResolvedValue(ligado());
    mocks.saveDataFilter.mockResolvedValue(filter({ enabled: true, role_name: "Filtro do portal", thumbnails_removed: 1 }));
    await abrir();

    clicar("Remover o campo Empresa");
    expect(screen.getByText(/Tire também o DAX dele da função no modelo/)).toBeTruthy();
    digitar("Nome do campo", "Região");
    clicar("Adicionar campo");
    clicar("Salvar filtro");

    await waitFor(() => expect(mocks.showToast).toHaveBeenCalledWith(expect.stringMatching(/miniaturas antigas/)));
    expect(screen.getByText(/Tire também o DAX dele da função no modelo/)).toBeTruthy();
  });
});
