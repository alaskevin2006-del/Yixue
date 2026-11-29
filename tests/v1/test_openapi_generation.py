"""Consumer contract checks: enum/null drift must fail before client generation."""

import json
import httpx
from conftest import ROOT


def test_schema_enums_nullability_and_exploded_filters(server):
    spec = httpx.get(server.url + "/openapi.json", trust_env=False).json()
    schemas = spec["components"]["schemas"]
    for name in ("Resource", "RequestItem"):
        fields = schemas[name]["properties"]
        assert fields["grades"]["items"]["enum"] == [1, 2, 3, 4]
        assert fields["semester"]["anyOf"] == [
            {"enum": ["first", "second"], "type": "string"},
            {"type": "null"},
        ]
        assert "semester" in schemas[name]["required"]
    assert schemas["GradeChoice"]["properties"]["value"]["enum"] == [1, 2, 3, 4]
    assert schemas["SemesterChoice"]["properties"]["value"]["enum"] == [
        "first",
        "second",
    ]
    params = {
        p["name"]: p for p in spec["paths"]["/api/v1/resources"]["get"]["parameters"]
    }
    assert params["sort"]["schema"]["enum"] == ["latest", "year_desc", "popular"]
    assert params["grades"]["schema"]["items"]["enum"] == [1, 2, 3, 4]
    assert params["semesters"]["schema"]["items"]["enum"] == ["first", "second"]
    for name in (
        "college_ids",
        "course_ids",
        "type_ids",
        "grades",
        "semesters",
        "years",
    ):
        assert params[name]["style"] == "form" and params[name]["explode"] is True
    logout = spec["paths"]["/api/v1/auth/logout"]["post"]["responses"]["200"]
    ref = logout["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
    assert schemas[ref]["properties"]["data"] == {"type": "null"}
    assert spec == json.loads((ROOT / "openapi.json").read_text())
