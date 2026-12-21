"""Prevent API endpoints from being added without explicit authorization."""

import unittest

from fastapi.routing import APIRoute

from app.core.security import current_user
from app.main import app, DEFAULT_ROLES


PUBLIC_ROUTE_NAMES = {"login", "liveness", "readiness"}
AUTHENTICATED_ROUTE_NAMES = {"me"}


def _iter_api_routes(routes):
    """Flatten FastAPI's included-router tree without relying on router.routes being flat."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
            continue
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            yield from _iter_api_routes(original_router.routes)


def _permission_dependencies(dependant):
    found = []
    permission = getattr(dependant.call, "_required_permission", None)
    if permission:
        found.append(permission)
    for child in dependant.dependencies:
        found.extend(_permission_dependencies(child))
    return found


def _has_authentication_dependency(dependant):
    if dependant.call is current_user:
        return True
    return any(_has_authentication_dependency(child) for child in dependant.dependencies)


class ApiAuthorizationCoverageTests(unittest.TestCase):
    def test_every_non_public_api_route_requires_permission_or_explicit_authentication(self):
        unprotected = []
        for route in _iter_api_routes(app.routes):
            if route.name in PUBLIC_ROUTE_NAMES:
                continue
            if route.name in AUTHENTICATED_ROUTE_NAMES:
                if not _has_authentication_dependency(route.dependant):
                    unprotected.append(f"{route.path} ({route.name}) lacks current_user")
                continue
            if not _permission_dependencies(route.dependant):
                unprotected.append(f"{','.join(sorted(route.methods or []))} {route.path} ({route.name})")
        self.assertEqual(unprotected, [], "API routes without authorization: " + "; ".join(unprotected))

    def test_every_route_permission_is_granted_by_a_default_role(self):
        granted = {
            permission
            for _key, _name, permissions in DEFAULT_ROLES
            for permission in permissions
        }
        routes = list(_iter_api_routes(app.routes))
        used = {
            permission
            for route in routes
            for permission in _permission_dependencies(route.dependant)
        }
        wildcard_granted = any("*" in permissions for _key, _name, permissions in DEFAULT_ROLES)
        missing = set() if wildcard_granted else used - granted
        self.assertEqual(sorted(missing), [])

    def test_only_explicit_auth_and_health_routes_are_public(self):
        public = {
            route.name
            for route in _iter_api_routes(app.routes)
            if not _permission_dependencies(route.dependant)
            and not _has_authentication_dependency(route.dependant)
        }
        self.assertEqual(public, PUBLIC_ROUTE_NAMES)

    def test_current_user_endpoint_is_authenticated_but_not_role_permission_gated(self):
        routes = {route.name: route for route in _iter_api_routes(app.routes)}
        self.assertIn("me", routes)
        self.assertTrue(_has_authentication_dependency(routes["me"].dependant))
        self.assertEqual(_permission_dependencies(routes["me"].dependant), [])
