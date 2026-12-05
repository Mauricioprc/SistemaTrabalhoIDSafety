# Sistema de Trabalho — ID Safety

Painel interno de apoio a vendas/cobrança (Flask + SQLAlchemy + SQLite).

## Variáveis de ambiente

| Variável | Obrigatória | Descrição |
|---|---|---|
| `SECRET_KEY` | Sim (fora de dev) | Chave de sessão do Flask. Gere com `python -c "import secrets; print(secrets.token_hex(32))"`. Em dev (`FLASK_DEBUG=1`) é opcional — cai para uma chave aleatória gerada a cada restart. |
| `FLASK_DEBUG` | Não (default `False`) | `1`/`true` liga o modo debug (reload automático, traceback interativo). **Nunca `1` em produção** — expõe execução de código arbitrário via o debugger do Werkzeug. |
| `AUTH_USER` / `AUTH_PASSWORD` | Na migração | O comando `flask --app run.py auth migrar-usuarios` pode ler o login administrador legado destas variáveis. |
| `AUTH_COMERCIAL_USER` / `AUTH_COMERCIAL_PASSWORD` | Na migração | Segundo login (mesmos poderes do primeiro). O comando solicita os valores ausentes interativamente. |
| `PORT` | Não (default `5000`) | Porta do servidor de desenvolvimento (`run.py`). Ignorada em produção via WSGI. |

## Rodando em desenvolvimento

Copie `.env.example` para `.env` e configure `SECRET_KEY`. Para desenvolvimento
via HTTP local, defina `FLASK_DEBUG=1`. Em seguida, execute:

```bash
python -m pip install -r requirements-test.txt
flask --app run.py db upgrade
flask --app run.py auth migrar-usuarios
python run.py
```

O comando de migração cria os dois usuários com hashes no banco e pode reutilizar
a credencial legada. Use as variáveis de ambiente ou os prompts ocultos para as
senhas. Depois de confirmar os dois logins, remova as variáveis de credenciais
do ambiente. Sessões da versão anterior precisam de novo login.

## Rodando em produção

Nunca defina `FLASK_DEBUG`. Defina `SECRET_KEY`, use HTTPS e execute as migrações de banco e usuários antes do primeiro acesso. Sirva com um WSGI de produção — não use `run.py`/`app.run()` diretamente (é o servidor de desenvolvimento do Werkzeug, não é feito pra carga real).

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
export SECRET_KEY=...
gunicorn "app:create_app()"
```

## Testes

```bash
python -m pip install -r requirements-test.txt
python -m pytest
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

## Usuários, permissões e auditoria

- Todo usuário ativo tem os mesmos poderes (ver, operar, importar, excluir, backup, auditoria). Não há papéis.
  A decisão fica em um único lugar: `app/permissoes.py`.
- Cada ação fica em `registro_acao` (tela **Auditoria**): quem, quando, o quê, antes/depois. O registro é somente
  de acréscimo (bloqueado no ORM e por triggers do SQLite). Senhas, e-mails e telefones nunca são gravados.
  Exclusões de tarefas e propostas podem ser restauradas pela própria tela.
- Só são auditadas alterações feitas dentro do sistema (requisição autenticada); comandos de terminal (`flask ...`)
  e acesso direto ao arquivo do banco não passam por essa trava.
- Política de senha: mínimo de 12 caracteres, com letras e números, sem o nome do usuário e fora de listas de senhas comuns.

Comandos (use `flask --app run.py`):

```
flask auth usuarios criar NOME        # pede a senha duas vezes
flask auth usuarios redefinir NOME
flask auth usuarios ativar NOME [--desativar]
flask auth usuarios listar
flask auth migrar-usuarios            # uma única vez, a partir de AUTH_USER/AUTH_PASSWORD e AUTH_COMERCIAL_*
flask segmentos carregar-dicionario   # dicionário inicial marca/grupo -> segmento (idempotente)
```

Migração de uma instalação existente (faça **antes** uma cópia do `.db`):

1. `flask --app run.py db upgrade` — cria `registro_acao` e `segmento_regra` e remove `usuario.papel`.
2. Se ainda não houver usuários: `flask --app run.py auth migrar-usuarios` (ou `auth usuarios criar`, duas vezes).
3. `flask --app run.py segmentos carregar-dicionario`, depois revise as propostas em Importação > Segmentos.
4. Depois de confirmar o login, remova `AUTH_USER`/`AUTH_PASSWORD` do ambiente.

O backup (`Backup` no menu) agora é um POST com confirmação e fica registrado na auditoria.
