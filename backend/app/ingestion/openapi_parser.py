"""
DevPilot AI - OpenAPI 3.x Specification Parser.

Parses, validates, normalizes, and dereferences OpenAPI specifications in JSON or YAML format.
Extracts endpoints, schemas, parameters, response matrices, and security constraints.
"""

import json
import hashlib
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
import yaml

from .swagger2 import to_openapi3


class _Loader(yaml.SafeLoader):
    """SafeLoader that leaves dates as text: an example of 2030-01-31 is a string in JSON."""


_Loader.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


class OpenAPIValidationError(Exception):
    """Raised when an uploaded API specification violates OpenAPI structural rules."""
    pass


@dataclass
class ParsedEndpoint:
    """Strongly typed metadata extracted from an individual OpenAPI operation."""
    path: str
    method: str
    summary: Optional[str] = None
    description: Optional[str] = None
    parameters: List[Dict[str, Any]] = field(default_factory=list)
    request_body_schema: Dict[str, Any] = field(default_factory=dict)
    responses_schema: Dict[str, Any] = field(default_factory=dict)
    auth_required: bool = False
    security: List[Dict[str, Any]] = field(default_factory=list)  # schemes that open this endpoint
    tags: List[str] = field(default_factory=list)


@dataclass
class ParsedSpecification:
    """Complete parsed and validated specification metadata."""
    title: str
    version: str
    spec_format: str
    checksum_sha256: str
    raw_content: str
    endpoints: List[ParsedEndpoint] = field(default_factory=list)


def _text(value: Any, default: Any = "", limit: int = 5_000) -> Any:
    """A text field, or `default` for anything else. Never str() a nested value: YAML aliases can
    make a tiny upload expand to gigabytes when printed."""
    if isinstance(value, (int, float)):
        value = str(value)
    return value[:limit] if isinstance(value, str) else default


class OpenAPIParser:
    """Robust parser and dereferencer for OpenAPI 3.0 / 3.1 specifications."""

    SUPPORTED_HTTP_METHODS = {"get", "post", "put", "delete", "patch", "options", "head"}

    def parse(self, raw_content: str) -> ParsedSpecification:
        """Parse a specification with a fresh $ref expansion budget for this document."""
        worker = type(self)()  # per-document state, so documents can be parsed in parallel
        worker._deref_budget = [self.MAX_DEREFERENCE_NODES]
        worker._expanded = {}
        return worker._parse(raw_content)

    def _parse(self, raw_content: str) -> ParsedSpecification:
        """
        Parse and validate raw specification content (JSON or YAML string).
        Raises OpenAPIValidationError on malformed or unsupported specifications.
        """
        if not raw_content or not raw_content.strip():
            raise OpenAPIValidationError("Specification content is empty.")

        # Compute SHA256 checksum for audit and deduplication
        checksum = hashlib.sha256(raw_content.encode("utf-8")).hexdigest()

        # Try JSON first, fallback to YAML
        spec_format = "json"
        try:
            doc = json.loads(raw_content)
        except json.JSONDecodeError:
            try:
                doc = yaml.load(raw_content, Loader=_Loader)  # noqa: S506 - a SafeLoader
                spec_format = "yaml"
            except yaml.YAMLError as exc:
                raise OpenAPIValidationError(f"Failed to parse specification as JSON or YAML: {str(exc)}") from exc

        if not isinstance(doc, dict):
            raise OpenAPIValidationError("Top-level OpenAPI structure must be a JSON/YAML object/dictionary.")

        # Validate mandatory OpenAPI fields
        version_key = doc.get("openapi") or doc.get("swagger")
        if not version_key:
            raise OpenAPIValidationError("Missing required OpenAPI version declaration ('openapi' or 'swagger' field).")

        if str(doc.get("swagger", "")).startswith("2"):
            doc = to_openapi3(doc)

        info = doc.get("info")
        if not info or not isinstance(info, dict):
            raise OpenAPIValidationError("Missing required 'info' object in specification.")

        title = _text(info.get("title"), "Untitled API", 255)
        version = _text(info.get("version"), "1.0.0", 50)

        paths = doc.get("paths")
        if paths is None:
            raise OpenAPIValidationError("Missing required 'paths' object in specification.")

        if not isinstance(paths, dict):
            raise OpenAPIValidationError("'paths' field must be an object/dictionary mapping URLs to operations.")

        # Check global security schemes
        global_security = doc.get("security", [])
        has_global_auth = bool(global_security) and all(bool(req) for req in global_security)

        # Extract endpoints and dereference components
        endpoints: List[ParsedEndpoint] = []
        for path_key, path_item in paths.items():
            if not isinstance(path_item, dict):
                continue

            path_key = str(path_key)[:500]

            # Path-level parameters common to all operations on this path
            path_level_params = path_item.get("parameters", [])

            for method_key, operation in path_item.items():
                method_lower = str(method_key)[:20].lower()
                if method_lower not in self.SUPPORTED_HTTP_METHODS:
                    continue

                if not isinstance(operation, dict):
                    continue

                endpoint = self._parse_operation(
                    doc=doc,
                    path=path_key,
                    method=method_lower.upper(),
                    operation=operation,
                    path_level_params=path_level_params,
                    has_global_auth=has_global_auth,
                )
                endpoints.append(endpoint)

        return ParsedSpecification(
            title=title,
            version=version,
            spec_format=spec_format,
            checksum_sha256=checksum,
            raw_content=raw_content,
            endpoints=endpoints,
        )

    def _parse_operation(
        self,
        doc: Dict[str, Any],
        path: str,
        method: str,
        operation: Dict[str, Any],
        path_level_params: List[Any],
        has_global_auth: bool,
    ) -> ParsedEndpoint:
        """Parse an individual HTTP operation within a path."""
        summary = _text(operation.get("summary"), None, 500)
        description = _text(operation.get("description"), None)
        raw_tags = operation.get("tags")
        tags = [t[:100] for t in raw_tags[:50] if isinstance(t, str)] if isinstance(raw_tags, list) else []

        # Auth evaluation: operation-level security overrides global security
        op_security = operation.get("security")
        if op_security is not None:
            # An empty requirement object ({}) in the list means authentication is optional.
            auth_required = bool(op_security) and all(bool(req) for req in op_security)
        else:
            auth_required = has_global_auth

        security = self._security_schemes(doc, op_security if op_security is not None else doc.get("security"))

        # Combine path-level and operation-level parameters
        raw_params = [p for source in (path_level_params, operation.get("parameters")) if isinstance(source, list) for p in source]
        parameters: List[Dict[str, Any]] = []
        seen_params = set()

        for p in raw_params:
            resolved_p = self._follow(doc, p)
            if not isinstance(resolved_p, dict):
                continue

            p_name = resolved_p.get("name")
            p_in = resolved_p.get("in")
            if not isinstance(p_name, str) or not isinstance(p_in, str) or not p_name:
                continue

            param_key = (p_name, p_in)
            if param_key in seen_params:
                continue
            seen_params.add(param_key)

            p_schema = self._expand(doc, resolved_p.get("schema", {}))
            parameters.append({
                "name": p_name,
                "in": p_in,
                "required": bool(resolved_p.get("required", False)),
                "description": _text(resolved_p.get("description"), None),
                "schema": p_schema,
            })

        # Request Body schema resolution
        request_body_schema: Dict[str, Any] = {}
        raw_body = operation.get("requestBody")
        if raw_body:
            resolved_body = self._follow(doc, raw_body)
            if isinstance(resolved_body, dict):
                content = resolved_body.get("content") if isinstance(resolved_body.get("content"), dict) else {}
                json_content = self._json_content(content)
                if json_content is not None:
                    expanded = self._expand(doc, json_content.get("schema", {}))
                    request_body_schema = dict(expanded) if isinstance(expanded, dict) else {}
                elif content:
                    # Files and forms: remembered, so tests don't claim a JSON body should work.
                    request_body_schema["_media_type"] = str(next(iter(content)))[:100]
                request_body_schema["_required"] = bool(resolved_body.get("required", False))

        # Responses schema matrix resolution
        responses_schema: Dict[str, Any] = {}
        raw_responses = operation.get("responses", {})
        if isinstance(raw_responses, dict):
            for status_code, resp_obj in raw_responses.items():
                resolved_resp = self._follow(doc, resp_obj)
                if not isinstance(resolved_resp, dict):
                    continue

                resp_entry: Dict[str, Any] = {
                    "description": _text(resolved_resp.get("description")),
                    "schema": {},
                }

                resp_content = resolved_resp.get("content", {})
                if isinstance(resp_content, dict):
                    json_resp = self._json_content(resp_content)
                    if json_resp is not None:
                        resp_entry["schema"] = self._expand(doc, json_resp.get("schema", {}))

                responses_schema[str(status_code)] = resp_entry

        return ParsedEndpoint(
            path=path,
            method=method,
            summary=summary,
            description=description,
            parameters=parameters,
            request_body_schema=request_body_schema,
            responses_schema=responses_schema,
            auth_required=auth_required,
            security=security,
            tags=tags,
        )

    def _security_schemes(self, doc: Dict[str, Any], requirements: Any) -> List[Dict[str, Any]]:
        """Where a credential goes for this operation: [{"type": "apiKey", "in": "header", "name": ...}]."""
        declared = (doc.get("components") or {}).get("securitySchemes") or {}
        schemes: List[Dict[str, Any]] = []
        for requirement in requirements if isinstance(requirements, list) else []:
            for name in requirement if isinstance(requirement, dict) else []:
                scheme = self._follow(doc, declared.get(name)) if isinstance(declared, dict) else None
                if isinstance(scheme, dict):
                    kept = {k: _text(scheme[k], limit=100) for k in ("type", "scheme", "in", "name") if k in scheme}
                    if kept and kept not in schemes:
                        schemes.append(kept)
        return schemes[:5]

    @staticmethod
    def _json_content(content: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The JSON entry of a content map, if there is one."""
        for media_type, entry in content.items():
            kind = str(media_type).split(";")[0].strip().lower()
            if (kind in ("application/json", "*/*", "application/*") or kind.endswith("+json")) and isinstance(entry, dict):
                return entry
        return None

    # Upper bound on work done while dereferencing one document. Nested $refs (or YAML
    # aliases) can otherwise expand exponentially and hang the server on a tiny upload.
    MAX_DEREFERENCE_NODES = 8_000_000
    # Size of one expanded schema. Bigger ones keep their upper levels and leave the rest open,
    # which is what lets specs like Stripe's, where everything refers to everything, be used.
    MAX_SCHEMA_NODES = 1_500

    class _TooLarge(Exception):
        pass

    def _follow(self, doc: Dict[str, Any], obj: Any) -> Any:
        """Follow a $ref on the object itself, leaving what is inside it alone."""
        for _ in range(20):
            if not (isinstance(obj, dict) and isinstance(obj.get("$ref"), str)):
                return obj
            obj = self._resolve_ref(doc, obj["$ref"])
        return {}

    def _expand(self, doc: Dict[str, Any], schema: Any) -> Any:
        """A schema with its $refs filled in, as deep as fits in MAX_SCHEMA_NODES."""
        key = schema.get("$ref") if isinstance(schema, dict) and isinstance(schema.get("$ref"), str) else None
        cache = getattr(self, "_expanded", {})
        if key in cache:
            return cache[key]
        for levels in (None, 5, 3, 2, 1, 0):
            try:
                expanded = self._dereference(doc, schema, levels=levels, room=[self.MAX_SCHEMA_NODES])
                break
            except self._TooLarge:
                continue
        else:
            expanded = {}
        if key is not None:
            cache[key] = expanded
        return expanded

    def _dereference(
        self,
        doc: Dict[str, Any],
        obj: Any,
        visited: frozenset = frozenset(),
        levels: Optional[int] = None,
        room: Optional[List[int]] = None,
    ) -> Any:
        """
        Recursively dereference internal JSON references ($ref) such as '#/components/schemas/User'.
        Cycles are cut where they close. `levels` limits how many $refs deep to go and `room`
        how large the result may get.
        """
        budget = getattr(self, "_deref_budget", None)
        if budget is not None:
            budget[0] -= 1
            if budget[0] < 0:
                raise OpenAPIValidationError(
                    "Specification is too complex to resolve ($ref expansion exceeds the allowed size)."
                )
        if room is not None:
            room[0] -= 1
            if room[0] < 0:
                raise self._TooLarge()

        if isinstance(obj, dict):
            if "$ref" in obj:
                ref_path = obj["$ref"]
                if not isinstance(ref_path, str):
                    return {"_unresolved_ref": _text(ref_path, "not a reference", 200)}
                if ref_path in visited:
                    return {"_circular_ref": ref_path}
                if levels == 0:
                    return {"_deeper_ref": ref_path}
                resolved = self._resolve_ref(doc, ref_path)
                return self._dereference(doc, resolved, visited | {ref_path}, None if levels is None else levels - 1, room)
            return {k: self._dereference(doc, v, visited, levels, room) for k, v in obj.items()}

        if isinstance(obj, list):
            return [self._dereference(doc, item, visited, levels, room) for item in obj]

        return obj

    def _resolve_ref(self, doc: Dict[str, Any], ref_path: str) -> Any:
        """Resolve a local pointer string like '#/components/schemas/LoginRequest'."""
        if not ref_path.startswith("#/"):
            # Remote external URLs are returned as-is to prevent SSRF
            return {"_external_ref": ref_path}

        parts = ref_path.lstrip("#/").split("/")
        current = doc
        for part in parts:
            part_unescaped = part.replace("~1", "/").replace("~0", "~")
            if isinstance(current, dict) and part_unescaped in current:
                current = current[part_unescaped]
            else:
                return {"_unresolved_ref": ref_path}

        return current
