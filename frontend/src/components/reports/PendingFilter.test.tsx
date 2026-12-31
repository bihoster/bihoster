import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PendingFilter from "./PendingFilter";

const check = vi.fn();
vi.mock("../../api/dataFilter", () => ({ checkDataFilter: (id: number) => check(id) }));

describe("PendingFilter", () => {
  beforeEach(() => check.mockReset());

  it("diz que todos veem tudo e avisa quando a função ainda não apareceu", async () => {
    check.mockResolvedValue({ active: false });
    const onChecked = vi.fn();
    render(<PendingFilter datasetId={3} onChecked={onChecked} />);
    expect(screen.getByText("Filtro ainda não está valendo: todos veem tudo.")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Já publiquei: conferir" }));

    expect(await screen.findByText("A função ainda não apareceu no Power BI.")).toBeTruthy();
    await waitFor(() => expect(onChecked).toHaveBeenCalledWith({ active: false }));
    expect(check).toHaveBeenCalledWith(3);
  });
});
