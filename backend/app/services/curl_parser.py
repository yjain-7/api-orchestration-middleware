from __future__ import annotations

import json
import re
import shlex
import urllib.parse
from typing import Any

from app.models.enums import AuthType
from app.schemas.api import DetectedAuthHint, ParsedCurlResult
from app.schemas.payload_structure import (
    ApiInputField,
    ApiRequestTemplate,
    ApiResponseContract,
    ApiSpec,
)

_API_KEY_HEADERS = {"x-api-key", "api-key", "x_api_key", "x-auth-token", "api-token"}
_CUSTOM_SECRET_HEADERS = {
    "x-client-id",
    "x-client-secret",
    "client-id",
    "client-secret",
    "x-api-secret",
    "x-merchant-id",
}
_VALUE_FLAGS = {
    "-X",
    "--request",
    "-H",
    "--header",
    "-u",
    "--user",
    "-d",
    "--data",
    "--data-raw",
    "--data-binary",
    "--data-urlencode",
    "-F",
    "--form",
    "-b",
    "--cookie",
    "--url",
}
_VERSION_OR_DATE_RE = re.compile(r"^(v\d+|\d{4}-\d{2}-\d{2})$", re.IGNORECASE)
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
_ID_SEGMENT_RE = re.compile(r"^([a-z]+_[a-z0-9]+|\d{2,})$", re.IGNORECASE)


def _infer_json_type(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "boolean"
    if isinstance(val, int):
        return "integer"
    if isinstance(val, float):
        return "number"
    if isinstance(val, list):
        return "array"
    if isinstance(val, dict):
        return "object"
    return "string"


def _is_dict_list(val: Any) -> bool:
    return isinstance(val, list) and len(val) > 0 and all(isinstance(item, dict) for item in val)


def _append_header(headers: dict[str, str | list[str]], key: str, value: str) -> None:
    if key in headers:
        existing = headers[key]
        if isinstance(existing, list):
            existing.append(value)
        else:
            headers[key] = [existing, value]
    else:
        headers[key] = value


def _looks_like_dynamic_id(segment: str) -> bool:
    if not segment or "." in segment or "{" in segment:
        return False
    if _VERSION_OR_DATE_RE.match(segment):
        return False
    return bool(_UUID_RE.match(segment) or _ID_SEGMENT_RE.match(segment))


def parse_curl_command(
    curl_command: str,
    constant_fields: list[str] | None = None,
    pii_fields: list[str] | None = None,
    detect_path_params: bool = False,
    timeout_ms: int = 5000,
) -> ParsedCurlResult:
    cleaned = re.sub(r"\\\r?\n\s*", " ", curl_command.strip())
    raw_tokens = shlex.split(cleaned)
    if not raw_tokens or raw_tokens[0] != "curl":
        raise ValueError("Command must start with curl")

    tokens: list[str] = []
    for tok in raw_tokens:
        if tok.startswith("--") and "=" in tok:
            flag, val = tok.split("=", 1)
            tokens.extend([flag, val])
        else:
            tokens.append(tok)

    method: str | None = None
    url: str | None = None
    headers: dict[str, str | list[str]] = {}
    user_auth: str | None = None
    cookie_chunks: list[str] = []
    data_chunks: list[str] = []
    urlencoded_chunks: list[str] = []
    form_chunks: list[str] = []
    authentication: dict[str, Any] = {}
    request_auth: dict[str, Any] = {}
    constant_set = set(constant_fields or [])
    pii_set = set(pii_fields or [])

    i = 1
    while i < len(tokens):
        token = tokens[i]
        if token in ("-X", "--request") and i + 1 < len(tokens):
            method = tokens[i + 1].upper()
            i += 2
        elif token in ("-H", "--header") and i + 1 < len(tokens):
            header_str = tokens[i + 1]
            if ":" in header_str:
                orig_key, raw_val = header_str.split(":", 1)
                orig_key = orig_key.strip()
                lower_key = orig_key.lower()
                value = raw_val.strip()

                sanitized_val = value
                if lower_key == "authorization":
                    if value.lower().startswith("bearer "):
                        authentication["bearer"] = {"token": value[7:].strip()}
                        sanitized_val = "Bearer {{secret.access_token}}"
                    elif value.lower().startswith("basic "):
                        authentication["basic_header"] = {"token": value[6:].strip()}
                        sanitized_val = "Basic {{secret.basic_token}}"
                elif lower_key in _API_KEY_HEADERS:
                    authentication["api_key"] = {"name": orig_key, "value": value}
                    sanitized_val = "{{secret.api_key}}"
                elif lower_key in _CUSTOM_SECRET_HEADERS:
                    authentication.setdefault("custom_headers", {})[orig_key] = value
                    secret_var = lower_key.replace("-", "_")
                    sanitized_val = f"{{{{secret.{secret_var}}}}}"

                _append_header(headers, orig_key, sanitized_val)
            i += 2
        elif token in ("-b", "--cookie") and i + 1 < len(tokens):
            cookie_chunks.append(tokens[i + 1])
            i += 2
        elif token in ("-u", "--user") and i + 1 < len(tokens):
            user_auth = tokens[i + 1]
            i += 2
        elif token in ("-d", "--data", "--data-raw", "--data-binary") and i + 1 < len(tokens):
            data_chunks.append(tokens[i + 1])
            i += 2
        elif token == "--data-urlencode" and i + 1 < len(tokens):
            urlencoded_chunks.append(tokens[i + 1])
            i += 2
        elif token in ("-F", "--form") and i + 1 < len(tokens):
            form_chunks.append(tokens[i + 1])
            i += 2
        elif token == "--url" and i + 1 < len(tokens):
            url = tokens[i + 1]
            i += 2
        elif token.startswith("-"):
            i += 2 if (token in _VALUE_FLAGS and i + 1 < len(tokens)) else 1
        else:
            if not url and (token.startswith("http://") or token.startswith("https://")):
                url = token
            i += 1

    if not url:
        raise ValueError("No valid HTTP/HTTPS URL found in cURL command")

    has_body = bool(data_chunks or urlencoded_chunks or form_chunks)
    if not method:
        method = "POST" if has_body else "GET"

    if user_auth is not None:
        username, _, password = user_auth.partition(":")
        authentication["basic"] = {"username": username, "password": password}
        request_auth["basic"] = {
            "username": "{{secret.basic_username}}",
            "password": "{{secret.basic_password}}",
        }

    # Build backwards-compatible primary detected_auth hint without overwriting authentication bundle
    if "bearer" in authentication:
        detected_auth = DetectedAuthHint(
            auth_type=AuthType.bearer_token,
            header_name="Authorization",
            inject_format="Bearer {{secret.access_token}}",
            extracted_secrets={"token": authentication["bearer"]["token"]},
        )
    elif "api_key" in authentication:
        detected_auth = DetectedAuthHint(
            auth_type=AuthType.api_key,
            header_name=authentication["api_key"]["name"],
            inject_format="{{secret.api_key}}",
            extracted_secrets={"api_key": authentication["api_key"]["value"]},
        )
    elif "custom_headers" in authentication:
        detected_auth = DetectedAuthHint(
            auth_type=AuthType.custom_headers,
            extracted_secrets=dict(authentication["custom_headers"]),
        )
    elif "basic" in authentication:
        detected_auth = DetectedAuthHint(
            auth_type=AuthType.basic_auth,
            header_name="Authorization",
            inject_format="Basic {{secret.basic_token}}",
            extracted_secrets=dict(authentication["basic"]),
        )
    elif "basic_header" in authentication:
        detected_auth = DetectedAuthHint(
            auth_type=AuthType.basic_auth,
            header_name="Authorization",
            inject_format="Basic {{secret.basic_token}}",
            extracted_secrets={"basic_token": authentication["basic_header"]["token"]},
        )
    else:
        detected_auth = DetectedAuthHint()

    inputs: list[ApiInputField] = []
    seen_inputs: set[tuple[str, str]] = set()

    def _add_input(field: ApiInputField) -> None:
        key = (field.location, field.name)
        if key not in seen_inputs:
            seen_inputs.add(key)
            inputs.append(field)

    # Parse URL & path parameters
    parsed_url = urllib.parse.urlsplit(url)
    raw_path = urllib.parse.unquote(parsed_url.path)

    if detect_path_params:
        segments = raw_path.split("/")
        for idx in range(1, len(segments)):
            seg = segments[idx]
            prev = segments[idx - 1]
            if prev and not _VERSION_OR_DATE_RE.match(prev) and _looks_like_dynamic_id(seg):
                singular = prev[:-1] if prev.endswith("s") and len(prev) > 2 else prev
                param_name = f"{singular}_id"
                segments[idx] = f"{{{{path.{param_name}}}}}"
                _add_input(
                    ApiInputField(
                        name=param_name,
                        location="path",
                        type="string",
                        required=True,
                        pii=(param_name in pii_set or f"path.{param_name}" in pii_set),
                        example=seg,
                    )
                )
        raw_path = "/".join(segments)

    def _replace_path_param(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        _add_input(
            ApiInputField(
                name=name,
                location="path",
                type="string",
                required=True,
                pii=(name in pii_set or f"path.{name}" in pii_set),
            )
        )
        return f"{{{{path.{name}}}}}"

    normalized_path = re.sub(
        r"\{\{path\.([a-zA-Z0-9_]+)\}\}|\{([a-zA-Z0-9_]+)\}",
        _replace_path_param,
        raw_path,
    )
    base_url = f"{parsed_url.scheme}://{parsed_url.netloc}{normalized_path}"

    # Parse query parameters
    query_params: dict[str, Any] = {}
    for k, v in urllib.parse.parse_qsl(parsed_url.query, keep_blank_values=True):
        if k in constant_set or f"query.{k}" in constant_set:
            query_params[k] = v
        else:
            query_params[k] = f"{{{{query.{k}}}}}"
            _add_input(
                ApiInputField(
                    name=k,
                    location="query",
                    type="string",
                    required=True,
                    pii=(k in pii_set or f"query.{k}" in pii_set),
                    example=v,
                )
            )

    # Parse cookies
    cookies: dict[str, str] = {}
    for chunk in cookie_chunks:
        for pair in chunk.split(";"):
            pair = pair.strip()
            if "=" not in pair:
                continue
            k, v = pair.split("=", 1)
            k, v = k.strip(), v.strip()
            if k in constant_set or f"cookie.{k}" in constant_set:
                cookies[k] = v
            else:
                cookies[k] = f"{{{{cookie.{k}}}}}"
                _add_input(
                    ApiInputField(
                        name=k,
                        location="cookie",
                        type="string",
                        required=True,
                        pii=(k in pii_set or f"cookie.{k}" in pii_set),
                        example=v,
                    )
                )

    # Parse request body
    body_template: Any = None
    detected_request_format: str = "json"
    parsed_data: Any = None

    if form_chunks:
        detected_request_format = "multipart"
        form_dict: dict[str, str] = {}
        for chunk in form_chunks:
            k, sep, v = chunk.partition("=")
            if sep:
                form_dict[k] = v
        parsed_data = form_dict
    elif urlencoded_chunks:
        detected_request_format = "form_urlencoded"
        form_dict = {}
        for chunk in urlencoded_chunks:
            k, sep, v = chunk.partition("=")
            if sep:
                form_dict[k] = v
        for chunk in data_chunks:
            for k, v in urllib.parse.parse_qsl(chunk, keep_blank_values=True):
                form_dict[k] = v
        parsed_data = form_dict
    elif data_chunks:
        combined_data = "&".join(data_chunks) if len(data_chunks) > 1 else data_chunks[0]
        try:
            parsed_data = json.loads(combined_data)
        except json.JSONDecodeError as exc:
            if "=" in combined_data and not combined_data.lstrip().startswith(("{", "[")):
                detected_request_format = "form_urlencoded"
                parsed_data = dict(urllib.parse.parse_qsl(combined_data, keep_blank_values=True))
            else:
                raise ValueError("Unsupported request body format; expected JSON, form-urlencoded, or multipart") from exc

    # Resolve content_type
    content_type: str | None = None
    for h_key, h_val in headers.items():
        if h_key.lower() == "content-type":
            content_type = h_val[0] if isinstance(h_val, list) else h_val
            break
    if content_type is None and has_body:
        if detected_request_format == "form_urlencoded":
            content_type = "application/x-www-form-urlencoded"
        elif detected_request_format == "multipart":
            content_type = "multipart/form-data"
        else:
            content_type = "application/json"

    # Normalize body preserving full canonical paths (e.g. customer.id, items[].price)
    if parsed_data is not None:
        def _transform_body(node: Any, path_prefix: str = "") -> Any:
            if isinstance(node, dict):
                out: dict[str, Any] = {}
                for k, v in node.items():
                    canonical = f"{path_prefix}.{k}" if path_prefix else k
                    if canonical in constant_set or k in constant_set:
                        out[k] = v
                    elif isinstance(v, dict):
                        out[k] = _transform_body(v, canonical)
                    elif _is_dict_list(v):
                        out[k] = [_transform_body(item, f"{canonical}[]") for item in v]
                    else:
                        field_type = _infer_json_type(v)
                        out[k] = f"{{{{body.{canonical}}}}}"
                        _add_input(
                            ApiInputField(
                                name=canonical,
                                location="body",
                                type=field_type,  # type: ignore[arg-type]
                                required=True,
                                pii=(canonical in pii_set or k in pii_set),
                                example=v,
                            )
                        )
                return out
            if _is_dict_list(node):
                arr_prefix = f"{path_prefix}[]" if path_prefix else "[]"
                return [_transform_body(item, arr_prefix) for item in node]
            return node

        body_template = _transform_body(parsed_data)

    # Reconstruct semantically equivalent source_curl_sanitized (never drop query, headers, cookies, or --user)
    sanitized_url = base_url
    if query_params:
        qs = "&".join(f"{k}={v}" for k, v in query_params.items())
        sanitized_url = f"{base_url}?{qs}"

    sanitized_parts = ["curl", "-X", method, f"'{sanitized_url}'"]
    for k, v in headers.items():
        if isinstance(v, list):
            for item in v:
                sanitized_parts.append(f"-H '{k}: {item}'")
        else:
            sanitized_parts.append(f"-H '{k}: {v}'")
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        sanitized_parts.append(f"--cookie '{cookie_str}'")
    if "basic" in request_auth:
        sanitized_parts.append("--user '{{secret.basic_username}}:{{secret.basic_password}}'")
    if body_template is not None:
        if detected_request_format == "form_urlencoded" and isinstance(body_template, dict):
            for k, v in body_template.items():
                sanitized_parts.append(f"--data-urlencode '{k}={v}'")
        elif detected_request_format == "multipart" and isinstance(body_template, dict):
            for k, v in body_template.items():
                sanitized_parts.append(f"-F '{k}={v}'")
        else:
            sanitized_parts.append(f"-d '{json.dumps(body_template, separators=(',', ':'))}'")

    spec = ApiSpec(
        spec_schema=1,
        request=ApiRequestTemplate(
            method=method,
            url=base_url,
            query=query_params,
            headers=headers,
            cookies=cookies,
            authentication=request_auth,
            content_type=content_type,
            body=body_template,
        ),
        inputs=inputs,
        response=ApiResponseContract(),
        timeout_ms=timeout_ms,
        source_curl_sanitized=" ".join(sanitized_parts),
    )
    return ParsedCurlResult(
        spec=spec,
        authentication=authentication,
        detected_auth=detected_auth,
        detected_request_format=detected_request_format,  # type: ignore[arg-type]
    )
