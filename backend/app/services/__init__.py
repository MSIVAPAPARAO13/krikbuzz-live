"""Service layer: domain use cases plus infrastructure integrations.

- ``errors``: transport-agnostic domain exceptions.
- ``user_service`` / ``match_service``: read-only foundations coordinating
  repositories; future write flows own transaction boundaries here.
- ``team_service``: reference-data creation/retrieval/listing with
  service-owned commits and duplicate-team handling.
- ``player_service``: globally registered player creation/retrieval/listing
  with team-reference validation and team-scoped duplicate handling.
- ``match_service``: match creation/retrieval/listing/detail updates with
  atomic match-team participation staging.
- ``squad_service`` / ``innings_service``: match squad and innings
  management with service-owned transactions.
- ``demo_match_service``: idempotent, confirmation-guarded demo seeding.
- ``redis_client``: async Redis connection manager used by the lifespan.
"""
