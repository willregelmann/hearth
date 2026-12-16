"""Telemetry: what the keeper exports through OpenTelemetry (docs/interfaces/TELEMETRY.md).

Configured only by the standard OTEL_* variables. When none of them asks for anything, every call here
does nothing and Hearth behaves exactly as without it. When they ask and it can't be produced (the SDK
isn't installed, an exporter is unknown), that is logged as an error.

The SDK exports on threads of its own, so nothing waits on a collector, and shutting down waits for it
only for a bounded time. Nothing here is ever given a prompt, a reply or a wake's note, so none of them
can be exported.
"""
from __future__ import annotations

import logging
import os
import threading
import sqlite3
import urllib.parse
from typing import Callable, Mapping, Optional

log = logging.getLogger("hearth")

SIGNALS = ("traces", "metrics", "logs")
SHUTDOWN_S = 5.0
DEFAULT_SERVICE = "hearth"


def requested(env: Mapping[str, str]) -> dict:
    """Which signals the OTEL_* variables ask for. Only an endpoint, or an exporter named outright,
    asks for one: with nothing set, nothing is exported."""
    if env.get("OTEL_SDK_DISABLED", "").strip().lower() == "true":
        return {s: False for s in SIGNALS}
    out = {}
    for s in SIGNALS:
        exporter = env.get(f"OTEL_{s.upper()}_EXPORTER")
        if exporter is not None:
            out[s] = exporter.strip().lower() not in ("", "none")
        else:
            out[s] = bool(env.get("OTEL_EXPORTER_OTLP_ENDPOINT") or env.get(f"OTEL_EXPORTER_OTLP_{s.upper()}_ENDPOINT"))
    return out


def asks_for_telemetry(env: Mapping[str, str]) -> bool:
    """Whether a process given this environment would export anything: Hearth itself, or Claude Code."""
    return any(requested(env).values()) or env.get("CLAUDE_CODE_ENABLE_TELEMETRY", "") not in ("", "0", "false")


def identity(env: Mapping[str, str], agent: str) -> dict:
    """What tells Claude Code's own telemetry for this agent from another's. Nothing, unless ``env`` asks for
    telemetry at all."""
    if not asks_for_telemetry(env):
        return {}
    mine = f"hearth.agent={urllib.parse.quote(agent, safe='')}"
    given = env.get("OTEL_RESOURCE_ATTRIBUTES", "").strip().strip(",")
    return {"OTEL_RESOURCE_ATTRIBUTES": f"{given},{mine}" if given else mine}


class Telemetry:
    """The keeper's telemetry. Made with no providers, it does nothing."""

    def __init__(self, *, tracer_provider=None, meter_provider=None, logger_provider=None,
                 problem: Optional[str] = None):
        self.problem = problem
        self._providers = [p for p in (tracer_provider, meter_provider, logger_provider) if p is not None]
        self._state: Callable[[], dict] = lambda: {"running": {}, "waiting": {}}
        self._log_handler = None
        self._tracer = tracer_provider.get_tracer("hearth") if tracer_provider is not None else None
        if tracer_provider is not None:
            from opentelemetry import trace
            from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
            self._trace, self._propagator = trace, TraceContextTextMapPropagator()
        self._meter = meter_provider.get_meter("hearth") if meter_provider is not None else None
        if self._meter is not None:
            m = self._meter
            self._delay = m.create_histogram("hearth.wake.delay", unit="s",
                                             description="How long after it was due a wake was shown to a turn")
            self._turns = m.create_counter("hearth.turns", unit="{turn}", description="Turns, by outcome")
            self._duration = m.create_histogram("hearth.turn.duration", unit="s", description="How long turns took")
            self._starts = m.create_counter("hearth.main.starts", unit="{try}",
                                            description="Tries at starting a main conversation, by outcome")
            m.create_observable_gauge("hearth.main.running", callbacks=[lambda _: self._observe("running")], unit="1",
                                      description="Whether an agent's main conversation is running")
            m.create_observable_gauge("hearth.wakes.waiting", callbacks=[lambda _: self._observe("waiting")],
                                      unit="{wake}", description="Wakes that are due and not yet done")
        if logger_provider is not None:
            self._log_handler = _LogExport(logger_provider.get_logger("hearth"))
            log.addHandler(self._log_handler)

    # Making one -----------------------------------------------------------------------------------

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Telemetry":
        """What the OTEL_* variables ask for. Asked for and impossible is a problem, never silence."""
        wanted = requested(env)
        service = env.get("OTEL_SERVICE_NAME") or DEFAULT_SERVICE
        if not any(wanted.values()):
            return cls()
        try:
            from opentelemetry.sdk.resources import Resource
        except ImportError:
            problem = "telemetry is configured, but the OpenTelemetry SDK is not installed (install hearth[otel])"
            log.error(problem)
            return cls(problem=problem)
        resource = Resource.create({"service.name": service})
        made, problems = {}, []
        for signal in SIGNALS:
            if not wanted[signal]:
                continue
            try:
                made[signal] = _provider(signal, env, resource)
            except _Unavailable as exc:
                problems.append(f"{signal}: {exc}")
        problem = "; ".join(problems) or None
        if problem:
            log.error("telemetry: %s", problem)
        return cls(tracer_provider=made.get("traces"), meter_provider=made.get("metrics"),
                   logger_provider=made.get("logs"), problem=problem)

    @property
    def enabled(self) -> bool:
        return bool(self._providers)

    def watch(self, state: Callable[[], dict]) -> None:
        """``state()`` returns {"running": {agent: n}, "waiting": {agent: n}}, read on the SDK's thread."""
        self._state = state

    def shutdown(self, timeout: float = SHUTDOWN_S) -> None:
        if self._log_handler is not None:
            log.removeHandler(self._log_handler)
        providers, self._providers = self._providers, []

        def flush() -> None:
            for p in providers:
                try:
                    p.shutdown()
                except Exception:   # a collector that is down costs signals, nothing else
                    pass
        t = threading.Thread(target=flush, name="hearth-telemetry-shutdown", daemon=True)
        t.start()
        t.join(timeout)

    # Spans and measurements -----------------------------------------------------------------------

    def _context(self, traceparent: Optional[str]):
        return self._propagator.extract({"traceparent": traceparent}) if traceparent else None

    def started(self, agent: str, ok: bool) -> None:
        if self._meter is not None:
            self._starts.add(1, {"hearth.agent": agent, "hearth.main.outcome": "running" if ok else "failed"})

    def turn(self, turn: sqlite3.Row, wakes: list) -> None:
        """A turn that has ended, with the wakes it was shown."""
        labels = {"hearth.agent": turn["agent"], "hearth.turn.outcome": turn["outcome"],
                  "hearth.turn.begun_by": turn["begun_by"]}
        if self._meter is not None:
            self._turns.add(1, labels)
            self._duration.record(turn["ended_at"] - turn["started_at"], labels)
            for w in wakes:
                self._delay.record(w["shown_at"] - (w["not_before"] or w["created_at"]),
                                   {"hearth.agent": w["agent"], "hearth.wake.source": w["source"]})
        if self._tracer is None:
            return
        from opentelemetry.trace import Link, Status, StatusCode
        raised_in = [self._trace.get_current_span(self._context(w["traceparent"])).get_span_context()
                     for w in wakes if w["traceparent"]]
        span = self._tracer.start_span(
            "hearth.turn", context=self._context(None), start_time=int(turn["started_at"] * 1e9),
            links=[Link(c) for c in raised_in if c.is_valid],
            attributes={**labels, "session.id": turn["session_id"], "prompt.id": turn["prompt_id"],
                        "hearth.wake.sources": sorted({w["source"] for w in wakes})})
        if turn["outcome"] == "failed":
            span.set_status(Status(StatusCode.ERROR))
        span.end(end_time=int(turn["ended_at"] * 1e9))

    def _observe(self, key: str) -> list:
        from opentelemetry.metrics import Observation
        try:
            return [Observation(n, {"hearth.agent": agent}) for agent, n in self._state()[key].items()]
        except Exception:
            log.exception("telemetry: reading Hearth's state for a measurement failed")
            return []


class _LogExport(logging.Handler):
    """Hands Hearth's own log lines to OpenTelemetry, which ties each to the trace it was written in."""

    def __init__(self, logger):
        super().__init__()
        self._logger = logger

    def emit(self, record: logging.LogRecord) -> None:
        from opentelemetry.logs import SeverityNumber
        try:
            self._logger.emit(timestamp=int(record.created * 1e9), severity_text=record.levelname,
                              severity_number=SeverityNumber(min(record.levelno // 10, 5) * 4 + 1),
                              body=record.getMessage(), exception=record.exc_info[1] if record.exc_info else None)
        except Exception:
            self.handleError(record)


class _Unavailable(Exception):
    pass


def _provider(signal: str, env: Mapping[str, str], resource):
    exporter = (env.get(f"OTEL_{signal.upper()}_EXPORTER") or "otlp").strip().lower()
    if "," in exporter:
        raise _Unavailable(f"only one exporter per signal is supported, not {exporter!r}")
    protocol = (env.get(f"OTEL_EXPORTER_OTLP_{signal.upper()}_PROTOCOL")
                or env.get("OTEL_EXPORTER_OTLP_PROTOCOL") or "http/protobuf").strip().lower()
    if exporter not in ("otlp", "console"):
        raise _Unavailable(f"exporter {exporter!r} is not supported (use otlp or console)")
    if exporter == "otlp" and protocol not in ("http/protobuf",):
        raise _Unavailable(f"OTLP protocol {protocol!r} is not supported (use http/protobuf)")
    try:
        if signal == "traces":
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
            if exporter == "otlp":
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter as Exp
            else:
                Exp = ConsoleSpanExporter
            provider = TracerProvider(resource=resource)
            provider.add_span_processor(BatchSpanProcessor(Exp()))
            return provider
        if signal == "metrics":
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import ConsoleMetricExporter, PeriodicExportingMetricReader
            if exporter == "otlp":
                from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter as Exp
            else:
                Exp = ConsoleMetricExporter
            return MeterProvider(resource=resource, metric_readers=[PeriodicExportingMetricReader(Exp())])
        from opentelemetry.sdk.logs import LoggerProvider
        from opentelemetry.sdk.logs.export import BatchLogRecordProcessor, ConsoleLogRecordExporter
        if exporter == "otlp":
            from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter as Exp
        else:
            Exp = ConsoleLogRecordExporter
        provider = LoggerProvider(resource=resource)
        provider.add_log_record_processor(BatchLogRecordProcessor(Exp()))
        return provider
    except ImportError as exc:
        raise _Unavailable(f"the {exporter} exporter is not installed ({exc.name}); install hearth[otel]") from None
