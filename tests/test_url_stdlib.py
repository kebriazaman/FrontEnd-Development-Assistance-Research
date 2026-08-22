from frontend_analyzer.util.url import canonicalize_path, canonicalize_static_endpoint


def test_dynamic_ids():
    assert canonicalize_path("/api/users/42/orders/550e8400-e29b-41d4-a716-446655440000") == "/api/users/:id/orders/:id"
    assert canonicalize_static_endpoint("`/api/users/${id}`") == "/api/users/:id"
