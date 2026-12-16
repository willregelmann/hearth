"""What the keeper exports (docs/interfaces/TELEMETRY.md), read back from the SDK's in-memory exporters."""
import builtins
import threading
import time

import pytest
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from conftest import SECRET_REPLY, agent, hearth, main_session, quiet, register, wait_until
from hearth import keep
from hearth import telemetry as tel
from hearth.db import opened, transaction

TRACE = "0af7651916cd43dd8448eb211c80319c"


class Signals:
    def __init__(self):
        self.spans_out, self.reader = InMemorySpanExporter(), InMemoryMetricReader()
        tracer = TracerProvider()
        tracer.add_span_processor(SimpleSpanProcessor(self.spans_out))
        self.telemetry = tel.Telemetry(tracer_provider=tracer, meter_provider=MeterProvider(metric_readers=[self.reader]))

    def points(self) -> dict:
        data = self.reader.get_metrics_data()
        return {m.name: [(dict(p.attributes), getattr(p, "value", None)) for p in m.data.data_points]
                for r in data.resource_metrics for s in r.scope_metrics for m in s.metrics}


@pytest.fixture
def signals(home):
    signals, stop = Signals(), threading.Event()
    thread = threading.Thread(target=keep.Keeper(home, home.config(), telemetry=signals.telemetry).run, args=(stop,))
    thread.start()
    yield signals
    stop.set()
    thread.join()


def test_a_turns_span_links_to_the_trace_each_wake_it_was_shown_was_raised_in(home, root, fake, signals):
    register(home, root)
    main_session(home)
    hearth(home, "wake", "--agent", "ash", "--source", "ci", "--note", "PRIVATE-NOTE",
           env={"TRACEPARENT": f"00-{TRACE}-b7ad6b7169203331-01"})
    [span] = wait_until(signals.spans_out.get_finished_spans, "the turn's span")
    assert [f"{link.context.trace_id:032x}" for link in span.links] == [TRACE]
    assert (span.attributes["hearth.agent"], span.attributes["hearth.turn.outcome"]) == ("ash", "finished")
    points = signals.points()
    assert points["hearth.turns"] == [({"hearth.agent": "ash", "hearth.turn.outcome": "finished",
                                        "hearth.turn.begun_by": "wake"}, 1)]
    assert points["hearth.main.running"] == [({"hearth.agent": "ash"}, 1)]
    exported = span.to_json() + str(points)
    assert "PRIVATE-NOTE" not in exported and SECRET_REPLY not in exported


def test_a_collector_that_is_down_costs_signals_and_stopping_is_bounded(home, root, fake):
    register(home, root)
    telemetry, stop = tel.Telemetry.from_env({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:9"}), threading.Event()
    assert telemetry.enabled and telemetry.problem is None
    thread = threading.Thread(target=keep.Keeper(home, home.config(), telemetry=telemetry).run, args=(stop,))
    thread.start()
    main_session(home)
    stop.set()
    thread.join()
    began = time.monotonic()
    telemetry.shutdown()
    assert time.monotonic() - began < tel.SHUTDOWN_S + 2


def test_the_keepers_log_is_exported_tied_to_the_trace_it_was_written_in():
    exported, tracer, logs = InMemoryLogRecordExporter(), TracerProvider(), LoggerProvider()
    logs.add_log_record_processor(SimpleLogRecordProcessor(exported))
    telemetry = tel.Telemetry(tracer_provider=tracer, logger_provider=logs)
    try:
        with tracer.get_tracer("test").start_as_current_span("turn") as span:
            tel.log.error("agent %s is not running", "ash")
    finally:
        telemetry.shutdown()
    [record] = [r.log_record for r in exported.get_finished_logs()]
    assert (record.body, record.severity_number.name) == ("agent ash is not running", "ERROR")
    assert record.trace_id == span.get_span_context().trace_id


def test_only_the_standard_variables_ask_for_telemetry():
    assert not any(tel.requested({}).values())
    asked = tel.requested({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://x", "OTEL_LOGS_EXPORTER": "none"})
    assert asked == {"traces": True, "metrics": True, "logs": False}


def test_telemetry_asked_for_but_impossible_is_reported_never_silent(monkeypatch):
    grpc = tel.Telemetry.from_env({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://x", "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc"})
    assert "grpc" in grpc.problem
    real = builtins.__import__

    def no_sdk(name, *args, **kwargs):
        if name.startswith("opentelemetry.sdk"):
            raise ImportError(name)
        return real(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", no_sdk)
    missing = tel.Telemetry.from_env({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://x"})
    assert not missing.enabled and "not installed" in missing.problem


def test_claude_codes_telemetry_says_which_agent_it_is_about_only_when_asked_for(home, root, fake):

    register(home, root, "ash", "[env]", 'CLAUDE_CODE_ENABLE_TELEMETRY = "1"')
    register(home, root, "wren")
    agent(home, "ash")
    agent(home, "wren")
    ash, wren = (s["settings"]["env"] for s in fake.starts)
    assert ash["OTEL_RESOURCE_ATTRIBUTES"] == "hearth.agent=ash" and "OTEL_RESOURCE_ATTRIBUTES" not in wren


def test_a_turn_recorded_later_than_it_ended_is_still_exported_once(home, root, fake, signals):
    register(home, root)
    session = main_session(home)
    fake.set("hold")
    fake.type(session, "hello")
    wait_until(fake.prompts, "the turn to start")
    with opened(home) as conn, transaction(conn):       # so that the hook has to wait to record its end
        fake.unset("hold")
        quiet(1.5)
    wait_until(signals.spans_out.get_finished_spans, "the turn's span")
    quiet()
    assert len(signals.spans_out.get_finished_spans()) == 1
