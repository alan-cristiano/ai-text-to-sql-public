import sys

from app.config import get_settings
from app.prompts import publish_local_prompts
from app.tracing import LangfuseTracer, make_tracer


def main() -> int:
    tracer = make_tracer(get_settings())
    if not isinstance(tracer, LangfuseTracer):
        print("erro: defina LANGFUSE_ENABLED=true e as chaves do Langfuse no .env", file=sys.stderr)
        return 1
    try:
        for name, status in publish_local_prompts(tracer).items():
            print(f"{name}: {status}")
    finally:
        tracer.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
