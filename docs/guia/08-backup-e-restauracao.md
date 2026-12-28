# 8. Backup e restauração

> **⚠️ Não validado em ambiente real.** Os caminhos e a cópia automática vêm do código do BIHoster (**[do código]**). Os comandos de backup manual abaixo **[não validados]** foram escritos para o `docker-compose.yml` padrão e devem ser testados em uma instalação de teste antes de você depender deles.

## O que precisa estar no backup

Tudo mora em dois volumes Docker nomeados (`docker-compose.yml`), mais o `.env`:

| O quê | Onde | Observação |
|---|---|---|
| Banco SQLite | `/app/data/bihoster.db` (volume `backend_data`) | Usuários, relatórios, permissões, configurações |
| Chaves geradas no primeiro boot | `/app/data/.jwt_secret` e `/app/data/.encryption_key` (mesmo volume) | **[do código]** Só existem se você não definiu `JWT_SECRET`/`ENCRYPTION_KEY` no `.env` |
| Uploads (logos, miniaturas etc.) | `/app/static/uploads` (volume `backend_uploads`) | A cópia automática **não** inclui esta pasta |
| `.env` | Pasta do projeto | Contém as suas chaves, se definiu |

> **Guarde a `ENCRYPTION_KEY`.** Ela cifra o secret do Service Principal, o login com Google e as chaves de IA. Restaurar o banco sem a mesma chave deixa esses dados ilegíveis, e será preciso cadastrá-los de novo. Guarde a chave em um lugar separado do backup do banco.

## Cópia automática antes de atualizar

**[do código]** A cada atualização pelo botão, o sistema copia o banco (e o `.env`, se a pasta do projeto estiver montada) para `/app/data/backups/`. Ficam as **5 cópias mais novas**; se a cópia falhar, a atualização nem começa. Ela não substitui um backup regular: fica no mesmo volume e não guarda uploads nem as chaves geradas.

## Backup manual (recomendado em rotina)

Com o sistema rodando, na pasta do projeto **[não validado]**:

```bash
mkdir -p backup
# 1. Banco de dados: cópia consistente feita pelo SQLite, com o sistema em uso
docker compose exec backend python -c "import sqlite3; s=sqlite3.connect('/app/data/bihoster.db'); d=sqlite3.connect('/app/data/manual.db'); s.backup(d); d.close(); s.close()"
docker compose cp backend:/app/data/manual.db ./backup/bihoster-$(date +%F).db
docker compose exec backend rm /app/data/manual.db

# 2. Chaves geradas automaticamente (se existirem) e uploads
docker compose cp backend:/app/data/.encryption_key ./backup/
docker compose cp backend:/app/data/.jwt_secret ./backup/
docker compose cp backend:/app/static/uploads ./backup/uploads

# 3. Configuração
cp .env ./backup/.env
```

Cuidados:

- A pasta `backup/` contém segredos. Restrinja o acesso (`chmod 700 backup`) e envie para um local fora do servidor.
- Não copie o arquivo `bihoster.db` direto do volume com o sistema ligado: use a cópia do SQLite acima.
- Para agendar, ponha os comandos em um script e chame pelo `cron`. Teste o script uma vez à mão.

## Restaurar

Do backup de uma **atualização automática** (só o banco), os comandos já estão no [README principal](../../README.md#atualizações). Para um backup manual completo **[não validado]**:

```bash
docker compose stop backend

# Banco
docker compose cp ./backup/bihoster-AAAA-MM-DD.db backend:/app/data/bihoster.db

# Chaves geradas (só se você não usa JWT_SECRET/ENCRYPTION_KEY no .env)
docker compose cp ./backup/.encryption_key backend:/app/data/.encryption_key
docker compose cp ./backup/.jwt_secret backend:/app/data/.jwt_secret

# Uploads
docker compose cp ./backup/uploads/. backend:/app/static/uploads/

docker compose start backend
```

Depois: entre no portal, abra um relatório e confira em **Administração → Geral** que a conta do Power BI continua configurada. Se algo cifrado aparecer vazio ou der erro, a `ENCRYPTION_KEY` não é a mesma do backup.

> `docker compose cp` para um container parado pode ser recusado conforme a versão do Compose; se acontecer, rode `docker compose start backend` antes de copiar e reinicie depois **[não validado]**.

## Migrar para outro servidor

1. Faça o backup manual completo acima.
2. No servidor novo, clone o repositório, copie o `.env` e rode `docker compose up -d`; depois `docker compose stop backend`.
3. Restaure como na seção anterior e suba de novo.
4. Use a **mesma versão** (`APP_VERSION`) do servidor antigo; atualize depois.

## Teste de restauração

Uma vez por trimestre, restaure o backup em uma máquina de teste e confira que o login e um relatório funcionam. Um backup nunca restaurado é só uma esperança.
