"""Live synthetic write and read-back. Print only the probe ID and safe status codes."""

import time
from uuid import uuid4

from app.core import tracing
from app.core.config import settings


def main():
    if not tracing.enabled():
        raise SystemExit("Check backend/.env tracing opt-in, AWS endpoint, agent, environment and key.")
    uid = uuid4()
    codes = {}

    def observe(response, **kwargs):
        codes[response.request.method] = response.status_code

    try:
        sdk = tracing.client()
        sdk.session.hooks["response"].append(observe)
        with tracing.span("connectivity", run_id=uid):
            pass
        if not tracing.flush(20):
            raise SystemExit("Trace export timed out")
        print("Agent twiggy-genie", settings.trace_environment, "run", uid)
        code = codes.get("POST")
        if not code or not 200 <= code < 300:
            raise SystemExit(
                f"Write unverified. HTTP {code or 'unavailable'}. Check key scope and network."
            )
        print("Write accepted. HTTP", code)
        for delay in (1, 2, 3, 5):
            time.sleep(delay)
            try:
                run = sdk.read_run(uid)
            except Exception:
                if codes.get("GET") in (401, 403):
                    break
                continue
            metadata = (run.extra or {}).get("metadata", {})
            if (
                run.id == uid
                and run.name == "connectivity"
                and not run.inputs
                and not run.outputs
                and metadata.get("agent_id") == settings.langsmith_agent_id
                and metadata.get("environment") == settings.trace_environment
            ):
                print("Verified stored run, empty inputs and outputs, agent and environment metadata")
                return
            raise SystemExit("Stored trace failed verification")
        raise SystemExit(
            f"Read-back unverified. HTTP {codes.get('GET', 'unavailable')}. Check run read access."
        )
    except Exception:
        raise SystemExit("SDK check failed. Check endpoint, key permissions and network.") from None


if __name__ == "__main__":
    main()
