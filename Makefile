.PHONY: setup db-up db-reset dev dev-backend dev-frontend prompts-push evals mcp lint test-unit test-int verify

BACKEND := cd backend &&
FRONTEND := cd frontend &&

# Instala dependências e cria os arquivos de ambiente a partir dos exemplos, se ausentes.
setup:
	$(BACKEND) uv sync
	$(FRONTEND) pnpm install
	@[ -f .env ] || { cp .env.example .env && echo "criado .env (preencha os valores)"; }
	@[ -f .env.test ] || { cp .env.test.example .env.test && echo "criado .env.test (preencha as senhas)"; }
	@[ -f frontend/.env.local ] || { cp frontend/.env.example frontend/.env.local && echo "criado frontend/.env.local"; }

db-up:
	docker compose up -d --wait postgres

# Recria text_to_sql e text_to_sql_test (papéis, schema e seed).
db-reset:
	scripts/db_reset.sh

# Backend e frontend em paralelo.
dev:
	$(MAKE) -j2 dev-backend dev-frontend

dev-backend:
	$(BACKEND) uv run --env-file ../.env uvicorn app.main:app --reload --port 8000

dev-frontend:
	$(FRONTEND) pnpm dev

# Publica os prompts locais no Langfuse (versão inicial ou só os que mudaram). Usa o .env.
prompts-push:
	$(BACKEND) uv run --env-file ../.env python push_prompts.py

# Evals contra o Gemini real (consome cota; FORA do verify). Usa o .env e o banco de dev.
evals:
	$(BACKEND) uv run --env-file ../.env python -m evals.run_evals

# Servidor MCP em stdio. Usa só READONLY_DATABASE_URL do .env.
mcp:
	@$(BACKEND) uv run --env-file ../.env python mcp_server.py

lint:
	$(BACKEND) uv run ruff check .
	$(BACKEND) uv run ruff format --check .
	$(BACKEND) uv run mypy .
	$(FRONTEND) pnpm lint
	$(FRONTEND) pnpm typecheck

test-unit:
	$(BACKEND) uv run pytest tests/unit
	$(FRONTEND) pnpm test

# O gate aborta antes do pytest se as URLs não apontarem para text_to_sql_test.
test-int:
	@[ -f .env.test ] || { echo "erro: .env.test não encontrado (rode make setup)" >&2; exit 1; }
	$(BACKEND) uv run --env-file ../.env.test ../scripts/check_test_db.sh
	$(BACKEND) uv run --env-file ../.env.test pytest tests/integration

# Sub-makes sequenciais.
verify:
	$(MAKE) lint
	$(MAKE) test-unit
	$(MAKE) test-int
