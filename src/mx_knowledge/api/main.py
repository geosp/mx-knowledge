"""Uvicorn entrypoint: the deployable API service in the Compose stack.

Importing this module builds the production app from environment settings, so
it is only for the running process - tests import the ``create_app`` factory
from :mod:`mx_knowledge.api.app` instead.
"""

from mx_knowledge.api.app import create_app

app = create_app()

__all__ = ["app"]
