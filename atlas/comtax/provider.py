"""Optional Vertex client. Only the trusted host caller can instantiate this client.

No credentials in benchmark containers. Use Application Default Credentials and
the official authenticated session. Never log HTTP requests, headers or exceptions.
"""

import hashlib
import json
from collections import Counter

from .ledger import check_clean, wire
from .plan import require
from .vertex import ProviderFailure, target_url, visible

MAX_BODY = 32 * 1024 * 1024


def strict_json(data, *, error_envelope=False):
    def check(items):
        require(len(items) == len(dict(items)), "Duplicate response keys")
        return dict(items)

    parsed = json.loads(data, object_pairs_hook=check)
    # OpenAI-compatible gateways can wrap a single error in a one-item array.
    if error_envelope and isinstance(parsed, list) and len(parsed) == 1:
        parsed = parsed[0]
    require(type(parsed) is dict, "Expected a JSON response object")
    wire(parsed)
    return parsed


def safe_error(data):
    record = {"bytes": len(data), "digest": hashlib.sha256(data).hexdigest()}
    try:
        parsed = visible(strict_json(data, error_envelope=True))
        check_clean(parsed)
        if isinstance(parsed.get("error"), dict):
            # A service message can contain project or endpoint details. Private receipt only.
            record["error"] = {
                k: v for k, v in parsed["error"].items() if k in ("message", "status", "code")
            }
    except (TypeError, ValueError, OverflowError, RecursionError):
        pass
    return record


class HTTP:
    scripted = False

    def __init__(self, session, project, limits):
        require(
            limits and all(type(v) is int and v > 0 for v in limits.values()),
            "Missing request bounds",
        )
        self.urls = {model: target_url(project, model) for model in limits}
        self.limits = dict(limits)
        self.session = session
        self.sent = Counter()

    def post(self, model, request):
        require(
            model in self.urls and self.sent[model] < self.limits[model],
            "Outside authorized endpoint or count",
        )
        body = wire(request)
        require(0 < len(body) <= MAX_BODY, "Invalid request size")
        self.sent[model] += 1
        try:
            with self.session.post(
                self.urls[model],
                data=body,
                headers={"Content-Type": "application/json"},
                timeout=(15, 180),
                allow_redirects=False,
                stream=True,
            ) as r:
                response = bytearray()
                for data in r.iter_content(65536):
                    if len(response) + len(data) > MAX_BODY:
                        raise ProviderFailure(
                            "Response exceeded recording limit",
                            status=r.status_code,
                            record={"oversize": True},
                            retryable=False,
                        )
                    response.extend(data)
                if r.status_code != 200:
                    raise ProviderFailure(
                        "Vertex returned HTTP " + str(r.status_code),
                        status=r.status_code,
                        record=safe_error(response),
                    )
                try:
                    return strict_json(response)
                except (TypeError, ValueError, OverflowError, RecursionError):
                    raise ProviderFailure(
                        "Malformed Vertex envelope", status=200, record=safe_error(response)
                    ) from None
        except ProviderFailure:
            raise
        except Exception as exc:
            reason = type(exc).__name__
            if reason not in (
                "Timeout",
                "ReadTimeout",
                "ConnectTimeout",
                "ConnectionError",
                "SSLError",
                "DefaultCredentialsError",
                "RefreshError",
                "TransportError",
            ):
                reason = "ConnectionFailure"
            raise ProviderFailure(
                "Vertex request failed (" + reason + ")",
                record={"cause": reason},
                retryable=reason in ("ReadTimeout", "ConnectTimeout", "ConnectionError", "Timeout"),
            ) from None

    def close(self):
        self.session.close()


def connect(limits, project=None):
    """One connection for the explicitly bounded model list. No automatic replays."""
    try:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        credentials, default = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        project = project or default
        if not project:
            raise ProviderFailure("Application Default Credentials have no project")
        session = AuthorizedSession(credentials, max_refresh_attempts=0)
        return HTTP(session, project, limits)
    except ProviderFailure:
        raise
    except Exception as e:
        code = "client_library" if isinstance(e, ImportError) else "application_default_credentials"
        raise ProviderFailure(
            "Vertex authorization unavailable", record={"cause": code}, retryable=False
        ) from None
