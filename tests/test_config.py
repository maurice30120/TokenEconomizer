"""Config: from_args maps the kept flags onto the three mechanism switches."""
from types import SimpleNamespace

from tokeneconomizer import EconomizerConfig
from tokeneconomizer.config import (InjectionConfig, CodeMemoryConfig, SpiralConfig,
                                    ToolingConfig)


def test_defaults_all_off():
    cfg = EconomizerConfig()
    assert cfg.injection.enabled is False
    assert cfg.tooling.enabled is False
    assert cfg.spiral.enabled is False


def test_from_args_generic_trimech():
    args = SimpleNamespace(
        inject=True, propose_every=5,
        untool_evidence=3, untool_evidence_reaudit=12, untool_judge=True,
        spiral_guard=True, spiral_judge=True, spiral_nudge=True)
    cfg = EconomizerConfig.from_args(args)
    assert cfg.injection.enabled and cfg.injection.propose_every == 5
    assert cfg.tooling.evidence == 3 and cfg.tooling.judge is True
    assert cfg.tooling.enabled is True
    assert cfg.spiral.guard and cfg.spiral.judge and cfg.spiral.nudge
    assert cfg.spiral.enabled is True


def test_from_args_codex():
    args = SimpleNamespace(codex_untool=True, codex_spiral=True)
    cfg = EconomizerConfig.from_args(args)
    assert cfg.tooling.codex_untool is True and cfg.tooling.enabled is True
    assert cfg.spiral.codex_spiral is True and cfg.spiral.enabled is True
    assert cfg.injection.enabled is False


def test_propose_every_defaults_when_zero():
    args = SimpleNamespace(inject=True, propose_every=0)
    cfg = EconomizerConfig.from_args(args)
    assert cfg.injection.propose_every == InjectionConfig.propose_every


def test_from_args_maps_the_code_memory_settings_and_no_representation():
    """Code Memory's settings are the allowance and the cadence, and nothing else (#192): there is one
    representation, so no argument can name another one -- a `--code-memory-variant` a stale command
    line still passes is not read, and the config object carries no field to hold it."""
    assert not hasattr(CodeMemoryConfig(), "variant")
    cfg = EconomizerConfig.from_args(SimpleNamespace(code_memory=True, code_memory_variant="C"))
    assert (cfg.code_memory.enabled, cfg.code_memory.max_cards, cfg.code_memory.max_tokens) == (
        True, CodeMemoryConfig.max_cards, CodeMemoryConfig.max_tokens)
    assert not hasattr(cfg.code_memory, "variant")


def test_partial_args_default_off():
    # A sparse args object must not crash: unknown attrs default off.
    cfg = EconomizerConfig.from_args(SimpleNamespace())
    assert not cfg.injection.enabled and not cfg.tooling.enabled and not cfg.spiral.enabled
