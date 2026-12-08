"""Application services: use-case logic shared by REST routes, the UI and tests.

Routes stay thin (HTTP concerns only); services own business rules; repositories
own persistence. This keeps the engine and API independently testable.
"""
