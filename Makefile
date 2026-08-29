COMPOSE=docker compose -f docker/docker-compose.yml

up:
	$(COMPOSE) up --build

down:
	$(COMPOSE) down

test:
	$(COMPOSE) run --rm backend pytest

lint:
	$(COMPOSE) run --rm backend ruff check app tests
	$(COMPOSE) run --rm frontend npm run lint

typecheck:
	$(COMPOSE) run --rm backend mypy app
	$(COMPOSE) run --rm frontend npm run typecheck

migrate:
	$(COMPOSE) run --rm backend alembic upgrade head
