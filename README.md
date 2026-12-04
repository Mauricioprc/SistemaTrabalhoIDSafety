# Sistema de Trabalho — ID Safety

Painel interno de apoio a vendas/cobrança (Flask + SQLAlchemy + SQLite).

## Variáveis de ambiente

| Variável | Obrigatória | Descrição |
|---|---|---|
| `SECRET_KEY` | Sim (fora de dev) | Chave de sessão do Flask. Gere com `python -c "import secrets; print(secrets.token_hex(32))"`. Em dev (`FLASK_DEBUG=1`) é opcional — cai para uma chave aleatória gerada a cada restart. |
| `FLASK_DEBUG` | Não (default `False`) | `1`/`true` liga o modo debug (reload automático, traceback interativo). **Nunca `1` em produção** — expõe execução de código arbitrário via o debugger do Werkzeug. |
| `AUTH_USER` / `AUTH_PASSWORD` | Sim | Credencial única exigida na tela de login (`/login`) que protege todas as rotas. |
| `AUTH_COMERCIAL_USER` / `AUTH_COMERCIAL_PASSWORD` | Não | Par opcional para um segundo login. Use um usuário diferente de `AUTH_USER`. O login comercial acessa as telas existentes. A importação de pedidos de venda usa a credencial administradora `AUTH_USER`. |
| `PORT` | Não (default `5000`) | Porta do servidor de desenvolvimento (`run.py`). Ignorada em produção via WSGI. |

## Rodando em desenvolvimento

Copie `.env.example` para `.env` e preencha (`AUTH_USER`/`AUTH_PASSWORD` pelo
menos — `SECRET_KEY` pode ficar em branco em dev, o app gera uma sozinha e
avisa no console). O `.env` é carregado automaticamente pelo `python-dotenv`
e **nunca é commitado** (está no `.gitignore`).

```powershell
py run.py
```

```bash
python run.py
```

Se preferir não usar `.env`, dá pra setar as variáveis direto no terminal
(o `.env`, se existir, nunca sobrescreve o que já estiver no ambiente):

```powershell
$env:FLASK_DEBUG = "1"
$env:AUTH_USER = "admin"
$env:AUTH_PASSWORD = "troque-isso"
py run.py
```

## Rodando em produção

Nunca defina `FLASK_DEBUG`. Defina `SECRET_KEY`, `AUTH_USER` e `AUTH_PASSWORD` de verdade. Sirva com um WSGI de produção — não use `run.py`/`app.run()` diretamente (é o servidor de desenvolvimento do Werkzeug, não é feito pra carga real).

### PythonAnywhere

1. No painel **Web**, configure o WSGI file gerado pelo PythonAnywhere pra importar o app deste projeto:

   ```python
   import sys
   path = '/home/SEU_USUARIO/SistemaTrabalhoIDSafety'
   if path not in sys.path:
       sys.path.insert(0, path)

   from app import create_app
   application = create_app()
   ```

2. Na aba **Web → Environment variables** (ou via um `.env` carregado antes do import, se sua conta não tiver essa aba), defina `SECRET_KEY`, `AUTH_USER`, `AUTH_PASSWORD`. **Não defina `FLASK_DEBUG`.**
3. Recarregue o app (botão **Reload**) depois de qualquer mudança de variável de ambiente ou de código.

### WSGI genérico (gunicorn, uWSGI, etc.)

O padrão de application factory já expõe o que esses servidores esperam:

```bash
export SECRET_KEY=... AUTH_USER=... AUTH_PASSWORD=...
gunicorn "app:create_app()"
```

## Testes

```bash
pytest
```

Roda sempre contra um banco SQLite em memória — nunca contra `raizen_gestao.db`.

## Migrations

```bash
export FLASK_APP=run.py
flask db upgrade      # aplica migrations pendentes
flask db migrate -m "descrição"   # gera uma nova migration a partir de mudanças nos models
```

## PDFs de pedidos

Os PDFs ficam em `instance/pedidos_pdfs` e são servidos pelo Flask após o login.
Mantenha `instance` fora dos diretórios públicos do servidor web.

Para atualizar uma instalação que já tem PDFs:

1. Pause a aplicação e faça uma cópia de segurança da pasta `static/pedidos_pdfs`
   fora do diretório público **antes** de atualizar o checkout. A atualização
   remove do Git os PDFs que estavam versionados.
2. Atualize o código e rode `flask --app run.py mover-pdfs-pedidos` para
   transferir os arquivos legados ainda presentes na pasta estática. Recupere
   os arquivos removidos na atualização a partir do backup, mantendo os
   nomes originais, na pasta `instance/pedidos_pdfs`. Se houver uma colisão
   de nomes com conteúdo diferente, confira as cópias antes de substituir.
3. Confira que a pasta estática ficou vazia e que nenhuma configuração do
   servidor publica `instance`. Reinicie a aplicação e abra um PDF existente
   pela tela da unidade.

Arquivos removidos do checkout ainda podem existir no histórico do Git.


## Importação de pedidos de venda

Na tela **Importação de Dados**, entre com o login administrador e informe as
datas de início e fim do intervalo completo selecionado no exportador. Anexe o
CSV de pedidos aprovados. O relatório do lote informa erros por linha, diferenças
entre o cabeçalho e os itens com IPI e pedidos previamente conhecidos que ficaram
ausentes no intervalo. O reenvio de um CSV já publicado abre o lote original.
