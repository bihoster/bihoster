import { useEffect, useState } from "react";
import * as emailApi from "../api/emailSettings";
import { useAccess } from "../context/AccessContext";

/** Diz se o envio de um relatorio por e-mail esta disponivel pra esta pessoa. So com a permissao de exportar por e-mail
 * no relatorio (que so os niveis "Ver e exportar" para cima ligam) e so quando o servidor de e-mail ja foi configurado.
 * Quem nao exporta nenhum relatorio nem chega a consultar o servidor. Em caso de falha na consulta, o envio
 * simplesmente nao aparece. */
export function useCanSendByEmail(): (reportId: number) => boolean {
  const access = useAccess();
  const [configured, setConfigured] = useState(false);
  const mayExport = access.canInAnyReport("relatorio.exportar");

  useEffect(() => {
    if (!mayExport) return;
    let cancelled = false;
    emailApi
      .getEmailStatus()
      .then((status) => {
        if (!cancelled) setConfigured(status.configured);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [mayExport]);

  return (reportId) => configured && access.canInReport("relatorio.exportar", reportId);
}
