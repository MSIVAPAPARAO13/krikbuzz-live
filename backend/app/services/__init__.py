"""Service layer: domain use cases plus infrastructure integrations.

- ``errors``: transport-agnostic domain exceptions.
- ``user_service`` / ``match_service``: read-only foundations coordinating
  repositories; future write flows own transaction boundaries here.
- ``redis_client``: async Redis connection manager used by the lifespan.
"""
