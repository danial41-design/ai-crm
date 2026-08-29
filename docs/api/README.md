# API

FastAPI publishes the authoritative OpenAPI document at `/openapi.json` and an
interactive explorer at `/docs`. All protected endpoints resolve tenant and
permissions from the JWT membership context.
