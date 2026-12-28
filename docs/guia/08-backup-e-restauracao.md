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

> **Guarde a `ENCRYPTION_KEY`.** **[do código]** Ela cifra, no banco, o client secret do Service Principal, o secret do login com Google, as chaves de IA e a senha do SMTP. Restaurar o banco com outra chave deixa esses valores ilegíveis, e será preciso cadastrá-los de novo (o sistema não avisa com clareza: o erro aparece depois, no Power BI ou no Google). Guarde a chave em um lugar separado do backup do banco.
>
> **A `JWT_SECRET` assina as sessões.** **[do código]** Se ela se perder ou mudar, todas as pessoas são deslogadas e precisam entrar de novo; nenhum dado se perde. Por isso a restauração deve devolver também o `.env` (e as chaves geradas em `/app/data`), não só o banco.

## Cópia automática antes de atualizar

**[do código]** A cada atualização pelo botão, o sistema copia o banco (e o `.env`, se a pasta do projeto estiver montada) para `/app/data/backups/`. Ficam as **5 cópias mais novas**; se a cópia falhar, a atualização nem começa. Ela não substitui um backup regular: fica no mesmo volume e não guarda uploads nem as chaves geradas.

## Backup manual (recomendado em rotina)

Com o sistema rodando, na pasta do projeto **[não validado]**:

```bash
umask 077                       # tudo o que for criado abaixo fica só para o seu usuário
mkdir -p backup && chmod 700 backup
# 1. Banco de dados: cópia consistente feita pelo SQLite, com o sistema em uso
docker compose exec backend python -c "import sqlite3; s=sqlite3.connect('/app/data/bihoster.db'); d=sqlite3.connect('/app/data/manual.db'); s.backup(d); d.close(); s.close()"
docker compose cp backend:/app/data/manual.db ./backup/bihoster-$(date +%F).db
docker compose exec backend rm /app/data/manual.db

# 2. Chaves geradas automaticamente (se existirem) e uploads
docker compose cp backend:/app/data/.encryption_key ./backup/
docker compose cp backend:/app/data/.jwt_secret ./backup/
rm -rf ./backup/uploads         # evita o aninhamento backup/uploads/uploads na segunda execução
mkdir -p ./backup/uploads
docker compose cp backend:/app/static/uploads/. ./backup/uploads/

# 3. Configuração
cp .env ./backup/.env
```

Cuidados:

- A pasta `backup/` contém segredos (chaves e `.env`). O `umask 077` e o `chmod 700` do início já restringem o acesso; envie a cópia para um local fora do servidor, de preferência cifrada.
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

# Configuração: devolva também o .env (JWT_SECRET, ENCRYPTION_KEY, APP_VERSION etc.)
cp ./backup/.env ./.env

docker compose up -d backend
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
