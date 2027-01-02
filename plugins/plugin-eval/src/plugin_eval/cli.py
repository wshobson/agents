"""Typer CLI for plugin-eval."""

from __future__ import annotations

import io
import os
import secrets
import shutil
import sys
from pathlib import Path

import typer
from rich.console import Console

from plugin_eval.calibration import (
    DEFAULT_FLOOR,
    CalibrationError,
    CalibrationGate,
    CalibrationRun,
    format_report,
)
from plugin_eval.engine import EvalEngine
from plugin_eval.layers.judge import CALLS_PER_JUDGE
from plugin_eval.models import MAX_JUDGES, Depth, EvalConfig
from plugin_eval.reporter import Reporter

app = typer.Typer(
    name="plugin-eval",
    help="Evaluate Claude Code plugins and skills.",
    add_completion=False,
)
console = Console()
stderr_console = Console(stderr=True)


@app.callback()
def _utf8_output() -> None:
    # Windows defaults redirected output to cp1252, which can't encode the report.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors=stream.errors)


EXPERIMENTAL_NOTE = (
    "note: the judge and Monte Carlo layers are experimental and not validated "
    "against human labels; see evals/README.md"
)

JUDGES_HELP = (
    f"Number of LLM judge runs to average per skill. Each one makes {CALLS_PER_JUDGE} model calls, "
    f"so N judges cost {CALLS_PER_JUDGE} x N calls"
)


def _detect_target(path: Path) -> str:
    """Return 'skill' if SKILL.md exists, 'plugin' if .claude-plugin/ exists, else 'unknown'."""
    if (path / "SKILL.md").exists():
        return "skill"
    if (path / ".claude-plugin").exists():
        return "plugin"
    return "unknown"


def _refuse(message: object, code: int = 2) -> typer.Exit:
    """Print an error as plain text (it may quote file content) and return the exit."""
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(code=code)


def _run_score(
    path: Path,
    depth: Depth,
    output: str,
    verbose: bool,
    concurrency: int,
    threshold: float | None,
    judges: int = 1,
    calibration: CalibrationGate | None = None,
) -> int:
    """Core scoring logic; returns exit code."""
    if not path.exists():
        console.print(f"[red]Error: Path does not exist: {path}[/red]")
        raise typer.Exit(code=2)

    config = EvalConfig(
        depth=depth,
        output_format=output,
        verbose=verbose,
        concurrency=concurrency,
        judges=judges,
    )
    try:
        engine = EvalEngine(config, calibration)
    except CalibrationError as exc:
        raise _refuse(exc) from exc

    target = _detect_target(path)
    if calibration is not None and (target == "plugin" or depth == Depth.QUICK):
        typer.echo("note: --calibration has no effect here; only the static layer runs", err=True)
    if judges > 1:
        if target == "plugin" or depth == Depth.QUICK:
            typer.echo("note: --judges has no effect here; only the static layer runs", err=True)
        else:
            typer.echo(
                f"note: {judges} judges make {judges * CALLS_PER_JUDGE} judge model calls "
                f"({CALLS_PER_JUDGE} each)",
                err=True,
            )
    if target == "skill":
        if depth != Depth.QUICK:
            typer.echo(EXPERIMENTAL_NOTE, err=True)
        result = engine.evaluate_skill(path)
    elif target == "plugin":
        if depth != Depth.QUICK:
            stderr_console.print(
                f"[yellow]warning:[/yellow] plugin-level evaluation only runs the "
                f"static layer; judge and Monte Carlo layers require per-skill "
                f"evaluation. Requested depth [bold]{depth.value}[/bold] will be "
                f"served from the static layer only — confidence label will be "
                f"[bold]Estimated[/bold] regardless. To use the deeper layers, "
                f"point at an individual skill directory."
            )
        result = engine.evaluate_plugin(path)
    else:
        # Attempt skill evaluation as fallback
        result = engine.evaluate_skill(path)

    reporter = Reporter()
    if output == "json":
        typer.echo(reporter.to_json(result))
    elif output == "html":
        typer.echo(reporter.to_html(result))
    else:
        # Default: markdown
        typer.echo(reporter.to_markdown(result))

    judge_layer = next((lr for lr in result.layers if lr.layer == "judge"), None)
    if judge_layer is not None:
        unmeasured = judge_layer.metadata.get("unmeasured") or []
        if unmeasured:
            stderr_console.print(
                f"[yellow]warning:[/yellow] LLM judge could not measure "
                f"{', '.join(unmeasured)}; composite computed from the remaining "
                f"layers. Check that claude-agent-sdk is installed and a model is "
                f"configured (run with --verbose for details)."
            )
        panel = judge_layer.metadata.get("judges") or {}
        partial = [
            f"{dim} ({summary['answered']} of {panel['requested']})"
            for dim, summary in panel.get("dimensions", {}).items()
            if 0 < summary["answered"] < panel["requested"]
        ]
        if partial:
            stderr_console.print(
                f"[yellow]warning:[/yellow] some judges gave no usable score for "
                f"{', '.join(partial)}; those means cover only the judges that answered."
            )
        gate = judge_layer.metadata.get("calibration") or {}
        withheld = [
            f"{dim} ({gate['dimensions'][dim]['status']})" for dim in gate.get("withheld", [])
        ]
        if withheld:
            stderr_console.print(
                f"[yellow]warning:[/yellow] judge scores left out of the composite for "
                f"{', '.join(withheld)}; only calibrated scores count."
            )

    if (
        threshold is not None
        and result.composite is not None
        and result.composite.score < threshold
    ):
        return 1

    return 0


@app.command()
def score(
    path: Path = typer.Argument(..., help="Plugin or skill directory to evaluate"),  # noqa: B008
    depth: Depth = typer.Option(Depth.STANDARD, help="Evaluation depth"),  # noqa: B008
    output: str = typer.Option("markdown", help="Output format: json|markdown|html"),  # noqa: B008
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose output"),  # noqa: B008
    concurrency: int = typer.Option(4, help="Max concurrent LLM calls"),  # noqa: B008
    threshold: float | None = typer.Option(  # noqa: B008
        None, help="Minimum score threshold; exit code 1 if below"
    ),
    judges: int = typer.Option(1, min=1, max=MAX_JUDGES, help=JUDGES_HELP),  # noqa: B008
    calibration: Path | None = typer.Option(  # noqa: B008
        None, help="Report from `calibrate`; judge scores it doesn't support are left out"
    ),
    calibration_floor: float | None = typer.Option(  # noqa: B008
        None,
        help="Lowest 95% lower bound of judge-human agreement to accept, with --calibration "
        f"(default {DEFAULT_FLOOR})",
    ),
) -> None:
    """Evaluate a plugin or skill directory and report its quality score."""
    gate = None
    if calibration is not None:
        floor = DEFAULT_FLOOR if calibration_floor is None else calibration_floor
        try:
            gate = CalibrationGate.load(calibration, floor)
        except CalibrationError as exc:
            raise _refuse(exc) from exc
    elif calibration_floor is not None:
        raise _refuse("--calibration-floor needs --calibration")
    exit_code = _run_score(path, depth, output, verbose, concurrency, threshold, judges, gate)
    if exit_code != 0:
        raise typer.Exit(code=exit_code)


@app.command()
def certify(
    path: Path = typer.Argument(..., help="Plugin or skill directory to certify"),  # noqa: B008
    output: str = typer.Option("markdown", help="Output format: json|markdown|html"),  # noqa: B008
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose output"),  # noqa: B008
    concurrency: int = typer.Option(4, help="Max concurrent LLM calls"),  # noqa: B008
    threshold: float | None = typer.Option(None, help="Minimum score threshold"),  # noqa: B008
    judges: int = typer.Option(1, min=1, max=MAX_JUDGES, help=JUDGES_HELP),  # noqa: B008
) -> None:
    """Certify a plugin or skill (runs at deep depth)."""
    exit_code = _run_score(path, Depth.DEEP, output, verbose, concurrency, threshold, judges)
    if exit_code != 0:
        raise typer.Exit(code=exit_code)


def _writable_target(path: Path) -> Path | None:
    """The file that _replace_text can write for this path, or None. Follows symlinks."""
    try:
        target = path.resolve()
    except (OSError, RuntimeError):  # a symlink loop, before Python 3.13
        return None
    if target.is_symlink():  # a loop too: later versions return the path unresolved
        return None
    if target.exists() and not (target.is_file() and os.access(target, os.W_OK)):
        return None
    if not (target.parent.is_dir() and os.access(target.parent, os.W_OK | os.X_OK)):
        return None
    return target


def _replace_text(target: Path, text: str) -> None:
    """Write a file in one step, so an interrupted run leaves the old one complete."""
    draft = target.with_name(f".{target.name}.{secrets.token_hex(8)}.tmp")
    # "x" never opens a file or symlink that someone else put there.
    file = draft.open("x", encoding="utf-8")
    try:
        with file:
            # Before writing, so a private report's text is never in a readable draft.
            if target.exists():
                shutil.copymode(target, draft)
            file.write(text)
        draft.replace(target)
    finally:
        draft.unlink(missing_ok=True)


@app.command()
def calibrate(
    labels: Path = typer.Argument(..., help="JSON file of human-reviewed labels"),  # noqa: B008
    report: Path = typer.Option(..., help="Where to write the calibration report"),  # noqa: B008
    judges: int = typer.Option(1, min=1, max=MAX_JUDGES, help=JUDGES_HELP),  # noqa: B008
    concurrency: int = typer.Option(4, min=1, max=20, help="Max concurrent LLM calls"),  # noqa: B008
) -> None:
    """Compare the LLM judge with human labels and write a report for `score --calibration`."""
    # Find an unusable report path now, not after paying for the model calls.
    # Later steps use this target, so a symlink changed during the calls has no effect.
    target = _writable_target(report)
    if target is None:
        raise _refuse(f"can't write a report to {report}")
    # samefile also catches hard links and, where case doesn't matter, LABELS.json.
    if target.exists() and labels.exists() and target.samefile(labels):
        raise _refuse("--report would overwrite the label file")
    try:
        run = CalibrationRun.prepare(labels)
    except CalibrationError as exc:
        raise _refuse(exc) from exc

    skills = len(run.skills)
    typer.echo(
        f"note: {skills} skill(s) x {judges} judge(s) make "
        f"{skills * judges * CALLS_PER_JUDGE} judge model calls",
        err=True,
    )
    try:
        result = run.execute(judges, concurrency)
    except CalibrationError as exc:
        raise _refuse(exc, code=1) from exc
    typer.echo(format_report(result))
    try:
        _replace_text(target, result.model_dump_json(indent=2) + "\n")
    except OSError as exc:
        raise _refuse(f"can't write the report to {report}: {exc}", code=1) from exc

    partial = sum(0 < r.judges_answered < judges for r in result.results)
    if partial:
        typer.echo(
            f"warning: for {partial} label(s) some judges gave no usable score; those means "
            "cover only the judges that answered",
            err=True,
        )


@app.command()
def init(
    corpus_source: Path = typer.Argument(..., help="Path to plugins directory to index as corpus"),  # noqa: B008
    corpus_dir: Path = typer.Option(  # noqa: B008
        Path.home() / ".plugineval" / "corpus",  # noqa: B008
        help="Where to store corpus index",  # noqa: B008
    ),
) -> None:
    """Initialize corpus from a plugin directory."""
    if not corpus_source.exists():
        console.print(f"[red]Error: Source path does not exist: {corpus_source}[/red]")
        raise typer.Exit(code=2)
    from plugin_eval.corpus import Corpus  # lazy import — Task 10

    corpus = Corpus.init_from_source(corpus_source, corpus_dir)
    console.print(f"[green]Corpus initialized with {corpus.size} skills at {corpus_dir}[/green]")


@app.command()
def compare(
    skill_a: Path = typer.Argument(..., help="First skill directory"),  # noqa: B008
    skill_b: Path = typer.Argument(..., help="Second skill directory"),  # noqa: B008
    depth: Depth = typer.Option(Depth.QUICK, help="Evaluation depth"),  # noqa: B008
    output: str = typer.Option("markdown", help="Output format"),  # noqa: B008
) -> None:
    """Head-to-head comparison of two skills."""
    for p in (skill_a, skill_b):
        if not p.exists():
            console.print(f"[red]Error: Path does not exist: {p}[/red]")
            raise typer.Exit(code=2)
    if depth != Depth.QUICK:
        typer.echo(EXPERIMENTAL_NOTE, err=True)
    config = EvalConfig(depth=depth, output_format=output)
    engine = EvalEngine(config)
    result_a = engine.evaluate_skill(skill_a)
    result_b = engine.evaluate_skill(skill_b)
    score_a = result_a.composite.score if result_a.composite else 0
    score_b = result_b.composite.score if result_b.composite else 0
    lines = [
        f"# Head-to-Head: {skill_a.name} vs {skill_b.name}",
        "",
        f"| | {skill_a.name} | {skill_b.name} | Winner |",
        "|---|---|---|---|",
        f"| **Overall** | {score_a:.0f}/100 | {score_b:.0f}/100 | {'A' if score_a > score_b else 'B' if score_b > score_a else 'Tie'} |",
    ]
    if result_a.composite and result_b.composite:
        for da, db in zip(
            result_a.composite.dimensions, result_b.composite.dimensions, strict=False
        ):
            winner = "A" if da.score > db.score else "B" if db.score > da.score else "Tie"
            name = da.name.replace("_", " ").title()
            lines.append(f"| {name} | {da.score:.2f} | {db.score:.2f} | {winner} |")
    console.print("\n".join(lines))
