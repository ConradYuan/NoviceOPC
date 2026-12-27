"""OPC engine options as a JSON recipe: every field of :class:`OPCOptions`, readable by the CLI and the GUI.

The file is one JSON object with an optional ``version`` (must be ``1``), ``stages`` and the six option sections
``fragments``, ``mrc``, ``rule``, ``model``, ``inverse`` and ``sraf``. Any section or field left out keeps the engine
default, so a short file only states what it changes. Unknown keys, wrong types and out-of-range values are refused
with the accepted names -- a typo must not quietly run the defaults.

This is the single description of the correction: :func:`read_opc_config` builds the :class:`OPCOptions` the kernel
takes, and :func:`opc_options_to_dict` writes the options actually used back into reports.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

from ..kernel.opc.common import (
    FragmentOptions,
    ModelOptions,
    MRCOptions,
    OPCOptions,
    RuleOptions,
    SRAFOptions,
)
from .ilt import ILT_DEFAULTS, IltOptions, default_opc_options

CONFIG_VERSION = 1
MAIN_STAGES = ("rule", "model", "inverse")
STAGES = ("sraf",) + MAIN_STAGES
SECTIONS = ("fragments", "mrc", "rule", "model", "inverse", "sraf")


# ------------------------------------------------------------------------------------------------ serialisation
def _plain(value: object) -> object:
    """JSON-safe copy: tuples become lists, everything else is already a JSON scalar."""
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    return value


def _section_dict(dataclass_instance: Any) -> dict[str, object]:
    return {f.name: _plain(getattr(dataclass_instance, f.name)) for f in fields(dataclass_instance)}


def opc_options_to_dict(options: OPCOptions) -> dict[str, object]:
    """The complete options (defaults included) as a JSON-friendly dict, without the progress callback."""
    out: dict[str, object] = {"version": CONFIG_VERSION, "stages": list(options.stages)}
    for name in SECTIONS:
        out[name] = _section_dict(getattr(options, name))
    return out


def default_opc_config() -> dict[str, object]:
    """The default options as a config dict: a starting point for a recipe and the ``--print-defaults`` template."""
    return opc_options_to_dict(default_opc_options())


def default_opc_config_text() -> str:
    return json.dumps(default_opc_config(), indent=2) + "\n"


def write_opc_config(path: str | Path, options: OPCOptions) -> None:
    Path(path).write_text(json.dumps(opc_options_to_dict(options), indent=2) + "\n", encoding="utf-8")


# ------------------------------------------------------------------------------------------------ reading
def read_opc_config(path: str | Path) -> OPCOptions:
    """Read a JSON config file into :class:`OPCOptions`; raises ``ValueError`` with the offending key on any error."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read: {exc}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    return parse_opc_config(raw)


def parse_opc_config(raw: object) -> OPCOptions:
    """Validate a decoded config object and build the :class:`OPCOptions` it describes."""
    data = _object(raw, "config")
    accepted = ("version", "stages", *SECTIONS)
    unknown = sorted(k for k in data if k not in accepted)
    if unknown:
        raise ValueError(f"unknown top-level key(s) {', '.join(unknown)}; accepted: {', '.join(accepted)}")
    if "version" in data:
        version = data["version"]
        if isinstance(version, bool) or not isinstance(version, int) or version != CONFIG_VERSION:
            raise ValueError(f"version: unsupported version {version!r}; this build reads version {CONFIG_VERSION}")
    stages = _stages(data["stages"]) if "stages" in data else ("model",)
    return OPCOptions(
        stages=stages,
        fragments=_parse_fragments(data["fragments"]) if "fragments" in data else FragmentOptions(),
        mrc=_parse_mrc(data["mrc"]) if "mrc" in data else MRCOptions(),
        rule=_parse_rule(data["rule"]) if "rule" in data else RuleOptions(),
        model=_parse_model(data["model"]) if "model" in data else ModelOptions(),
        inverse=_parse_inverse(data["inverse"]) if "inverse" in data else replace(ILT_DEFAULTS),
        sraf=_parse_sraf(data["sraf"]) if "sraf" in data else SRAFOptions(),
    )


# ------------------------------------------------------------------------------------------------ primitives
def _object(raw: object, label: str) -> dict[str, object]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{label}: expected a JSON object, got {type(raw).__name__}")
    out: dict[str, object] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            raise ValueError(f"{label}: object keys must be strings")
        out[key] = value
    return out


def _fields(section: dict[str, object], name: str, allowed: tuple[str, ...]) -> None:
    unknown = sorted(k for k in section if k not in allowed)
    if unknown:
        raise ValueError(f"{name}: unknown field(s) {', '.join(unknown)}; accepted: {', '.join(allowed)}")


def _section(raw: object, name: str, allowed: tuple[str, ...]) -> dict[str, object]:
    section = _object(raw, name)
    _fields(section, name, allowed)
    return section


def _number(label: str, value: object, *, minimum: float | None = None, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label}: expected a number, got {value!r}")
    x = float(value)
    if not math.isfinite(x):
        raise ValueError(f"{label}: must be a finite number")
    if positive and not x > 0.0:
        raise ValueError(f"{label}: must be greater than 0 (got {x:g})")
    if minimum is not None and x < minimum:
        raise ValueError(f"{label}: must be at least {minimum:g} (got {x:g})")
    return x


def _integer(label: str, value: object, *, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label}: expected an integer, got {value!r}")
    if value < minimum:
        raise ValueError(f"{label}: must be at least {minimum} (got {value})")
    return value


def _optional_integer(label: str, value: object, *, minimum: int = 0) -> int | None:
    if value is None:
        return None
    return _integer(label, value, minimum=minimum)


def _boolean(label: str, value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{label}: expected true or false, got {value!r}")
    return value


def _choice(label: str, value: object, choices: tuple[str, ...]) -> str:
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{label}: expected one of {', '.join(choices)}, got {value!r}")
    return value


def _stages(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError('stages: expected a list such as ["model"] or ["sraf", "model"]')
    items: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in STAGES:
            raise ValueError(f"stages: unknown stage {item!r}; accepted: {', '.join(STAGES)}")
        if item in items:
            raise ValueError(f"stages: {item!r} appears more than once")
        items.append(item)
    main = [s for s in items if s in MAIN_STAGES]
    if len(main) != 1:
        raise ValueError("stages: needs exactly one of rule, model, inverse")
    return ("sraf", main[0]) if "sraf" in items else (main[0],)


def _bias_table(value: object) -> list[tuple[float, float]]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"rule.bias_table: expected a list of [space_nm, bias_nm] pairs, got {value!r}")
    if not value:
        raise ValueError("rule.bias_table: needs at least one [space_nm, bias_nm] pair")
    table: list[tuple[float, float]] = []
    last = -math.inf
    for i, item in enumerate(value):
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError(f"rule.bias_table[{i}]: expected [space_nm, bias_nm], got {item!r}")
        space = _number(f"rule.bias_table[{i}][0]", item[0], minimum=0.0)
        bias = _number(f"rule.bias_table[{i}][1]", item[1])
        if space <= last:
            raise ValueError(f"rule.bias_table[{i}]: spaces must increase strictly "
                             f"(got {space:g} after {last:g})")
        last = space
        table.append((space, bias))
    return table


# ------------------------------------------------------------------------------------------------ sections
def _parse_fragments(raw: object) -> FragmentOptions:
    sec = _section(raw, "fragments", tuple(f.name for f in fields(FragmentOptions)))
    d = FragmentOptions()
    out = FragmentOptions(
        max_len=_number("fragments.max_len", sec.get("max_len", d.max_len), positive=True),
        min_len=_number("fragments.min_len", sec.get("min_len", d.min_len), positive=True),
        corner_len=_number("fragments.corner_len", sec.get("corner_len", d.corner_len), minimum=0.0),
        lineend_max=_number("fragments.lineend_max", sec.get("lineend_max", d.lineend_max), minimum=0.0),
    )
    if out.max_len < out.min_len:
        raise ValueError(f"fragments.max_len ({out.max_len:g}) must be at least "
                         f"fragments.min_len ({out.min_len:g})")
    return out


def _parse_mrc(raw: object) -> MRCOptions:
    sec = _section(raw, "mrc", tuple(f.name for f in fields(MRCOptions)))
    d = MRCOptions()
    return MRCOptions(
        grid=_number("mrc.grid", sec.get("grid", d.grid), minimum=0.0),
        max_bias=_number("mrc.max_bias", sec.get("max_bias", d.max_bias), minimum=0.0),
        max_step=_number("mrc.max_step", sec.get("max_step", d.max_step), minimum=0.0),
        min_step=_number("mrc.min_step", sec.get("min_step", d.min_step), minimum=0.0),
        max_jog=_number("mrc.max_jog", sec.get("max_jog", d.max_jog), minimum=0.0),
        min_width=_number("mrc.min_width", sec.get("min_width", d.min_width), minimum=0.0),
        min_space=_number("mrc.min_space", sec.get("min_space", d.min_space), minimum=0.0),
    )


def _parse_rule(raw: object) -> RuleOptions:
    sec = _section(raw, "rule", tuple(f.name for f in fields(RuleOptions)))
    d = RuleOptions()
    return RuleOptions(
        bias_table=_bias_table(sec.get("bias_table", d.bias_table)),
        serif=_number("rule.serif", sec.get("serif", d.serif), minimum=0.0),
        notch=_number("rule.notch", sec.get("notch", d.notch), minimum=0.0),
        hammer_ext=_number("rule.hammer_ext", sec.get("hammer_ext", d.hammer_ext), minimum=0.0),
        hammer_wing=_number("rule.hammer_wing", sec.get("hammer_wing", d.hammer_wing), minimum=0.0),
        hammer_len=_number("rule.hammer_len", sec.get("hammer_len", d.hammer_len), minimum=0.0),
        contact_bias=_number("rule.contact_bias", sec.get("contact_bias", d.contact_bias)),
        contact_max=_number("rule.contact_max", sec.get("contact_max", d.contact_max), minimum=0.0),
        max_space=_number("rule.max_space", sec.get("max_space", d.max_space), positive=True),
    )


def _parse_model(raw: object) -> ModelOptions:
    sec = _section(raw, "model", tuple(f.name for f in fields(ModelOptions)))
    d = ModelOptions()
    init_from_rule = _boolean("model.init_from_rule", sec.get("init_from_rule", d.init_from_rule))
    if init_from_rule:
        raise ValueError("model.init_from_rule: not implemented by the vendored engine (the field exists in "
                         "ModelOptions but no stage reads it); keep it false")
    return ModelOptions(
        max_iter=_integer("model.max_iter", sec.get("max_iter", d.max_iter), minimum=1),
        gain=_number("model.gain", sec.get("gain", d.gain), positive=True),
        tol=_number("model.tol", sec.get("tol", d.tol), minimum=0.0),
        search=_number("model.search", sec.get("search", d.search), positive=True),
        init_from_rule=init_from_rule,
    )


def _parse_inverse(raw: object) -> IltOptions:
    sec = _section(raw, "inverse", tuple(f.name for f in fields(IltOptions)))
    d = ILT_DEFAULTS
    return IltOptions(
        pixel=_number("inverse.pixel", sec.get("pixel", d.pixel), positive=True),
        iterations=_integer("inverse.iterations", sec.get("iterations", d.iterations), minimum=1),
        step=_number("inverse.step", sec.get("step", d.step), positive=True),
        steepness=_number("inverse.steepness", sec.get("steepness", d.steepness), positive=True),
        gamma_binary=_number("inverse.gamma_binary", sec.get("gamma_binary", d.gamma_binary), minimum=0.0),
        tv=_number("inverse.tv", sec.get("tv", d.tv), minimum=0.0),
        min_feature=_number("inverse.min_feature", sec.get("min_feature", d.min_feature), minimum=0.0),
        manhattan=_boolean("inverse.manhattan", sec.get("manhattan", d.manhattan)),
        simplify=_number("inverse.simplify", sec.get("simplify", d.simplify), minimum=0.0),
        init=_choice("inverse.init", sec.get("init", d.init), ("target", "blurred")),
        tol=_number("inverse.tol", sec.get("tol", d.tol), minimum=0.0),
    )


def _parse_sraf(raw: object) -> SRAFOptions:
    sec = _section(raw, "sraf", tuple(f.name for f in fields(SRAFOptions)))
    d = SRAFOptions()
    return SRAFOptions(
        width=_number("sraf.width", sec.get("width", d.width), positive=True),
        distance=_number("sraf.distance", sec.get("distance", d.distance), minimum=0.0),
        pitch=_number("sraf.pitch", sec.get("pitch", d.pitch), positive=True),
        max_bars=_integer("sraf.max_bars", sec.get("max_bars", d.max_bars), minimum=1),
        min_space=_number("sraf.min_space", sec.get("min_space", d.min_space), minimum=0.0),
        clearance=_number("sraf.clearance", sec.get("clearance", d.clearance), minimum=0.0),
        inset=_number("sraf.inset", sec.get("inset", d.inset), minimum=0.0),
        min_edge=_number("sraf.min_edge", sec.get("min_edge", d.min_edge), minimum=0.0),
        min_width=_number("sraf.min_width", sec.get("min_width", d.min_width), positive=True),
        check_print=_boolean("sraf.check_print", sec.get("check_print", d.check_print)),
        layer_datatype=_optional_integer("sraf.layer_datatype",
                                         sec.get("layer_datatype", d.layer_datatype), minimum=0),
    )
