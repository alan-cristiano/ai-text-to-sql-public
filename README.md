# Text-to-SQL: assistente de análise de dados com IA

Aplicação full stack em que o usuário faz perguntas em português sobre um banco de dados de vendas e recebe a query SQL gerada, o resultado em tabela, um gráfico e uma explicação em linguagem natural.

Projeto de estudo para praticar a integração de LLMs em aplicações full stack, com uma abordagem enxuta: cada conceito é aplicado na versão mínima para exercitar o conceito. **Por ser um projeto de estudos, esse não deve ser utilizado em produção**

Os dados utilizados no projeto são **fictícios**, criados apenas para visualização das funcionalidades da aplicação.

## Destaques

- **Tool use**: o LLM chama a tool `run_query` para rodar o SQL que gerou
- **Loop agêntico controlado**: o LLM corrige a própria query a partir do erro, com limite de 3 tentativas
- **Saída estruturada**: a especificação do gráfico vem em JSON schema e é renderizada com Recharts
- **Streaming**: a explicação aparece token a token (SSE) na UI
- **Segurança**: usuário de banco de dados somente leitura, validação de `SELECT` com sqlglot, `statement_timeout` e `LIMIT` automático
- **Controle de custos**: registro de tokens e custo por resposta, com limite por sessão
- **Observabilidade e evals**: traces e prompts versionados no Langfuse; 10 perguntas com resultado esperado
- **Servidor MCP**: expõe o schema e a execução segura de SQL para qualquer agente (Claude Code, MCP Inspector, etc.)

## Como funciona

```
Pergunta ─► FastAPI ─► Gemini gera SQL (tool run_query)
                          │
        valida (só SELECT) e roda como readonly_user
                          │  erro? devolve ao Gemini (máx. 3 tentativas)
                          ▼
        Gemini explica (streaming) e especifica o gráfico (JSON)
                          │
        registra custo + trace no Langfuse ─► Next.js: SQL, tabela, gráfico, explicação
```

## Stack

| Camada           | Tecnologia                                  |
| ---------------- | ------------------------------------------- |
| Frontend         | Next.js, TypeScript, Tailwind CSS, Recharts |
| Backend          | Python, FastAPI                             |
| Banco de dados   | PostgreSQL 18 (Docker)                      |
| LLM              | Google Gemini, SDK `google-genai`           |
| Validação de SQL | sqlglot                                     |
| Observabilidade  | Langfuse Cloud                              |
| MCP              | SDK MCP oficial para Python                 |

O acesso ao LLM fica isolado em `backend/app/llm.py`, o que facilita trocar de provedor.

## Como rodar

**Pré-requisitos:** Docker, Python 3.12+ com uv, Node.js 20+ com pnpm, `make` e uma API key do Google Gemini (serviço pago).

> **Atenção: Essa aplicação utiliza uma api key do Google Gemini - um serviço pago do Google.**

```bash
make setup      # instala dependências e cria .env, .env.test e frontend/.env.local
# preencha no .env: senhas do banco (e nas URLs) e GEMINI_API_KEY
make db-up      # sobe o Postgres
make db-reset   # cria os bancos de dev e de teste com papéis, schema e seed
make dev        # backend em :8000 e frontend em :3000
```

Abra `http://localhost:3000` e pergunte, por exemplo, "Quais estados têm mais clientes?".

## Comandos

| Comando             | O que faz                                                                                    |
| ------------------- | -------------------------------------------------------------------------------------------- |
| `make verify`       | Lint, typecheck, testes unitários e de integração (não chama Gemini nem Langfuse)            |
| `make evals`        | Roda as 10 perguntas do dataset 3 vezes cada contra o Gemini real e imprime a taxa de acerto |
| `make prompts-push` | Publica os prompts locais no Langfuse                                                        |
| `make mcp`          | Servidor MCP em stdio                                                                        |

Langfuse é opcional: com `LANGFUSE_ENABLED=true` e as chaves no `.env`, cada pergunta gera um trace e os prompts passam a ser lidos do Langfuse (com fallback local).

## Servidor MCP

Expõe duas tools sobre o banco de vendas: `get_schema` e `run_query(sql)` (só `SELECT`, até 200 linhas, timeout de 5 s, via `readonly_user`).

```bash
# MCP Inspector
pnpm dlx @modelcontextprotocol/inspector make mcp

# Claude Code
claude mcp add text-to-sql -- uv --directory "$(pwd)/backend" run --env-file ../.env python mcp_server.py
```

## Estrutura

```
backend/    # FastAPI: agent.py (loop de tool use), sql_guard.py, llm.py, costs.py, tracing.py
            # + tests/, evals/ e mcp_server.py
frontend/   # Next.js (App Router): componentes, cliente SSE e testes Vitest
database/   # roles, schema (com descrições por COMMENT ON) e seed fictício de e-commerce
scripts/    # reset do banco e gate dos testes de integração
```

## Fora do escopo

Autenticação, deploy em produção, RAG sobre o schema, frameworks de agente (o SDK é usado diretamente para expor o loop de tool use) e multi-tenant/cotas mensais.
