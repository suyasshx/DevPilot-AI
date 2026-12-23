"""
DevPilot AI - Rewrite a Swagger 2.0 document as OpenAPI 3, so the parser only knows one format.
"""

from typing import Any, Dict, List

_METHODS = {"get", "post", "put", "delete", "patch", "options", "head"}
_SCHEMA_KEYS = ("type", "format", "enum", "default", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
                "minLength", "maxLength", "pattern", "items", "minItems", "maxItems", "uniqueItems")


def to_openapi3(doc: Dict[str, Any]) -> Dict[str, Any]:
    """An OpenAPI 3 equivalent of a Swagger 2.0 document. $refs keep working: the old sections stay in place."""
    base = str(doc.get("basePath") or "").rstrip("/")
    consumes = doc.get("consumes")
    paths: Dict[str, Any] = {}
    for path, item in (doc.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        shared = _resolved(doc, item.get("parameters"))
        out: Dict[str, Any] = {}
        for method, operation in item.items():
            if str(method).lower() in _METHODS and isinstance(operation, dict):
                out[method] = _operation(doc, operation, shared, consumes)
        paths[f"{base}{path}"] = out
    return {
        **doc,
        "openapi": "3.0.3",
        "paths": paths,
        "components": {"securitySchemes": {name: _security(s) for name, s in (doc.get("securityDefinitions") or {}).items()
                                           if isinstance(s, dict)}},
    }


def _resolved(doc: Dict[str, Any], params: Any) -> List[Dict[str, Any]]:
    """Parameters with local references to '#/parameters/...' followed."""
    out = []
    for p in params if isinstance(params, list) else []:
        if isinstance(p, dict) and isinstance(p.get("$ref"), str):
            p = (doc.get("parameters") or {}).get(p["$ref"].rsplit("/", 1)[-1])
        if isinstance(p, dict):
            out.append(p)
    return out


def _operation(doc: Dict[str, Any], operation: Dict[str, Any], shared: List[Dict[str, Any]], consumes: Any) -> Dict[str, Any]:
    merged = {(p.get("name"), p.get("in")): p for p in [*shared, *_resolved(doc, operation.get("parameters"))]}.values()
    out = {k: v for k, v in operation.items() if k not in ("parameters", "responses")}
    out["parameters"] = [
        {**{k: p[k] for k in ("name", "in", "required", "description") if k in p},
         "schema": {k: p[k] for k in _SCHEMA_KEYS if k in p}}
        for p in merged if p.get("in") in ("path", "query", "header")
    ]
    body = next((p for p in merged if p.get("in") == "body"), None)
    form = [p for p in merged if p.get("in") == "formData"]
    if body:
        out["requestBody"] = {"required": bool(body.get("required")), "content": {"application/json": {"schema": body.get("schema") or {}}}}
    elif form:
        kinds = operation.get("consumes") or consumes or ["application/x-www-form-urlencoded"]
        out["requestBody"] = {"required": any(p.get("required") for p in form), "content": {str(kinds[0]): {"schema": {}}}}
    out["responses"] = {
        code: ({"description": r.get("description", ""), **({"content": {"application/json": {"schema": r["schema"]}}} if r.get("schema") else {})}
               if isinstance(r, dict) and "$ref" not in r else r)
        for code, r in (operation.get("responses") or {}).items()
    }
    return out


def _security(scheme: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "http", "scheme": "basic"} if scheme.get("type") == "basic" else dict(scheme)
