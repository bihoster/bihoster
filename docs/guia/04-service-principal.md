# 4. Service Principal do Azure AD

> **⚠️ Não validado em um tenant real.** Este capítulo foi escrito a partir do código do BIHoster e da documentação pública da Microsoft, sem testar o passo a passo em um tenant do Azure/Power BI. Os nomes de menus do Azure e do Power BI mudam com o tempo. Os trechos marcados com **[não validado]** precisam de conferência por quem já configurou. O que vem do código do BIHoster está indicado como **[do código]**.

O BIHoster mostra os relatórios do Power BI no modelo "app owns the data": o portal entra no Power BI com uma identidade própria, o **Service Principal** (um "usuário de aplicativo" do Azure AD, hoje chamado Microsoft Entra ID). Quem vê o relatório não precisa de conta nem de licença do Power BI.

Você vai precisar de três valores: **Tenant ID**, **Client ID** e **Client Secret**. O BIHoster guarda o secret cifrado e nunca o mostra de volta **[do código]**.

## Antes de começar

- Uma conta com permissão para criar registros de aplicativo no Entra ID, e um administrador do Power BI (ou do Fabric) para a etapa 3.
- Os relatórios precisam estar em um **workspace com capacidade** (Power BI Premium, Embedded A/EM/P ou Fabric). Relatórios em workspace compartilhado/Pro sem capacidade normalmente não podem ser embutidos assim **[não validado]**.

## 1. Registrar o aplicativo no Entra ID

1. No portal do Azure, abra **Microsoft Entra ID → Registros de aplicativo → Novo registro**.
2. Dê um nome (por exemplo, `BIHoster`), deixe "somente este diretório" e salve.
3. Na página do app, anote o **ID do aplicativo (cliente)** = *Client ID* e o **ID do diretório (locatário)** = *Tenant ID*.
4. Não é necessário adicionar permissões de API do Power BI para esse modelo; o acesso é dado pelo workspace (etapa 4) **[não validado]**.

## 2. Criar o client secret

1. Em **Certificados e segredos → Novo segredo do cliente**, escolha a validade.
2. Copie o **Valor** na hora (não o "ID do segredo"). Ele não aparece de novo.
3. **Anote a data de expiração.** Quando o secret vencer, o portal para de carregar relatórios (veja "Renovar o secret").

## 3. Liberar Service Principals no Power BI

No **Portal de administração do Power BI/Fabric → Configurações do locatário**, ligue **"Permitir que entidades de serviço usem as APIs do Power BI"** (o nome pode variar). Prefira limitar a um **grupo de segurança** do Entra ID que contenha só o Service Principal **[não validado]**.

> Para o Service Principal entrar em um grupo de segurança, adicione-o como membro do grupo pelo Entra ID (o aplicativo aparece em "Aplicativos empresariais").

A mudança pode levar alguns minutos para valer.

## 4. Dar acesso ao workspace

Para **cada workspace** com relatórios que o BIHoster vai exibir: no Power BI, **Workspace → Gerenciar acesso → Adicionar pessoas ou grupos**, procure pelo nome do aplicativo e dê a função **Membro** (ou **Administrador**). Visualizador costuma não bastar para gerar o embed **[não validado]**.

## 5. Cadastrar no BIHoster

1. Entre como administrador e abra **Administração → Geral**.
2. Na conta do Power BI, informe um nome, o **Tenant ID**, o **Client ID** e o **Client Secret**, e salve. **[do código]** É possível ter mais de uma conta; cada relatório aponta para a sua.
3. Sincronize o catálogo (botão de sincronização da conta) e publique um relatório para testar.
4. Se quiser, ajuste a sincronização automática do catálogo (de quantas em quantas horas) **[do código]**.

## Renovar o secret

1. Crie um segredo novo no Entra ID (o antigo continua valendo até vencer).
2. Em **Administração → Geral**, edite a conta e cole o novo valor.
3. Teste um relatório e só depois apague o segredo antigo.

Dica: ponha um lembrete no calendário alguns dias antes do vencimento.

## Erros comuns

| O que aparece | Causa provável | O que fazer |
|---|---|---|
| Erro de autenticação ao carregar (AADSTS7000215, "invalid client secret") | Secret errado, copiado como "ID do segredo" ou vencido | Gere outro e atualize a conta |
| AADSTS700016 / "application not found" | Client ID ou Tenant ID trocado | Confira os dois no Entra ID |
| 401 ou 403 ao listar workspaces ou gerar embed | Etapa 3 ou 4 faltando; mudança ainda propagando | Confira a configuração do locatário, o grupo e a função no workspace; espere alguns minutos |
| Workspace ou relatório não aparece no catálogo | Service Principal não é membro do workspace | Refaça a etapa 4 e sincronize |
| Relatório abre em branco / erro de capacidade | Workspace sem capacidade, ou capacidade pausada | Confira a capacidade no Power BI/Fabric **[não validado]** |
| "Relatório não tem conta Power BI configurada" **[do código]** | O relatório está sem conta associada | Edite o relatório e escolha uma conta |

Mais casos em [Solução de problemas](10-solucao-de-problemas.md).

## Referências

- Documentação da Microsoft: "Embed Power BI content with service principal and an application secret".
