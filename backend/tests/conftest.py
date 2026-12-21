"""Shared test fixtures.

Local test configuration: tests run against the local docker-compose
services (PostgreSQL on localhost:5432, Redis on localhost:6379), never
against production infrastructure. Values come from the environment or
backend/.env exactly as in normal development. Infrastructure tests skip
with an explanatory message when those local services are not running, so a
developer without Docker still gets a meaningful suite result.
"""
