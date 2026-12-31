import { useState } from "react";
import { extractErrorMessage } from "../../api/client";
import * as filterApi from "../../api/dataFilter";
import type { DataFilter } from "../../api/dataFilter";

/** Aviso de que o filtro está salvo mas ainda não vale, com o botão de conferir se a função já foi publicada. */
export default function PendingFilter({ datasetId, onChecked }: { datasetId: number; onChecked: (next: DataFilter) => void }) {
  const [checking, setChecking] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  async function check() {
    setChecking(true);
    setMessage(null);
    try {
      const next = await filterApi.checkDataFilter(datasetId);
      if (next.active === false) setMessage("A função ainda não apareceu no Power BI.");
      onChecked(next);
    } catch (err) {
      setMessage(extractErrorMessage(err) || "Não foi possível consultar o Power BI.");
    } finally {
      setChecking(false);
    }
  }

  return (
    <div className="df-pending" role="alert">
      <strong>Filtro ainda não está valendo: todos veem tudo.</strong>
      <span className="df-hint">Ele passa a valer quando a função for publicada no Power BI.</span>
      <button type="button" className="btn btn-secondary btn-sm df-start" disabled={checking} onClick={() => void check()}>
        {checking ? "Conferindo..." : "Já publiquei: conferir"}
      </button>
      {message && <span className="df-hint">{message}</span>}
    </div>
  );
}
