"""Configuration defaults and validation shared by the dialog and storage."""

from dataclasses import dataclass, fields
from decimal import Decimal, InvalidOperation
from math import isfinite

HOST = "www.google.com"
APP_ID = "io.github.thalys.MonitorConexao"
APP_NAME = "It’s Me — Monitor de Conexão"
APP_STORAGE_NAME = "Monitor de conexão"
MIN_INTERVAL_MS = 100
MIN_OPACITY = 20
MAX_OPACITY = 100


@dataclass(frozen=True)
class Settings:
    interval_ms: float = 1000
    interval_unit: str = "s"
    spike_ms: float = 50
    failure_count: int = 3
    opacity: int = 85
    shortcut: str = "Ctrl+Alt+G"


DEFAULTS = Settings()


def number(value):
    try:
        parsed = Decimal(str(value).strip().replace(",", "."))
        if not parsed.is_finite() or not isfinite(float(parsed)):
            raise ValueError
        return parsed
    except (InvalidOperation, OverflowError, ValueError) as error:
        raise ValueError("Digite um número válido.") from error


def interval_ms(value, unit):
    if unit not in ("ms", "s"):
        raise ValueError("Escolha ms ou s.")
    duration = number(value) * (1000 if unit == "s" else 1)
    if duration < MIN_INTERVAL_MS or not isfinite(float(duration)):
        raise ValueError("O intervalo mínimo é de 100 ms (0,1 s).")
    return float(duration)


def spike_ms(value):
    threshold = number(value)
    if float(threshold) <= 0:
        raise ValueError("Digite um limiar maior que 0 ms.")
    return float(threshold)


def integer(value, minimum, maximum=None):
    parsed = number(value)
    if parsed != parsed.to_integral_value() or parsed < minimum:
        raise ValueError(f"Digite um número inteiro a partir de {minimum}.")
    if maximum is not None and parsed > maximum:
        raise ValueError(f"Digite um número inteiro entre {minimum} e {maximum}.")
    return int(parsed)


def load_settings(storage, normalize_shortcut):
    readers = {
        "interval_ms": lambda value: interval_ms(value, "ms"),
        "interval_unit": lambda value: value if value in ("s", "ms") else DEFAULTS.interval_unit,
        "spike_ms": spike_ms,
        "failure_count": lambda value: integer(value, 1),
        "opacity": lambda value: integer(value, MIN_OPACITY, MAX_OPACITY),
        "shortcut": normalize_shortcut,
    }
    values = {}
    for field in fields(Settings):
        fallback = getattr(DEFAULTS, field.name)
        try:
            values[field.name] = readers[field.name](storage.value(field.name, fallback))
        except (TypeError, ValueError):
            values[field.name] = fallback
    return Settings(**values)


def store_settings(storage, settings):
    for field in fields(Settings):
        storage.setValue(field.name, str(getattr(settings, field.name)))
    storage.sync()
