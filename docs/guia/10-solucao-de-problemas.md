# 10. Solução de problemas e FAQ

> **⚠️ Não validado em um tenant real.** As entradas marcadas **[do README]** ou **[do código]** vêm da documentação e do código do BIHoster; as marcadas **[não validado]** são prováveis, mas não foram reproduzidas. Se você resolver algo que não está aqui, avise para entrar neste guia.

## Primeiro: onde olhar

```bash
docker compose ps                     # os containers estão "healthy"?
docker compose logs --tail=200 backend
docker compose logs --tail=100 frontend
```

O backend responde em `/health` **[do código]** (o compose usa isso no healthcheck). Veja também a versão instalada em **Administração → Atualizações** e o log de cada atualização em `update_logs/` no volume de dados **[do README]**.

## Instalação e acesso

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| `http://localhost:5173` não abre | Container parado, ou porta 5173 ocupada | `docker compose ps`; veja os logs; troque a porta em `ports:` do frontend |
| Frontend sobe, mas o login dá erro de rede | Backend não ficou saudável | `docker compose logs backend` |
| Acesso por outro endereço (domínio/IP) falha com erro de CORS | `CORS_ORIGINS` está fixo em `http://localhost:5173` no compose **[do código]** | Ajuste `CORS_ORIGINS` para o endereço real (por exemplo num `docker-compose.override.yml`) **[não validado]** |
| Loop de redirecionamento (301) após ligar "Forçar HTTPS" | Proxy termina o TLS e o backend não sabe disso **[do README]** | `TRUST_PROXY_HEADERS=true` no `.env`, só se há proxy na frente; recrie o backend |
| Caí no login depois de muito tempo | Limite de sessão (`SESSION_MAX_HOURS`, padrão 168 h) **[do README]** | Entre de novo; ajuste no `.env` se precisar |
| Não sei quem é o administrador | A primeira pessoa cadastrada vira administradora **[do README]** | Peça a ela para promover outra pessoa em Gerenciar usuários |
| Esqueci a senha | — | Use o link de nova senha (menu da pessoa em Gerenciar usuários), que exige e-mail configurado **[do README]** |
| Usuário vê tela "fora do horário" | Horário de acesso do grupo **[do README]** | Peça mais tempo na própria tela, ou ajuste o horário do grupo |
| Usuário não vê um relatório | Falta permissão na coleção | Confira Por membro / Por grupo em Gerenciar usuários |

## Power BI

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Relatório não carrega, erro de autenticação | Secret vencido ou errado; Client/Tenant ID trocados | [Capítulo 4](04-service-principal.md#erros-comuns); renove o secret |
| 401/403 ao sincronizar ou embutir | Service Principal sem acesso ao workspace ou não liberado no locatário | Capítulo 4, etapas 3 e 4 |
| "Relatório não tem conta Power BI configurada" **[do código]** | Relatório sem conta associada | Edite o relatório e escolha a conta |
| Funcionava e parou de repente | Secret expirou; capacidade pausada | Confira a validade do secret e a capacidade **[não validado]** |
| Catálogo desatualizado | Sincronização manual ou intervalo longo | Use o botão de sincronizar na conta |

## Atualização

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Botão "Atualizar agora" não existe ou está desligado | `ENABLE_AUTO_UPDATE` e `COMPOSE_FILE` não definidos **[do README]** | Siga a seção Atualizações do README |
| Aviso de que não encontra o `docker-compose.yml` em `/deploy` | Quem usava a atualização automática e fez `git pull` sem acrescentar `COMPOSE_FILE` **[do README]** | Acrescente a linha `COMPOSE_FILE` ao `.env` e rode `docker compose up -d` |
| Depois de atualizar pelo botão, `docker compose up -d` volta a versão antiga | O botão não reescreve o `.env`; `APP_VERSION` ficou velho **[do README]** | Ajuste `APP_VERSION` antes de rodar à mão |
| Instalação na versão 1.63.3 ou anterior não encontra atualização | O repositório e as imagens mudaram para a organização `bihoster` na 1.64.0 **[do changelog]** | Atualização manual única descrita na seção 1.64.0 do changelog |
| Atualização nem começou | A cópia do banco falhou, e por isso ela é cancelada **[do README]** | Veja espaço em disco e os logs; o banco não foi tocado |

## E-mail

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| E-mail de teste não chega | SMTP incorreto, porta/criptografia erradas, ou spam | Confira em Administração → E-mail e mande o teste; veja `docker compose logs backend` **[não validado]** |
| Convite sem link correto | Endereço do site não configurado **[do README]** | Preencha o endereço do site em Administração |
| Assinatura pausada | O sistema pausa assinaturas em certas falhas **[do README]** (há e-mail "assinatura pausada") | Veja o motivo no aviso e corrija o relatório/destino antes de reativar |

## FAQ

**Perdi a `ENCRYPTION_KEY`. E agora?** Os secrets cifrados (Power BI, Google, IA e senha do SMTP) ficam ilegíveis **[do código]**. Cadastre-os de novo. Veja o [capítulo 8](08-backup-e-restauracao.md).

**Atualizar apaga meus dados?** Não. O banco, os uploads e as chaves geradas ficam em volumes Docker separados da imagem **[do README]**.

**Preciso de licença do Power BI para quem vê os relatórios?** Não, mas o workspace precisa de capacidade **[não validado: confirme com a sua licença]**.

**Posso voltar a uma versão anterior?** Fixe `APP_VERSION` no `.env` e rode `docker compose up -d`. Restaure o backup do banco se a versão nova já migrou o banco **[não validado]**.

**O que é Service Principal?** Uma identidade de aplicativo no Azure AD que o portal usa para falar com o Power BI.

## Ao pedir ajuda, informe

Versão (Administração → Atualizações), saída de `docker compose ps`, as últimas linhas de `docker compose logs backend` (sem segredos), e o que você fez antes do problema.
