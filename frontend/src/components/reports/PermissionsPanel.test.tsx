import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Panel, PanelEntry } from "../../api/accessPanel";
import PermissionsPanel from "./PermissionsPanel";

const mocks = vi.hoisted(() => ({
  getPanel: vi.fn(),
  putSubject: vi.fn(),
  inviteByEmail: vi.fn(),
  emailStatus: vi.fn().mockResolvedValue({ configured: false }),
  searchSubjects: vi.fn(),
  showToast: vi.fn(),
}));

vi.mock("../../api/emailSettings", () => ({ getEmailStatus: () => mocks.emailStatus() ?? Promise.resolve({ configured: false }) }));
vi.mock("../../api/accessPanel", () => ({
  getPanel: mocks.getPanel,
  putSubject: mocks.putSubject,
  inviteByEmail: mocks.inviteByEmail,
  searchSubjects: mocks.searchSubjects,
}));
vi.mock("./DataFilterSection", () => ({
  default: ({ datasetId }: { datasetId: number }) => <div data-testid="filtro">{datasetId}</div>,
}));
vi.mock("./SubjectFilterEditor", () => ({
  default: ({ subject }: { subject: { name: string } }) => <div data-testid="filtro-da-linha">{subject.name}</div>,
}));
// filtro ligado: a parte do Power BI aparece no fim do painel
vi.mock("../../api/dataFilter", () => ({ getDataFilter: () => Promise.resolve({ enabled: true, fields: [], values: [] }) }));
vi.mock("../../context/ToastContext", () => ({ useToast: () => ({ showToast: mocks.showToast }) }));

function entry(parts: Partial<PanelEntry> = {}): PanelEntry {
  return {
    subject_kind: "user", subject_id: 5, name: "Ana Souza", email: "ana@example.com", picture_url: null,
    permissions: ["relatorio.ver"], effective: ["relatorio.ver"], preset: "ver", origins: [{ kind: "direct", label: "Direto" }], ...parts,
  };
}

function panel(entries: PanelEntry[]): Panel {
  return {
    item: { kind: "report", id: 10, name: "Resultado", subtitle: "Financeiro" },
    entries,
    presets: [
      { key: "ver", label: "Ver", permissions: ["relatorio.ver"] },
      { key: "exportar", label: "Ver e exportar", permissions: ["relatorio.ver", "relatorio.exportar"] },
      { key: "gerenciar", label: "Gerenciar", permissions: ["relatorio.ver"] },
    ],
    permissions: [
      { key: "relatorio.ver", label: "Ver o relatório", description: "" },
      { key: "relatorio.exportar", label: "Exportar por e-mail", description: "" },
    ],
    can_manage: true,
  };
}

async function abrir(entries: PanelEntry[], onChanged = vi.fn()) {
  mocks.getPanel.mockResolvedValue(panel(entries));
  render(<PermissionsPanel kind="report" itemId={10} itemName="Resultado" onClose={() => {}} onChanged={onChanged} />);
  // O campo existe antes de o painel carregar (fica desligado): esperar ele ligar evita testar a tela ainda vazia
  const campo = await screen.findByRole("combobox", { name: "Adicionar pessoas ou grupos" });
  await waitFor(() => expect((campo as HTMLInputElement).disabled).toBe(false));
  return onChanged;
}

function menu(nome: string, item: string) {
  const opcoes = screen.getByRole("group", { name: `Opções de ${nome}` });
  fireEvent.click(within(opcoes).getByRole("button", { name: "Mais opções" }));
  fireEvent.click(within(opcoes).getByRole("button", { name: new RegExp(item) }));
}

beforeEach(() => {
  Object.values(mocks).forEach((fn) => fn.mockReset());
  mocks.putSubject.mockResolvedValue({ permissions: [], preset: null });
  mocks.searchSubjects.mockResolvedValue([]);
});

describe("PermissionsPanel", () => {
  it("lista quem tem acesso com o preset e de onde vem cada acesso", async () => {
    await abrir([
      entry(),
      entry({ subject_kind: "group", subject_id: 7, name: "Diretoria", email: null, permissions: ["relatorio.ver"], effective: ["relatorio.ver"], preset: "ver" }),
    ]);

    expect(screen.getByText("Ana Souza")).toBeTruthy();
    expect(screen.getByText(/ana@example.com · Direto/)).toBeTruthy();
    expect(screen.getByText(/Grupo · Direto/)).toBeTruthy();
    expect(screen.getAllByText("Acesso: Ver")).toHaveLength(2);
    menu("Ana Souza", "Alterar acesso");
    expect((screen.getByLabelText("Acesso de Ana Souza") as HTMLSelectElement).value).toBe("ver");
    expect(screen.queryByRole("option", { name: "Pela coleção" })).toBeNull();
  });

  it("sem ninguem mostra o estado vazio com a acao certa", async () => {
    await abrir([]);

    expect(screen.getByText("Ninguém tem acesso ainda")).toBeTruthy();
    expect(screen.getByText(/Use o campo acima/)).toBeTruthy();
  });

  it("trocar o preset grava na hora, avisa e permite desfazer", async () => {
    const onChanged = await abrir([entry()]);

    menu("Ana Souza", "Alterar acesso");
    fireEvent.change(screen.getByLabelText("Acesso de Ana Souza"), { target: { value: "exportar" } });

    await waitFor(() => expect(mocks.putSubject).toHaveBeenCalledWith("report", 10, "user", 5, { preset: "exportar" }));
    expect(await screen.findByText("Acesso de Ana Souza mudou.")).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Desfazer" }));
    await waitFor(() => expect(mocks.putSubject).toHaveBeenLastCalledWith("report", 10, "user", 5, { permissions: ["relatorio.ver"] }));
  });

  it("remover o acesso manda lista vazia e o desfazer devolve o que havia", async () => {
    await abrir([entry({ permissions: ["relatorio.ver", "relatorio.exportar"], preset: "exportar" })]);

    menu("Ana Souza", "Remover acesso");

    await waitFor(() => expect(mocks.putSubject).toHaveBeenCalledWith("report", 10, "user", 5, { permissions: [] }));
    fireEvent.click(await screen.findByRole("button", { name: "Desfazer" }));
    await waitFor(() => expect(mocks.putSubject).toHaveBeenLastCalledWith("report", 10, "user", 5, { permissions: ["relatorio.ver", "relatorio.exportar"] }));
  });

  it("Personalizar abre os itens e marcar um grava a lista nova", async () => {
    await abrir([entry()]);

    menu("Ana Souza", "Alterar acesso");
    fireEvent.change(screen.getByLabelText("Acesso de Ana Souza"), { target: { value: "__custom" } });
    fireEvent.click(screen.getByLabelText("Exportar por e-mail"));

    await waitFor(() => expect(mocks.putSubject).toHaveBeenCalledWith("report", 10, "user", 5, { permissions: ["relatorio.ver", "relatorio.exportar"] }));
  });

  it("o autocompletar acha pessoas e grupos e adicionar da o preset Ver", async () => {
    mocks.searchSubjects.mockResolvedValue([
      { kind: "group", id: 7, name: "Diretoria", email: null, picture_url: null },
      { kind: "user", id: 8, name: "Beto Lima", email: "beto@example.com", picture_url: null },
    ]);
    await abrir([]);

    fireEvent.change(screen.getByRole("combobox", { name: "Adicionar pessoas ou grupos" }), { target: { value: "be" } });
    fireEvent.click(await screen.findByRole("option", { name: /Beto Lima/ }));

    await waitFor(() => expect(mocks.putSubject).toHaveBeenCalledWith("report", 10, "user", 8, { preset: "ver" }));
    expect(await screen.findByText("Beto Lima agora tem acesso.")).toBeTruthy();
  });

  it("Enter escolhe a opcao destacada e as setas mudam o destaque", async () => {
    mocks.searchSubjects.mockResolvedValue([
      { kind: "user", id: 8, name: "Beto Lima", email: "beto@example.com", picture_url: null },
      { kind: "user", id: 9, name: "Bia Rocha", email: "bia@example.com", picture_url: null },
    ]);
    await abrir([]);
    const campo = screen.getByRole("combobox", { name: "Adicionar pessoas ou grupos" });

    fireEvent.change(campo, { target: { value: "b" } });
    await screen.findByRole("option", { name: /Bia Rocha/ });
    fireEvent.keyDown(campo, { key: "ArrowDown" });
    fireEvent.keyDown(campo, { key: "Enter" });

    await waitFor(() => expect(mocks.putSubject).toHaveBeenCalledWith("report", 10, "user", 9, { preset: "ver" }));
  });

  it("um e-mail sem cadastro vira a opcao Convidar e cria o convite", async () => {
    mocks.inviteByEmail.mockResolvedValue({ status: "pending" });
    await abrir([]);

    fireEvent.change(screen.getByRole("combobox", { name: "Adicionar pessoas ou grupos" }), { target: { value: "nova@example.com" } });
    fireEvent.click(await screen.findByRole("option", { name: /Convidar nova@example.com/ }));

    await waitFor(() => expect(mocks.inviteByEmail).toHaveBeenCalledWith("report", 10, "nova@example.com", "ver"));
    expect(mocks.showToast).toHaveBeenCalledWith(expect.stringMatching(/Convite criado/));
  });

  it("Avisar por e-mail vem desmarcada e, marcada, vai junto do convite", async () => {
    mocks.emailStatus.mockResolvedValue({ configured: true });
    mocks.inviteByEmail.mockResolvedValue({ status: "pending", notified: true });
    await abrir([]);

    expect(screen.queryByRole("checkbox", { name: /Avisar por e-mail/ })).toBeNull();
    fireEvent.change(screen.getByRole("combobox", { name: "Adicionar pessoas ou grupos" }), { target: { value: "nova@example.com" } });
    const caixa = (await screen.findByRole("checkbox", { name: /Avisar por e-mail/ })) as HTMLInputElement;
    expect(caixa.checked).toBe(false);
    fireEvent.click(caixa);
    fireEvent.click(await screen.findByRole("option", { name: /Convidar nova@example.com/ }));

    await waitFor(() => expect(mocks.inviteByEmail).toHaveBeenCalledWith("report", 10, "nova@example.com", "ver", true));
    mocks.emailStatus.mockResolvedValue({ configured: false });
  });

  it("e-mail de quem ja existe nao oferece convite, so a pessoa", async () => {
    mocks.searchSubjects.mockResolvedValue([{ kind: "user", id: 8, name: "Beto Lima", email: "beto@example.com", picture_url: null }]);
    await abrir([]);

    fireEvent.change(screen.getByRole("combobox", { name: "Adicionar pessoas ou grupos" }), { target: { value: "beto@example.com" } });

    expect(await screen.findByRole("option", { name: /Beto Lima/ })).toBeTruthy();
    expect(screen.queryByRole("option", { name: /Convidar/ })).toBeNull();
  });

  it("erro ao gravar aparece como aviso e nao oferece desfazer", async () => {
    mocks.putSubject.mockRejectedValue({ response: { data: { detail: "Voce so pode dar o que tem" } } });
    await abrir([entry()]);

    menu("Ana Souza", "Alterar acesso");
    fireEvent.change(screen.getByLabelText("Acesso de Ana Souza"), { target: { value: "exportar" } });

    await waitFor(() => expect(mocks.showToast).toHaveBeenCalledWith("Voce so pode dar o que tem", "error"));
    expect(screen.queryByRole("button", { name: "Desfazer" })).toBeNull();
  });

  it("erro ao carregar mostra a mensagem em vez de uma tela em branco", async () => {
    mocks.getPanel.mockRejectedValue({ response: { data: { detail: "Voce nao pode mudar os acessos deste relatorio" } } });
    render(<PermissionsPanel kind="report" itemId={10} itemName="Resultado" onClose={() => {}} />);

    expect((await screen.findByRole("alert")).textContent).toMatch(/nao pode mudar os acessos/);
  });

  it("Esc e o fundo fecham o painel", async () => {
    mocks.getPanel.mockResolvedValue(panel([]));
    const onClose = vi.fn();
    render(<PermissionsPanel kind="report" itemId={10} itemName="Resultado" onClose={onClose} />);
    await screen.findByRole("combobox", { name: "Adicionar pessoas ou grupos" });

    await act(async () => {
      fireEvent.keyDown(document, { key: "Escape" });
    });

    expect(onClose).toHaveBeenCalled();
  });

  it("a secao Filtro de dados so aparece para quem pode configurar o modelo", async () => {
    mocks.getPanel.mockResolvedValue(panel([]));
    const { rerender } = render(<PermissionsPanel kind="report" itemId={10} itemName="Resultado" onClose={() => {}} dataFilterDatasetId={null} />);
    await screen.findByText("Ninguém tem acesso ainda");
    expect(screen.queryByTestId("filtro")).toBeNull();

    rerender(<PermissionsPanel kind="report" itemId={10} itemName="Resultado" onClose={() => {}} dataFilterDatasetId={3} />);
    expect((await screen.findByTestId("filtro")).textContent).toContain("3");
  });

  it("o painel de um modelo usa o mesmo contrato", async () => {
    mocks.getPanel.mockResolvedValue({ ...panel([]), item: { kind: "dataset", id: 3, name: "Modelo 1", subtitle: null } });
    render(<PermissionsPanel kind="dataset" itemId={3} itemName="Modelo 1" onClose={() => {}} />);

    await screen.findByRole("combobox", { name: "Adicionar pessoas ou grupos" });
    expect(mocks.getPanel).toHaveBeenCalledWith("dataset", 3);
    expect(screen.getByRole("dialog").getAttribute("aria-label")).toMatch(/do modelo Modelo 1/);
  });
});


describe("PermissionsPanel de uma conta do Power BI", () => {
  it("nao oferece convite por e-mail e usa o nome da conta no dialogo", async () => {
    mocks.getPanel.mockResolvedValue({ ...panel([]), item: { kind: "connection", id: 4, name: "Conta A", subtitle: null } });
    render(<PermissionsPanel kind="connection" itemId={4} itemName="Conta A" onClose={() => {}} />);
    const campo = await screen.findByRole("combobox", { name: "Adicionar pessoas ou grupos" });
    await waitFor(() => expect((campo as HTMLInputElement).disabled).toBe(false));

    fireEvent.change(campo, { target: { value: "nova@example.com" } });
    await waitFor(() => expect(mocks.searchSubjects).toHaveBeenCalled());

    expect(screen.queryByRole("option", { name: /Convidar/ })).toBeNull();
    expect(screen.getByRole("dialog").getAttribute("aria-label")).toMatch(/da conta Conta A/);
    expect(mocks.getPanel).toHaveBeenCalledWith("connection", 4);
  });
});

describe("PermissionsPanel: opções de cada linha", () => {
  it("Filtro de dados só existe com modelo configurável e abre o do grupo ou pessoa", async () => {
    mocks.getPanel.mockResolvedValue(panel([entry()]));
    const { rerender } = render(<PermissionsPanel kind="report" itemId={10} itemName="Resultado" onClose={() => {}} />);
    await screen.findByText("Ana Souza");
    fireEvent.click(screen.getByRole("button", { name: "Mais opções" }));
    expect(screen.queryByRole("button", { name: /Filtro de dados/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Mais opções" }));

    rerender(<PermissionsPanel kind="report" itemId={10} itemName="Resultado" onClose={() => {}} dataFilterDatasetId={3} />);
    menu("Ana Souza", "Filtro de dados");

    expect(screen.getByTestId("filtro-da-linha").textContent).toBe("Ana Souza");
  });
});
