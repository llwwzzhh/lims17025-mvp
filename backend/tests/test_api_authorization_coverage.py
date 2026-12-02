"""Prevent API endpoints from being added without explicit authorization."""

import unittest

from fastapi.routing import APIRoute

from app.main import app, DEFAULT_ROLES


PUBLIC_ROUTE_NAMES = {"login", "me", "liveness", "readiness"}


def _permission_dependencies(dependant):
    found = []
    permission = getattr(dependant.call, "_required_permission", None)
    if permission:
        found.append(permission)
    for child in dependant.dependencies:
        found.extend(_permission_dependencies(child))
    return found


class ApiAuthorizationCoverageTests(unittest.TestCase):
    def test_every_non_public_api_route_requires_a_permission(self):
        unprotected = []
        for route in app.routes:
            if not isinstance(route, APIRoute):
                continue
            if route.name in PUBLIC_ROUTE_NAMES:
                continue
            permissions = _permission_dependencies(route.dependant)
            if not permissions:
                unprotected.append(f"{','.join(sorted(route.methods or []))} {route.path} ({route.name})")
        self.assertEqual(unprotected, [], "API routes without require_permission: " + "; ".join(unprotected))

    def test_every_route_permission_is_granted_by_a_default_role(self):
        granted = {
            permission
            for _key, _name, permissions in DEFAULT_ROLES
            for permission in permissions
        }
        used = {
            permission
            for route in app.routes
            if isinstance(route, APIRoute)
            for permission in _permission_dependencies(route.dependant)
        }
        wildcard_granted = any("*" in permissions for _key, _name, permissions in DEFAULT_ROLES)
        missing = set() if wildcard_granted else used - granted
        self.assertEqual(sorted(missing), [])

    def test_only_explicit_auth_and_health_routes_are_public(self):
        public = {
            route.name
            for route in app.routes
            if isinstance(route, APIRoute)
            and not _permission_dependencies(route.dependant)
        }
        self.assertEqual(public, PUBLIC_ROUTE_NAMES)
