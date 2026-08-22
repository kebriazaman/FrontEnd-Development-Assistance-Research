from frontend_analyzer.schema.diff import diff_schemas
from frontend_analyzer.schema.extractor import extract_schema, flatten_schema


def test_schema_and_rename():
    old = {"customerName": "Ali", "totalPrice": 4500}
    new = {"fullName": "Ali", "amount": {"value": 4500}}
    old_schema = extract_schema(old)
    new_schema = extract_schema(new)
    assert flatten_schema(old_schema)["customerName"] == "string"
    changes = diff_schemas(old_schema, new_schema, old, new)
    pairs = {(c.kind, c.old_path, c.new_path) for c in changes}
    assert ("field_renamed", "customerName", "fullName") in pairs
    assert any(c.old_path == "totalPrice" and c.new_path == "amount.value" for c in changes)
