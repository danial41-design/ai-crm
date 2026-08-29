"""Small dependency-free Prometheus exposition for HTTP service health.

The labels are deliberately bounded to method, registered route template and status.
Raw URLs, tenant IDs and entity IDs never become metric labels.
"""

from collections import defaultdict
from threading import Lock

from fastapi import Request


class HTTPMetrics:
    def __init__(self) -> None:
        self._lock = Lock()
        self._requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._duration_count: dict[tuple[str, str], int] = defaultdict(int)
        self._duration_sum: dict[tuple[str, str], float] = defaultdict(float)

    def observe(self, method: str, route: str, status: int, duration_seconds: float) -> None:
        with self._lock:
            self._requests[(method, route, status)] += 1
            self._duration_count[(method, route)] += 1
            self._duration_sum[(method, route)] += duration_seconds

    def render(self) -> str:
        with self._lock:
            request_rows = sorted(self._requests.items())
            count_rows = sorted(self._duration_count.items())
            sum_rows = sorted(self._duration_sum.items())
        lines = [
            "# HELP crm_http_requests_total HTTP requests by registered route and status.",
            "# TYPE crm_http_requests_total counter",
        ]
        for (method, route, status), value in request_rows:
            labels = f'method="{method}",route="{route}",status="{status}"'
            lines.append(
                f"crm_http_requests_total{{{labels}}} {value}"
            )
        lines.extend(
            [
                "# HELP crm_http_request_duration_seconds Request duration by registered route.",
                "# TYPE crm_http_request_duration_seconds summary",
            ]
        )
        for (method, route), count_value in count_rows:
            labels = f'method="{method}",route="{route}"'
            lines.append(
                f"crm_http_request_duration_seconds_count{{{labels}}} {count_value}"
            )
        for (method, route), sum_value in sum_rows:
            labels = f'method="{method}",route="{route}"'
            lines.append(
                f"crm_http_request_duration_seconds_sum{{{labels}}} {sum_value:.6f}"
            )
        return "\n".join(lines) + "\n"


def registered_route(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return str(path) if path else "unmatched"


http_metrics = HTTPMetrics()
